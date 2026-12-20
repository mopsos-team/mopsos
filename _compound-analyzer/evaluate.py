"""Score every predictions/*.jsonl file and write the results tables.

Usage: python evaluate.py [system ...]
Writes output/results.json and output/results.md.
"""
import json
import statistics as st
import sys
from collections import defaultdict

from common import METRICS, OUT, PRED, folds, load_items, score_one, split, strip, FIELDS, field_ok

ORDER = ["B0_majority", "B1_engine", "B2_classical", "B3_rules", "N1_chartf_s0", "N1_chartf_rerank_s0",
         "N2_byt5_s0", "N2_byt5_rerank_s0", "N3_ensemble"]


def load(name):
    with open(PRED / f"{name}.jsonl", encoding="utf8") as f:
        return [json.loads(l) for l in f]


def evaluate(name, items, fold_ids):
    by_lemma = {it["lemma"]: it for it in items}
    rows = load(name)
    per_fold = defaultdict(list)
    seen_split = defaultdict(lambda: defaultdict(list))  # metric -> seen/unseen -> [0/1]
    oracle = defaultdict(list)
    for r in rows:
        it = by_lemma[r["lemma"]]
        top = r["nbest"][0] if r["nbest"] else None
        s = score_one(top, it["gold"])
        per_fold[r["fold"]].append(s)
        # members seen in the training part of this fold?
        train, _, _ = SPLITS[r["fold"]]
        for side in ("m1", "m2"):
            seen = any(strip(g[side]) in TRAIN_KEYS[r["fold"]][side] for g in it["gold"])
            seen_split[side]["seen" if seen else "unseen"].append(s[side])
        hit = any(score_one(a, it["gold"])["full"] for a in r["nbest"][:5])
        oracle[r["fold"]].append(hit)
    res = {}
    for m in METRICS:
        vals = [sum(x[m] for x in per_fold[f]) / len(per_fold[f]) for f in sorted(per_fold)]
        res[m] = (st.mean(vals), st.stdev(vals) if len(vals) > 1 else 0.0)
    vals = [sum(oracle[f]) / len(oracle[f]) for f in sorted(oracle)]
    res["full@5"] = (st.mean(vals), st.stdev(vals) if len(vals) > 1 else 0.0)
    res["n"] = sum(len(v) for v in per_fold.values())
    res["seen"] = {side: {k: (sum(v) / len(v), len(v)) for k, v in d.items()} for side, d in seen_split.items()}
    return res


def main():
    global SPLITS, TRAIN_KEYS
    items = load_items()
    fold_ids = folds(items)
    SPLITS = {f: split(items, fold_ids, f) for f in range(5)}
    TRAIN_KEYS = {f: {side: {strip(g[side]) for it in SPLITS[f][0] for g in it["gold"]} for side in ("m1", "m2")}
                  for f in range(5)}
    names = sys.argv[1:] or [p.stem for p in sorted(PRED.glob("*.jsonl"))]
    names = sorted(names, key=lambda n: (ORDER.index(n) if n in ORDER else 99, n))
    results = {n: evaluate(n, items, fold_ids) for n in names}
    with open(OUT / "results.json", "w", encoding="utf8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

    cols = ["boundary", "m1", "m1_loose", "c1", "s1", "m2", "m2_loose", "c2", "s2", "members", "full", "full@5"]
    head = "| system | " + " | ".join(cols) + " |"
    lines = [head, "|" + "---|" * (len(cols) + 1)]
    for n, r in results.items():
        lines.append(f"| {n} | " + " | ".join(f"{100*r[c][0]:.1f} ± {100*r[c][1]:.1f}" for c in cols) + " |")
    lines += ["", "Member lemma accuracy (exact) by whether the gold member occurs in the training fold:", "",
              "| system | m1 seen | m1 unseen | m2 seen | m2 unseen |", "|---|---|---|---|---|"]
    for n, r in results.items():
        s = r["seen"]
        cell = lambda side, k: f"{100*s[side][k][0]:.1f} (n={s[side][k][1]})" if k in s[side] else "-"
        lines.append(f"| {n} | {cell('m1','seen')} | {cell('m1','unseen')} | {cell('m2','seen')} | {cell('m2','unseen')} |")
    md = "\n".join(lines)
    (OUT / "results.md").write_text(md + "\n", encoding="utf8")
    print(md)


if __name__ == "__main__":
    main()
