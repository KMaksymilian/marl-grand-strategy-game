"""Dense float64 search index. The immutable host rows are also the checkpoint."""
from math import fsum

import torch

from .art import Category, search


class Memory:
    def __init__(self, cfg):
        backend = cfg.backend
        if backend == "auto":
            backend = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = torch.device(cfg.device or backend)
        if self.device.type != backend:
            raise ValueError("device incompatible with backend")
        if backend == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable: install CUDA-enabled PyTorch and check driver")
        self.cfg = cfg
        self.size = self.capacity = 0
        self._reserve(min(64, cfg.max_categories or 64))

    def _reserve(self, count):
        if count <= self.capacity:
            return
        c = self.cfg
        capacity = max(count, 2*self.capacity)
        if c.max_categories is not None:
            if count > c.max_categories:
                raise ValueError('category limit exceeded')
            capacity = min(capacity, c.max_categories)
        rows = torch.empty((capacity, 2*(c.state_dim+c.action_dim)+4),
                           dtype=torch.float64, device=self.device)
        if self.size:
            rows[:self.size].copy_(self.rows[:self.size])
        self.rows = rows
        self.capacity = capacity
        self.state, self.action, self.value, self.norms = rows.split(
            [2*c.state_dim, 2*c.action_dim, 2, 2], dim=1)

    @torch.no_grad()
    def write(self, start, nodes):
        end = start + len(nodes)
        self._reserve(end)
        data = [n.state+n.action+n.value+(fsum(n.state), fsum(n.action)) for n in nodes]
        self.rows[start:end].copy_(torch.tensor(data, dtype=torch.float64, device=self.device))
        self.size = max(end, self.size)
        if self.device.type == "cuda":
            torch.cuda.current_stream(self.device).synchronize()

    @torch.no_grad()
    def correct_values(self, winners, strengths, delta):
        """Correct distinct trace winners on-device and return their checkpoint values."""
        indices = torch.tensor(winners, dtype=torch.long, device=self.device)
        q = self.value.index_select(0, indices)[:, 0]
        single = self.rows.new_tensor(delta).abs() * self.cfg.alpha_td
        fraction = torch.minimum(single * self.rows.new_tensor(strengths), single.clamp(.5, 1.))
        distance = 1. - q if delta >= 0. else -q
        new = (q + fraction * distance).clamp(0., 1.)
        values = torch.stack((new, 1. - new), dim=1)
        self.value.index_copy_(0, indices, values)
        return values.tolist()

    @torch.no_grad()
    def adapt(self, index, state, action, value):
        """Apply both beta rules together and return the checkpoint mirror."""
        split = len(state)
        old = self.rows[index, :split+len(action)]
        sample = old.new_tensor(state+action)
        small = torch.minimum(old, sample)
        c = self.cfg
        if c.state_beta != 1 or c.action_beta != 1:
            beta = old.new_tensor([c.state_beta]*split + [c.action_beta]*len(action))
            small = (1-beta)*old + beta*small
        weights = tuple(small.tolist())
        return Category(weights[:split], weights[split:], value)

    @staticmethod
    def _channel(x, w, dim, rho, tol):
        overlap = torch.minimum(x, w).sum(-1)
        if rho == 1:
            return overlap, (x == w).all(-1), torch.zeros_like(overlap, dtype=torch.bool)
        match = overlap / dim
        return overlap, match >= rho, (match-rho).abs() <= tol

    @torch.no_grad()
    def trace_winners(self, nodes, pairs):
        """Independent CUDA queries against a single immutable prototype snapshot."""
        c, n = self.cfg, len(nodes)
        tol = 32 * 2.22e-16 * (c.state_dim+c.action_dim)
        block = max(1, 2**20 // (n * (c.state_dim+c.action_dim)))
        for start in range(0, len(pairs), block):
            batch = pairs[start:start+block]
            rows = self.rows.new_tensor([s+a for s, a in batch])[:, None, :]
            states, actions = rows.split([2*c.state_dim, 2*c.action_dim], dim=2)
            sm, valid, edge = self._channel(states, self.state[:n], c.state_dim,
                                            c.state_vigilance, tol)
            am, ok, near = self._channel(actions, self.action[:n], c.action_dim,
                                         c.action_vigilance, tol)
            score = (c.state_share*sm/(c.state_alpha+self.norms[:n, 0])
                     + (1-c.state_share)*am/(c.action_alpha+self.norms[:n, 1]))
            eligible = valid & ok
            best, idx = score.masked_fill(~eligible, -1).max(1)
            close = ((score-best[:, None]).abs() <= tol) & eligible
            ambiguous = (edge | near).any(1) | (close.sum(1) > 1)
            ids = idx.masked_fill(best < 0, -1).masked_fill(ambiguous, -2)
            for i, (s, a) in zip(ids.tolist(), batch, strict=True):
                yield search(nodes, s, a, c)[0] if i == -2 else (None if i == -1 else i)

    @torch.no_grad()
    def query(self, nodes, s, actions, *, rank=False):
        c, n = self.cfg, len(nodes)
        if not n:
            return [(None, 0)] * len(actions)
        if self.size != n:
            self.write(0, nodes)
        tol = 32 * 2.22e-16 * (c.state_dim+c.action_dim)
        state = self.rows.new_tensor(s)
        sm, valid, edge = self._channel(state, self.state[:n], c.state_dim,
                                        c.state_vigilance, tol)
        base = c.state_share * sm / (c.state_alpha+self.norms[:n, 0])
        denominator = c.action_alpha+self.norms[:n, 1]
        weights = self.action[:n]
        mapping = None
        # CPU can compact sparse rows cheaply. CUDA nonzero would introduce
        # an additional host barrier. Rank needs scores of *all* rejections.
        if self.device.type == "cpu" and not rank and not c.tracking:
            mapping = (valid | edge).nonzero().flatten()
            if not len(mapping):
                return [(None, 0)] * len(actions)
            weights = weights.index_select(0, mapping)
            base, denominator = base[mapping], denominator[mapping]
            valid, edge = valid[mapping], edge[mapping]
        # Bound the broadcast temporary to ~32 MiB or one candidate.
        block = max(1, 4194304 // (2*c.action_dim*n))
        result = []
        for start in range(0, len(actions), block):
            group = actions[start:start+block]
            x = self.rows.new_tensor(group)[:, None, :]
            am, ok, near = self._channel(x, weights, c.action_dim,
                                          c.action_vigilance, tol)
            score = base + (1-c.state_share)*am/denominator
            if c.tracking:
                result.extend(self._tracked(nodes, s, group, score, sm, ok, near, tol))
                continue
            eligible = valid & ok
            best, idx = score.masked_fill(~eligible, -1).max(1)
            close = (score-best[:, None]).abs() <= tol
            boundary = (edge & (ok | near)) | (near & valid)
            uncertain = boundary.any(1)
            if rank:
                rejected = (score > best[:, None]).sum(1)
                uncertain |= close.sum(1) > 1
            else:
                rejected = torch.zeros_like(idx)
                uncertain |= (close & eligible).sum(1) > 1
            indices = idx.masked_fill(best < 0, -1)
            if mapping is not None:
                indices = mapping[idx].masked_fill(best < 0, -1)
            for j, (i, resets, ambiguous) in enumerate(torch.stack(
                    (indices, rejected, uncertain.long()), 1).tolist()):
                if ambiguous:
                    # Only the frontier can move across a threshold or tie.
                    # Rank also counts ineligible categories above the winner.
                    # A rejected borderline winner can uncover any lower score.
                    if boundary[j].any().item():
                        result.append(search(nodes, s, group[j], c))
                        continue
                    mask = close[j] if rank else close[j] & eligible[j]
                    candidates = mask.nonzero().flatten()
                    ids = (mapping[candidates] if mapping is not None else candidates).tolist()
                    k, skipped = search([nodes[t] for t in ids], s, group[j], c)
                    if rank:
                        skipped += ((score[j] > best[j]) & ~mask).sum().item()
                    result.append((None if k is None else ids[k], skipped))
                else:
                    result.append((None if i < 0 else i, resets))
        return result

    def _tracked(self, nodes, state, actions, score, sm, ok, near, tol):
        """Before the first hit all higher-ranked nodes are rejections."""
        c = self.cfg
        values, order = score.sort(dim=1, descending=True, stable=True)
        matches = sm[order] / c.state_dim
        prior = matches.cummax(1).values
        rho = torch.full_like(matches, c.state_vigilance)
        rho[:, 1:] = torch.maximum(rho[:, 1:], torch.nextafter(
            prior[:, :-1], torch.ones_like(prior[:, :-1])).clamp_max(1))
        # Near unity, exact equality of the whole prototype can be required.
        ambiguous = ((values.diff(dim=1).abs() <= tol).any(1) | near.any(1)
                     | ((matches-rho).abs() <= tol).any(1))
        hits = (matches >= rho) & ok.gather(1, order)
        found, pos = hits.int().max(1)
        idx = order.gather(1, pos[:, None]).flatten()
        summary = torch.stack((found, pos, idx, ambiguous.long()), 1).tolist()
        for a, (hit, resets, i, uncertain) in zip(actions, summary):
            if uncertain:
                yield search(nodes, state, a, c)
            else:
                yield (i, resets) if hit else (None, len(nodes))
