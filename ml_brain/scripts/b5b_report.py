"""Aggregate completed B.5B trials. Training seeds are the replication unit."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import file_digest
from html import escape
import json
from math import sqrt
from pathlib import Path
from statistics import mean, median, stdev

from .batch import digest, metrics_digest
from .batch_report import chart


def groups(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[key(row)].append(row)
    return result


def write_csv(path, rows):
    if rows:
        with path.open("w", encoding="utf8", newline="") as stream:
            writer = csv.DictWriter(stream, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def ratio(num, den):
    return num / den if den else None


def materials(sample, key):
    """Mean amounts over validation worlds, missing entries in sparse maps are zero."""
    totals = Counter()
    for r in sample:
        values = r["economy_end"][key]
        if values is None:
            return None
        totals.update(values)
    return json.dumps({k: v / len(sample) for k, v in totals.items()}, sort_keys=True)


def read_run(path):
    plan = json.loads((path / "config.json").read_text())
    n = plan["episodes"]
    if int((path / "latest").read_text()) != n:
        raise ValueError(f"incomplete training: {path}")
    folder = path / f"cp-{n}"
    manifest = json.loads((folder/"manifest.json").read_text())
    metrics = path/"episodes.jsonl"
    with (folder/"model.json").open("rb") as stream:
        model_hash = file_digest(stream, "sha256").hexdigest()
    if (manifest.pop("digest") != digest(manifest) or manifest["episode"] != n
            or manifest["plan"] != plan or manifest["model_hash"] != model_hash
            or metrics.stat().st_size != manifest["metrics_offset"]
            or metrics_digest(metrics, manifest["metrics_offset"]) != manifest["metrics_hash"]):
        raise ValueError(f"unverified results: {path}")
    rows = [json.loads(row) for row in metrics.read_text().splitlines()]
    train = [r for r in rows if r["mode"] == "train"]
    evaluation = groups((r for r in rows if r["mode"] == "eval"), lambda r: r["episode"])
    if ([r["episode"] for r in train] != list(range(1, n+1))
            or set(evaluation) != set(range(0, n+1, plan["eval_every"]))
            or any(len(group) != plan["validation"] for group in evaluation.values())
            or any(r["turns"] != plan["turns"] for r in rows)):
        raise ValueError(f"unexpected budget: {path}")
    valid = tuple((r["seed"], r["policy_seed"]) for r in evaluation[0])
    for group in evaluation.values():
        if tuple((r["seed"], r["policy_seed"]) for r in group) != valid or any(
                any(r["changes"].values()) for r in group):
            raise ValueError(f"changed EVAL seeds or model: {path}")
    final = train[-1]
    stage = path.parent.name
    profile = plan["profile"]
    rho = plan["state_vigilance"]
    label = f"{profile} {rho:.3f} {plan['backend']}"
    curves = defaultdict(list)
    for ep, sample in sorted(evaluation.items()):
        curves["Dobrobyt EVAL"].append((ep, mean(r["welfare_end"] for r in sample)))
    counts = Counter()
    contexts = Counter()
    for r in train:
        counts.update(r["counts"])
        contexts.update(r.get("context_counts", {}))
        for name, value in (
            ("Zwrot zdyskontowany TRAIN", r["discounted_return"]),
            ("Kategorie ART", r["final"]["categories"]),
            ("Nowe kategorie / 1000 decyzji", ratio(1000*r["changes"]["categories"], r["counts"]["voluntary"])),
            ("Udział ponownych aktualizacji", r["reuse"]),
            ("Udział aktualizacji kategorii z wcześniejszych epizodów",
             ratio(r.get("prior_reuse"), r["changes"]["updates"]) if "prior_reuse" in r else None),
        ):
            if value is not None:
                curves[name].append((r["episode"], value))
    updates = sum(r["changes"]["updates"] for r in train)
    decisions = counts["voluntary"]
    seconds = sum(r["elapsed_s"] for r in train)
    categories = final["final"]["categories"]
    if "context_counts" in final and sum(contexts.values()) != categories:
        raise ValueError(f"category accounting: {path}")
    prior = sum(r["prior_reuse"] for r in train) if all("prior_reuse" in r for r in train) else None
    sample = evaluation[n]
    timings = [r["stats"]["select_ns"] for r in train if "select_ns" in r["stats"]]
    mean_ns = ratio(sum(t["mean"]*t["n"] for t in timings), sum(t["n"] for t in timings))
    command_types = Counter()
    for r in sample:
        command_types.update(r["commands"])
    result = dict(stage=stage, variant=label, seed=plan["seed"], turns=plan["turns"], episodes=n,
                  schema=manifest["identity"]["schema"], model_sha256=model_hash,
                  eval0=curves["Dobrobyt EVAL"][0][1], welfare=curves["Dobrobyt EVAL"][-1][1],
                  eval_return=mean(r["discounted_return"] for r in sample),
                  gold=mean(r["economy_end"]["gold"] for r in sample),
                  happiness=mean(r["economy_end"]["happiness"] for r in sample),
                  population=mean(r["economy_end"]["population"] for r in sample),
                  eval_stop_share=ratio(sum(r["counts"]["stops"] for r in sample),
                                        sum(r["counts"]["decisions"] for r in sample)),
                  eval_welfare_delta=mean(r["welfare_delta"] for r in sample),
                  eval_commands=mean(r["counts"]["commands"] for r in sample),
                  eval_empty=mean(r["empty_share"] for r in sample),
                  eval_command_counts=json.dumps(dict(command_types), sort_keys=True),
                  employed=mean(r["economy_end"]["workforce"]["employed"] for r in sample),
                  produced=materials(sample, "produced"), consumed=materials(sample, "population_consumed"),
                  lost=materials(sample, "lost"),
                  missing_types=mean(len(r["economy_end"]["missing_needs"]) for r in sample),
                  decisions=decisions, updates=updates, categories=categories, active_contexts=len(contexts),
                  stop_share=ratio(counts["stops"], counts["decisions"]),
                  selection_ms=mean_ns/1e6 if mean_ns is not None else None, episode_s=seconds/n,
                  new_per_1000=ratio(1000*categories, decisions),
                  reuse=ratio(updates-categories, updates), prior=prior,
                  prior_share=ratio(prior, updates) if prior is not None else None,
                  state_dim=final.get("state_dim"), action_dim=final.get("action_dim"),
                  train_s=seconds, eval_s=sum(r["elapsed_s"] for r in rows if r["mode"] == "eval"),
                  decisions_s=ratio(decisions, seconds), turn_ms=1000*seconds/(n*plan["turns"]),
                  model_bytes=final["bytes"], checkpoint_bytes=(path/f"cp-{n}"/"model.json").stat().st_size,
                  rss_max=max((r["rss"] for r in rows if "rss" in r), default=None),
                  peak_vram=max((r["peak_vram"] for r in rows if "peak_vram" in r), default=None),
                  commands=counts["commands"], stops=counts["stops"], empty=counts["empty"],
                  fallbacks=counts["fallbacks"], eval_seeds=json.dumps(valid))
    return result, curves, contexts


def statistics(runs):
    baselines = {}
    for r in runs:
        stage = "B" if r["stage"] == "C" else r["stage"]
        key = (stage, r["seed"], r["turns"], r["episodes"], r["variant"].split()[-1], r["eval_seeds"])
        r["pair"] = key
        if r["variant"].startswith("compact 0.999 ") and r["stage"] != "C":
            baselines[key] = r["welfare"]
    for r in runs:
        ref = baselines.get(r.pop("pair"))
        r["paired_delta"] = r["welfare"]-ref if ref is not None else None
    out = []
    for (stage, variant), trials in groups(runs, lambda r: (r["stage"], r["variant"])).items():
        values = [r["welfare"] for r in trials]
        differences = [r["paired_delta"] for r in trials if r["paired_delta"] is not None]
        if len(set(r["seed"] for r in trials)) != len(trials):
            raise ValueError("duplicate training seed")
        row = dict(stage=stage, variant=variant, episodes=trials[0]["episodes"], turns=trials[0]["turns"], n=len(values), welfare=mean(values),
                   median=median(values), minimum=min(values), maximum=max(values),
                   sd=stdev(values) if len(values)>1 else None, pairs=len(differences),
                   paired_delta=mean(differences) if differences else None,
                   paired_se=stdev(differences)/sqrt(len(differences)) if len(differences)>1 else None)
        for key in ("eval0", "eval_return", "employed", "selection_ms", "gold", "population", "happiness", "decisions", "updates",
                    "categories", "new_per_1000", "reuse", "prior_share", "state_dim", "action_dim",
                    "train_s", "eval_s", "decisions_s", "checkpoint_bytes", "rss_max", "peak_vram"):
            row[key] = mean(t[key] for t in trials) if all(t.get(key) is not None for t in trials) else None
        out.append(row)
    return out


def bars(title, entries):
    entries = [(k, v) for k, v in entries if v is not None]
    if not entries:
        return ""
    scale = max(abs(v) for _, v in entries) or 1
    items = [f'<div><span>{escape(k)}</span><meter min="0" max="{scale}" value="{v}"></meter>'
             f'<strong>{v:.7g}</strong></div>' for k, v in entries]
    return f"<section><h2>{escape(title)}</h2>{''.join(items)}</section>"


def render(summary, curves, contexts, scale, probe):
    html = ["""<!doctype html><html lang="pl"><meta charset="utf-8">
<title>B.5B · Sequential TD-FALCON</title>
<style>body{font:15px system-ui;color:#162e42;background:#f2f6fa;margin:4%}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(465px,100%),1fr));gap:14px}
section{padding:18px;background:white;border-radius:10px}h2{font-size:17px}
svg{width:100%;font-size:13px}div{display:grid;grid-template-columns:46% 30% 24%;
align-items:center;font-size:13px;line-height:1.75}span{overflow-wrap:anywhere}
meter{width:100%}strong{text-align:right;font-variant-numeric:tabular-nums}
b{display:inline-block;margin:0 12px 10px 0}h1{margin-top:42px}</style>
<h1>Sequential TD-FALCON · B.5B</h1>
<p>Średnie liczone najpierw po walidacjach checkpointu, potem po treningach.
Wspólne wartości nakładają się. Najedź na punkt, aby odczytać wynik.
Czasy obejmują obsługę epizodów bez zapisu checkpointów.
RSS to maksimum próbek na końcach epizodów. VRAM obejmuje alokacje PyTorch.</p>
<p><a href="summary.csv">Statystyki i różnice sparowane</a> ·
<a href="runs.csv">Treningi według seeda</a> ·
<a href="contexts.csv">Kategorie według kontekstu</a> ·
<a href="episodes.csv">Epizody i walidacje</a></p>"""]
    names = {"A": "Zgodność backendów", "B": "Reprezentacje", "C": "Vigilance",
             "D": "Finaliści", "E": "Długi horyzont"}
    sections = groups(summary, lambda r: r["stage"])
    html.append("<nav>" + " · ".join(f'<a href="#{s}">{s} {names[s]}</a>' for s in sections) + "</nav>")
    for stage, variants in sections.items():
        first = variants[0]
        html.append(f"<h1 id={stage}>{stage} · {names[stage]} · {first['episodes']} epizodów po {first['turns']} tur</h1>")
        for i, v in enumerate(variants):
            html.append(f'<b style="color:hsl({(210+137*i)%360},70%,39%)">'
                        f'#{i+1} {escape(v["variant"])} · n={v["n"]}</b>')
        html.append("<main>")
        for title, by_variant in curves[stage].items():
            lines = [[(ep, mean(points)) for ep, points in sorted(by_variant[v["variant"]].items())]
                     for v in variants]
            values = {v for line in lines for _, v in line}
            if len(values) == 1:
                value = values.pop()
                left, right = lines[0][0][0], lines[0][-1][0]
                dots = "".join(f'<circle cx="{70+400*(x-left)/max(1,right-left)}" cy="128" r="3" '
                               f'fill="#1a6283"><title>{x}, {value}</title></circle>' for x, _ in lines[0])
                html.append(f'<section><h2>{escape(title)}</h2><svg viewBox="0 0 540 275">'
                            f'<text x="70" y="52">Wszystkie serie · {value:.9g}</text>'
                            f'<path d="M70 128 H470" stroke="#1a6283"/>{dots}'
                            f'<text x="70" y="164">{left}</text><text x="450" y="164">{right}</text>'
                            '<text x="245" y="205">epizod</text></svg></section>')
            else:
                html.append(chart((title, "epizod", ""), lines))
        for key, title, unit in (
            ("welfare", "Dobrobyt końcowy EVAL", 1), ("gold", "Złoto EVAL", 1),
            ("population", "Populacja EVAL", 1), ("happiness", "Szczęście EVAL", 1),
            ("employed", "Zatrudnieni EVAL", 1), ("selection_ms", "Wybór decyzji · ms", 1),
            ("state_dim", "Wymiar stanu", 1), ("action_dim", "Wymiar akcji", 1),
            ("categories", "Kategorie ART po treningu", 1), ("prior_share", "Udział ponownego użycia między epizodami", 1),
            ("decisions_s", "Decyzje TRAIN / s", 1), ("train_s", "TRAIN · s", 1),
            ("checkpoint_bytes", "Model JSON · MiB", 2**20), ("rss_max", "RSS · MiB", 2**20),
            ("peak_vram", "VRAM · MiB", 2**20),
        ):
            html.append(bars(title, [(v["variant"], v[key]/unit) for v in variants if v[key] is not None]))
        for v in variants:
            counts = contexts[stage, v["variant"]]
            html.append(bars("ART · " + v["variant"], [(k, n/v["n"]) for k, n in counts.most_common()]))
        html.append("</main>")
    if scale.exists():
        data = json.loads(scale.read_text())
        html.append("<h1>F · seryjne decyzje zamrożonych kopii modelu</h1><main>")
        for key, title, unit in (("decisions_per_s", "Decyzje / s", 1),
                                 ("vram_with_source", "VRAM ze źródłem · MiB", 2**20)):
            html.append(bars(title, [(str(r["instances"]), r[key]/unit) for r in data["rows"]]))
        html.append(bars("Lokalizacje · średnia na głowicę",
                         [(k, mean(r[k] for r in data["heads"])) for k in ("raw", "policy", "scored", "separate_top8")]))
        html.append("</main>")
    if probe.exists():
        heads = [r for r in json.loads(probe.read_text(encoding="utf8"))["heads"] if r["jev_bytes"] and r["openai_bytes"]]
        html.append("<h1>Wejścia dobrowolnych decyzji · średnia liczba bajtów</h1><main>")
        for key, title in (("context_bytes", "Kontekst"), ("jev_bytes", "JEV"), ("openai_bytes", "OpenAI")):
            html.append(bars(title, [(str(k), mean(h[key] for h in values))
                                     for k, values in groups(heads, lambda r: r["context"]).items()]))
        html.append("</main>")
    return "\n".join(html) + "</html>"


def report(root, output, probe, stages="ABCDE"):
    runs = []
    context_rows = []
    episode_rows = []
    contexts = defaultdict(Counter)
    curves = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
    for config in sorted(root.glob("[ABCDE]/*/config.json")):
        if config.parent.parent.name not in stages:
            continue
        row, lines, counts = read_run(config.parent)
        runs.append(row)
        stage, variant = row["stage"], row["variant"]
        contexts[stage, variant].update(counts)
        for ep in map(json.loads, (config.parent/"episodes.jsonl").read_text().splitlines()):
            episode_rows.append(dict(stage=stage, variant=variant, training_seed=row["seed"],
                                     episode=ep["episode"], mode=ep["mode"], seed=ep["seed"],
                                     voluntary=ep["counts"]["voluntary"], updates=ep["changes"]["updates"],
                                     categories=ep["final"]["categories"], new=ep["changes"]["categories"],
                                     reused=ep["reused"], prior=ep["prior_reuse"],
                                     welfare=ep["welfare_end"], discounted=ep["discounted_return"]))
        for key, value in counts.items():
            context_rows.append(dict(stage=stage, variant=variant, seed=row["seed"], context=key, categories=value))
        for title, points in lines.items():
            for ep, value in points:
                curves[stage][title][variant][ep].append(value)
    if not runs:
        raise ValueError(f"no experiments found under {root}")
    summary = statistics(runs)
    html = render(summary, curves, contexts, root/"F"/"scale.json", probe)
    output.mkdir(exist_ok=True, parents=True)
    write_csv(output/"runs.csv", runs)
    write_csv(output/"contexts.csv", context_rows)
    write_csv(output/"episodes.csv", episode_rows)
    write_csv(output/"summary.csv", summary)
    (output/"index.html").write_text(html, encoding="utf8")
    print(output, len(runs), "runs,", len(summary), "groups")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--probe", type=Path, default=Path("docs/rl/b5b-probe.json"))
    parser.add_argument("--stages", choices=list("ABCDE"), nargs="+", default="ABCDE")
    args = parser.parse_args()
    report(args.root, args.output, args.probe, args.stages)
