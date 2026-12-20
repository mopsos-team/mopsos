"""B1: the MoPSoS rule-based compound engine (assets/js/compound-engine.js).

For each fold the engine's catalogue index is rebuilt from the training
compounds only (plus the corpus lemma list it always uses), then every test
headword is decomposed with the word itself excluded. Runs the JS under node.
"""
import csv
import json
import subprocess

from common import DATA, HERE, OUT, REPO, folds, load_items, load_rows, nfc, write_predictions, boundary_of

items = load_items()
fold_ids = folds(items)
fold_of = {it["lemma"]: f for it, f in zip(items, fold_ids)}
rows = load_rows()
cols = list(rows[0].keys())
with open(DATA / "ncompounds" / "ncompounds_include.csv", encoding="utf8") as f:
    include = [[nfc(r["lemma"]), nfc(r["include"])] for r in csv.DictReader(f)]
lex = json.load(open(DATA / "encoder" / "lexicon.json", encoding="utf8"))

job = {"columns": cols, "rows": [[r[c] for c in cols] for r in rows], "fold": [fold_of[r["lemma"]] for r in rows],
       "include": include, "lemmas": lex["lemmas"],
       "test": [[it["lemma"], f] for it, f in zip(items, fold_ids)]}
jp = OUT / "engine_job.json"
jp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf8")

js = r"""
const fs = require("fs");
const E = require(process.argv[2]);
const job = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = [];
for (let fold = 0; fold < 5; fold++) {
  const train = job.rows.filter((r, i) => job.fold[i] !== fold);
  const keep = new Set(train.map((r) => r[0]));
  const D = { columns: job.columns, compounds: train, include: job.include.filter(([l]) => keep.has(l)), lemmas: job.lemmas };
  const ix = E.buildIndex(D);
  job.test.filter(([, f]) => f === fold).forEach(([lemma]) => {
    const props = E.decompose(ix, lemma, { limit: 8, exclude: lemma });
    const nbest = props.map((p) => {
      const row = E.proposalRow(lemma, p);
      return { seg: row.segmentation, boundary: p.i, m1: row.member1, c1: row.member1_category, s1: row.member1_subcategory,
               m2: row.member2, c2: row.member2_category, s2: row.member2_subcategory, score: p.score, grade: p.grade };
    });
    out.push({ fold, lemma, nbest });
  });
}
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""
jsp = OUT / "engine_run.js"
jsp.write_text(js, encoding="utf8")
res = OUT / "engine_out.json"
subprocess.run(["node", str(jsp), str(REPO / "assets" / "js" / "compound-engine.js"), str(jp), str(res)], check=True)
preds = json.load(open(res, encoding="utf8"))
for p in preds:
    for a in p["nbest"]:
        a.update({k: nfc(v) for k, v in a.items() if isinstance(v, str)})
write_predictions("B1_engine", preds)
for p in (jp, jsp, res):
    p.unlink()
print("wrote", len(preds), "; no proposal for", sum(1 for p in preds if not p["nbest"]))
