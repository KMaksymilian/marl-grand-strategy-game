"""Dense float64 search index. The immutable host rows are also the checkpoint."""
from math import fsum

import torch

from .art import search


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
        self._reserve(64)

    def _reserve(self, count):
        if count <= self.capacity:
            return
        c = self.cfg
        capacity = max(count, 2*self.capacity)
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

    @staticmethod
    def _channel(x, w, dim, rho, tol):
        overlap = torch.minimum(x, w).sum(-1)
        if rho == 1:
            return overlap, (x == w).all(-1), torch.zeros_like(overlap, dtype=torch.bool)
        match = overlap / dim
        return overlap, match >= rho, (match-rho).abs() <= tol

    @torch.no_grad()
    def query(self, nodes, s, actions, *, rank=False):
        c, n = self.cfg, len(nodes)
        if not n:
            return [(None, 0)] * len(actions)
        if self.size != n:
            self.write(0, nodes)
        # Match tracking changes vigilance after each rejection, in sorted order.
        if c.tracking:
            return [search(nodes, s, a, c) for a in actions]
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
        if self.device.type == "cpu" and not rank:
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
                    if rank and boundary[j].any().item():
                        result.append(search(nodes, s, group[j], c))
                        continue
                    mask = close[j] if rank else (close[j] & eligible[j]) | boundary[j]
                    candidates = mask.nonzero().flatten()
                    ids = (mapping[candidates] if mapping is not None else candidates).tolist()
                    k, skipped = search([nodes[t] for t in ids], s, group[j], c)
                    if rank:
                        skipped += ((score[j] > best[j]) & ~mask).sum().item()
                    result.append((None if k is None else ids[k], skipped))
                else:
                    result.append((None if i < 0 else i, resets))
        return result
