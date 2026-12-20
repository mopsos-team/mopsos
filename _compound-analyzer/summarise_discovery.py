"""Tables for the discovery experiments: output/discovery/results.md, plus
output/discovery/discovered_by_work.tsv, the new compounds found with all
seeds, with the works each lemma occurs in, for checking by hand."""
import csv
import json
from collections import defaultdict

from common import DATA, load_items, nfc, strip
from discover import DISC, STRATEGIES

SYSTEMS = [("seedonly", "rules from seeds only, AG seams"), ("noag", "bootstrapping, every seam"),
           ("ag", "bootstrapping, AG seams"), ("ag_casc", "bootstrapping, cascaded AG seams")]


def pct(x):
    return "-" if x is None else f"{100 * x:.1f}"


def load(name):
    p = DISC / f"{name}.json"
    return json.loads(p.read_text(encoding="utf8")) if p.exists() else None


def works_of_lemmas():
    w = defaultdict(set)
    with open(DATA / "morphology" / "morphology.csv", encoding="utf8") as f:
        for r in csv.DictReader(f):
            if r["lemma"]:
                w[strip(nfc(r["lemma"]))].add(r["work"])
    return w


def main():
    out = ["# Discovery experiments", ""]
    base = json.loads((DISC / "loso_baselines.json").read_text(encoding="utf8")) if (DISC / "loso_baselines.json").exists() else {}
    out += ["## Leave one strategy out", "",
            "Held-out compounds only. *accepted*: judged a compound and analysed; *forced*: best analysis whether "
            "accepted or not (comparable with B1 and B3, which assume a compound). *form*: share of held-out "
            "compounds whose member form is the grammar's first choice, seed grammar → final grammar. *rule*: "
            "the strategy's change was induced from at least 3 discovered members.", ""]
    out += ["| strategy | n | system | accepted | accepted, all right | forced seam | forced, all right | form | rule |",
            "|---|---|---|---|---|---|---|---|---|"]
    for h in STRATEGIES:
        b = base.get(h)
        if b:
            for k in ("B1_engine", "B3_rules"):
                out.append(f"| {h} | {b['n']} | {k} (seeds only) | - | - | {pct(b[k]['seam'])} | {pct(b[k]['all'])} | - | - |")
        for s, desc in SYSTEMS:
            d = load(f"{s}__{h}")
            if not d:
                continue
            r = d["report"]
            out.append(f"| {h} | {r['n_heldout']} | {s} | {pct(r['detected'])} | {pct(r['all'])} | {pct(r['forced_seam'])} "
                       f"| {pct(r['forced_all'])} | {pct(r['form_top1_seed'])} → {pct(r['form_top1_final'])} "
                       f"| {'yes' if r['strategy_recovered'] else 'no'} |")
    out += ["", "Calibration of the compound decision (cross-fitted seeds accepted / stand-in simplex words accepted):", ""]
    for h in STRATEGIES:
        for s, _ in SYSTEMS:
            d = load(f"{s}__{h}")
            if d:
                r = d["report"]
                out.append(f"- {h}, {s}: {pct(r['seed_recall_crossfit'])} / {pct(r['standin_fp'])}; "
                           f"{r['accepted']} of {r['pool']} non-seed words accepted")
    # ---- discovery with all seeds
    items = load_items()
    cat = {it["key"] for it in items}
    works = works_of_lemmas()
    rows_out = []
    for s in ("ag", "noag"):
        d = load(f"{s}__none")
        if not d:
            continue
        r = d["report"]
        out += ["", f"## Discovery with all seeds: {s}", "",
                f"{r['accepted']} of {r['pool']} non-seed words accepted as compounds "
                f"(cross-fitted seeds accepted {pct(r['seed_recall_crossfit'])}, stand-in simplex words "
                f"{pct(r['standin_fp'])}).", ""]
        for side, key in ((1, "inventory_G1"), (2, "inventory_G2")):
            new = [x for x in d[key] if x["new"]][:15]
            out += [f"Changes in member {side} forms not in the seed grammar, by number of discovered members:", ""]
            out += [f"- {x['change'][1] or '∅'} → {x['change'][2] or '∅'}"
                    f"{' with initial ' + '→'.join(x['change'][0]) if x['change'][0] else ''}: {x['members']} "
                    f"({', '.join(x['examples'][:5])})" for x in new] or ["- none"]
            out.append("")
        by_work = defaultdict(int)
        with open(DISC / f"{s}__none_analyses.tsv", encoding="utf8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if row["seed"] == "1" or row["word"] in cat:
                    continue
                ws = works.get(row["word"], set())
                tag = ("Iliad" if "Iliad" in ws else "") + ("+" if "Iliad" in ws and ws - {"Iliad"} else "") \
                      + ("other" if ws - {"Iliad"} else "")
                tag = {"Iliad": "Iliad only", "Iliad+other": "Iliad and other", "other": "not in Iliad"}.get(tag, "no attestation")
                by_work[tag] += 1
                rows_out.append([s, row["word"], row["left"], row["right"], row["member1"], row["member2"],
                                 row["p_compound"], ", ".join(sorted(ws)), tag])
        out += ["Accepted words outside the catalogue, by where the lemma is attested:", ""]
        out += [f"- {k}: {v}" for k, v in sorted(by_work.items())]
    with open(DISC / "discovered_by_work.tsv", "w", encoding="utf8") as f:
        f.write("system\tword\tleft\tright\tmember1\tmember2\tp_compound\tworks\tgroup\n")
        for r in rows_out:
            f.write("\t".join(r) + "\n")
    (DISC / "results.md").write_text("\n".join(out) + "\n", encoding="utf8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
