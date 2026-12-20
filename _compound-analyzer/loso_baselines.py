"""Seed-only baselines for the leave-one-strategy-out experiment.

For each strategy in discover.STRATEGIES, the compounds showing it are taken
out of the training data, and two analyzers that assume every input is a
compound are trained on the rest and run on the held-out compounds:

  B1  the MoPSoS engine, index rebuilt from the remaining compounds. Its
      hand-written tables (verb classes, verbal nouns, contractions) stay as
      they are, so it is not blind to the strategy: an upper reference.
  B3  the MGL analyzer of rules.py, lexicon weights fixed at (-1, -2).

Scores (top-1, accents ignored): seam, member 1, member 2, all three.
Writes output/discovery/loso_baselines.json.
"""
import csv
import json
import subprocess

from common import DATA, OUT, REPO, load_items, load_rows, nfc, score_one, strip
from discover import DISC, STRATEGIES
from rules import Analyzer, rows

items = load_items()
R = rows(items)
allrows = load_rows()
cols = list(allrows[0].keys())
with open(DATA / "ncompounds" / "ncompounds_include.csv", encoding="utf8") as f:
    include = [[nfc(r["lemma"]), nfc(r["include"])] for r in csv.DictReader(f)]
lexicon = json.load(open(DATA / "encoder" / "lexicon.json", encoding="utf8"))

JS = r"""
const fs = require("fs");
const E = require(process.argv[2]);
const job = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = {};
for (const [name, held] of Object.entries(job.held)) {
  const H = new Set(held);
  const train = job.rows.filter((r) => !H.has(r[0]));
  const keep = new Set(train.map((r) => r[0]));
  const D = { columns: job.columns, compounds: train, include: job.include.filter(([l]) => keep.has(l)), lemmas: job.lemmas };
  const ix = E.buildIndex(D);
  out[name] = held.map((lemma) => {
    const p = E.decompose(ix, lemma, { limit: 1, exclude: lemma })[0];
    if (!p) return { lemma, pred: null };
    const row = E.proposalRow(lemma, p);
    return { lemma, pred: { boundary: p.i, m1: row.member1, c1: row.member1_category, s1: row.member1_subcategory,
                            m2: row.member2, c2: row.member2_category, s2: row.member2_subcategory } };
  });
}
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def summarise(pairs):
    """pairs: [(pred, golds)] -> percentages."""
    sc = [score_one(p, g) for p, g in pairs]
    n = len(sc)
    return {"seam": sum(s["boundary"] for s in sc) / n, "m1": sum(s["m1_loose"] for s in sc) / n,
            "m2": sum(s["m2_loose"] for s in sc) / n,
            "all": sum(s["boundary"] and s["m1_loose"] and s["m2_loose"] for s in sc) / n}


def main():
    held = {}
    for name, (pred, side, sig) in STRATEGIES.items():
        keys = {it["key"] for it, a, L, Rr in R if pred(a, L, Rr)}
        held[name] = [it for it in items if it["key"] in keys]

    # B1: engine under node
    job = {"columns": cols, "rows": [[r[c] for c in cols] for r in allrows], "include": include,
           "lemmas": lexicon["lemmas"], "held": {n: [it["lemma"] for it in h] for n, h in held.items()}}
    jp, jsp, res = OUT / "loso_job.json", OUT / "loso_run.js", OUT / "loso_out.json"
    jp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf8")
    jsp.write_text(JS, encoding="utf8")
    subprocess.run(["node", str(jsp), str(REPO / "assets" / "js" / "compound-engine.js"), str(jp), str(res)], check=True)
    eng = json.load(open(res, encoding="utf8"))
    for p in (jp, jsp, res):
        p.unlink()

    out = {}
    for name, h in held.items():
        gold = {it["lemma"]: it["gold"] for it in h}
        b1 = [({k: nfc(v) if isinstance(v, str) else v for k, v in (r["pred"] or {}).items()}, gold[nfc(r["lemma"])])
              for r in eng[name]]
        hk = {it["key"] for it in h}
        an = Analyzer([it for it in items if it["key"] not in hk])
        b3 = [((an.analyse(it["lemma"], -1.0, -2.0, k=1) or [None])[0], it["gold"]) for it in h]
        out[name] = {"n": len(h), "B1_engine": summarise(b1), "B3_rules": summarise(b3)}
        print(name, len(h), {k: {m: round(100 * v, 1) for m, v in d.items()} for k, d in out[name].items() if k != "n"},
              flush=True)
    (DISC / "loso_baselines.json").write_text(json.dumps(out, indent=1), encoding="utf8")


if __name__ == "__main__":
    main()
