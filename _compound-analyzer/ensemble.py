"""N3: ensemble by reciprocal rank fusion (Cormack et al. 2009 style, k=60).

Merges the n-best lists of several systems: each candidate analysis
(seam + six fields) gets sum over systems of 1 / (k + rank). No weights are
tuned, so no test information leaks in.

Usage: python ensemble.py OUTNAME SYSTEM [SYSTEM ...]
"""
import json
import sys
from collections import defaultdict

from common import FIELDS, PRED, write_predictions

K = 60


def load(name):
    with open(PRED / f"{name}.jsonl", encoding="utf8") as f:
        return {(r["fold"], r["lemma"]): r for r in map(json.loads, f)}


def main():
    out_name, systems = sys.argv[1], sys.argv[2:]
    runs = [load(s) for s in systems]
    keys = sorted(set.intersection(*[set(r) for r in runs]))
    out = []
    for key in keys:
        score = defaultdict(float)
        rep = {}
        for run in runs:
            seen = set()
            for rank, a in enumerate(run[key]["nbest"]):
                t = tuple(a.get(f) for f in FIELDS)
                if t in seen:
                    continue
                seen.add(t)
                score[t] += 1.0 / (K + rank)
                rep.setdefault(t, a)
        nb = [dict(rep[t], score=s) for t, s in sorted(score.items(), key=lambda x: -x[1])]
        out.append({"fold": key[0], "lemma": key[1], "nbest": nb})
    write_predictions(out_name, out)
    print("wrote", out_name, len(out))


if __name__ == "__main__":
    main()
