"""Rule induction for Homeric nominal compounds (see mgl.py for the learner).

Two uses of the same learner, both under the 5-fold split of common.py:

formation   member lemmas -> compound. Two grammars:
              G1: member 1 lemma -> composition form    cond (cat1, sub1, class of member 2's first letter)
              G2: member 2 lemma -> compound-final form cond (cat2, sub2, cat1)
            The compound is G1 output + G2 output (accents ignored).
            Compared with a lookup baseline (reuse the form a member took
            elsewhere in training; else leave it unchanged).
            Writes output/formation_results.md and, from all data,
            output/grammar_G1.tsv, output/grammar_G2.tsv, output/grammar.md.

analysis    B3: the reverse mappings (surface -> member), tried at every
            seam; candidates ranked by rule confidence plus a lexicon term
            whose weights are tuned on a validation slice of the training
            fold. Categories come from a suffix decision list (also induced,
            scored with the same confidence measure). Writes
            predictions/B3_rules.jsonl.

Usage: python rules.py [formation|analysis|all]
"""
import math
import statistics as st
import sys
from collections import Counter, defaultdict

from common import OUT, corpus_lemmas, cut_at, folds, load_items, split, strip, write_predictions, score_one
from mgl import Grammar, cls, confidence

# ---------------------------------------------------------------- helpers
CORP_ACC, CORP_POS, CORP_N = {}, {}, {}
for lemma, pos, gender, conj, homer, n, forms in corpus_lemmas():
    k = strip(lemma)
    if n > CORP_N.get(k, -1):
        CORP_ACC[k], CORP_POS[k], CORP_N[k] = lemma, pos or "?", n


def alts(m):
    a = [strip(x) for x in m.split("/")]
    return [x for x in a if x] or [""]


def canon(m):
    """Input string of a member for formation: its first allomorph."""
    return alts(m)[0]


def nearest_alt(m, surface):
    """The allomorph of a member closest to how it surfaces (for analysis targets)."""
    return max(alts(m), key=lambda a: (sum(1 for _ in zip(a, surface) if _[0] == _[1]), -len(a)))


def rows(items):
    """(item, analysis, left surface, right surface) for analyses with both members and a seam."""
    out = []
    for it in items:
        for a in it["gold"]:
            b = a["boundary"]
            if b and a["m1"] and a["m2"] and 0 < b < len(it["key"]):
                out.append((it, a, it["key"][:b], it["key"][b:]))
    return out


# ---------------------------------------------------------------- formation
def g1_pairs(R):
    return [(canon(a["m1"]), L, (a["c1"], a["s1"], cls(canon(a["m2"])[:1] or "#"))) for it, a, L, Rr in R]


def g2_pairs(R):
    return [(canon(a["m2"]), Rr, (a["c2"], a["s2"], a["c1"])) for it, a, L, Rr in R]


def dual(G, look, x, cond):
    """Dual route: a member seen in training may only take a form it is listed
    with; the rules choose among those forms by context. New members: rules."""
    if x not in look:
        return G.generate(x, cond, 1)[0][0]
    listed = look[x]
    for out, c, i in G.generate(x, cond, 50):
        if out in listed:
            return out
    return listed.most_common(1)[0][0]


def formation():
    items = load_items()
    fold_ids = folds(items)
    res = defaultdict(list)
    for fold in range(5):
        train, _, test = split(items, fold_ids, fold)
        Rtr, Rte = rows(train), rows(test)
        G1, G2 = Grammar(g1_pairs(Rtr)), Grammar(g2_pairs(Rtr))
        look1, look2 = defaultdict(Counter), defaultdict(Counter)
        for x, y, c in g1_pairs(Rtr):
            look1[x][y] += 1
        for x, y, c in g2_pairs(Rtr):
            look2[x][y] += 1
        t1, t2 = g1_pairs(Rte), g2_pairs(Rte)
        acc = defaultdict(list)
        for (x1, y1, c1), (x2, y2, c2), (it, a, L, Rr) in zip(t1, t2, Rte):
            p1, p2 = G1.generate(x1, c1, 3), G2.generate(x2, c2, 3)
            ok1, ok2 = p1[0][0] == y1, p2[0][0] == y2
            acc["mgl_m1"].append(ok1)
            acc["mgl_m2"].append(ok2)
            acc["mgl_both"].append(ok1 and ok2)
            acc["mgl_both@3"].append(any(u[0] + v[0] == L + Rr for u in p1 for v in p2))
            l1 = look1[x1].most_common(1)[0][0] if x1 in look1 else x1
            l2 = look2[x2].most_common(1)[0][0] if x2 in look2 else x2
            acc["lookup_m1"].append(l1 == y1)
            acc["lookup_m2"].append(l2 == y2)
            acc["lookup_both"].append(l1 == y1 and l2 == y2)
            d1, d2 = dual(G1, look1, x1, c1), dual(G2, look2, x2, c2)
            acc["dual_m1"].append(d1 == y1)
            acc["dual_m2"].append(d2 == y2)
            acc["dual_both"].append(d1 == y1 and d2 == y2)
            seen2 = x2 in look2
            for sys_, ok in (("mgl", ok2), ("lookup", l2 == y2), ("dual", d2 == y2)):
                acc[f"{sys_}_m2_{'seen' if seen2 else 'unseen'}"].append(ok)
        for k, v in acc.items():
            res[k].append(sum(v) / len(v))
        res["n"].append(len(Rte))
        print("formation fold", fold, {k: round(sum(v) / len(v), 3) for k, v in acc.items()}, flush=True)

    lines = ["Compound formation from gold member lemmas and categories (accents ignored), 5-fold CV, "
             f"{sum(res['n'])} analyses. Mean ± sd over folds.", "",
             "| system | member 1 form | member 2 form | whole compound | whole, top-3 | member 2 seen | member 2 unseen |",
             "|---|---|---|---|---|---|---|"]
    f = lambda k: f"{100*st.mean(res[k]):.1f} ± {100*st.stdev(res[k]):.1f}" if k in res else "-"
    lines.append(f"| lookup | {f('lookup_m1')} | {f('lookup_m2')} | {f('lookup_both')} | - | {f('lookup_m2_seen')} | {f('lookup_m2_unseen')} |")
    lines.append(f"| MGL rules | {f('mgl_m1')} | {f('mgl_m2')} | {f('mgl_both')} | {f('mgl_both@3')} | {f('mgl_m2_seen')} | {f('mgl_m2_unseen')} |")
    lines.append(f"| dual route (listed forms + MGL rules) | {f('dual_m1')} | {f('dual_m2')} | {f('dual_both')} | - | {f('dual_m2_seen')} | {f('dual_m2_unseen')} |")
    (OUT / "formation_results.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines))

    # the grammar itself, induced from all the data
    R = rows(items)
    for name, G, title in (("G1", Grammar(g1_pairs(R)), "member 1 lemma → composition form; cond = (category, subcategory, next member starts with V/C)"),
                           ("G2", Grammar(g2_pairs(R)), "member 2 lemma → compound-final form; cond = (category, subcategory, category of member 1)")):
        idx = [i for i in range(len(G.rules)) if not G.rules[i][5] and G.hits[i] >= 3]
        idx.sort(key=lambda i: (-G.conf[i], -G.hits[i]))
        with open(OUT / f"grammar_{name}.tsv", "w", encoding="utf8") as fh:
            fh.write("rule\tcond\thits\tscope\treliability\tconfidence\n")
            for i in idx:
                fh.write(f"{G.describe(i)}\t{'/'.join(G.rules[i][6])}\t{G.hits[i]}\t{G.scope[i]}\t"
                         f"{G.hits[i]/G.scope[i]:.3f}\t{G.conf[i]:.3f}\n")
        # readable summary: per change, the most general rule that still has high confidence
        best = {}
        for i in idx:
            key = G.rules[i][:3]
            if G.conf[i] >= 0.6 and (key not in best or G.hits[i] > G.hits[best[key]]):
                best[key] = i
        top = sorted(best.values(), key=lambda i: -G.hits[i])[:40]
        with open(OUT / "grammar.md", "a" if name == "G2" else "w", encoding="utf8") as fh:
            if name == "G1":
                fh.write("# Induced compound-formation rules\n\nStripped spelling (no accents, σ for ς). "
                         "X = any letters, V/C = a vowel/consonant, # = word edge, ∅ = nothing. "
                         "For each change, the rule with most hits among those with confidence ≥ 0.6. "
                         "Full lists in grammar_G1.tsv and grammar_G2.tsv.\n\n")
            fh.write(f"## {name}: {title}\n\n| rule | cond | hits/scope | confidence |\n|---|---|---|---|\n")
            for i in top:
                fh.write(f"| `{G.describe(i)}` | {' / '.join(G.rules[i][6])} | {G.hits[i]}/{G.scope[i]} | {G.conf[i]:.2f} |\n")
            fh.write("\n")
    print("wrote grammar files")


# ---------------------------------------------------------------- analysis (B3)
class CatList:
    """Decision list over member suffixes (and corpus POS) -> (category, subcategory)."""

    def __init__(self, R):
        self.info = {1: defaultdict(Counter), 2: defaultdict(Counter)}
        self.tab = defaultdict(Counter)
        for it, a, L, Rr in R:
            for side, m, c, s in ((1, a["m1"], a["c1"], a["s1"]), (2, a["m2"], a["c2"], a["s2"])):
                self.info[side][m][(c, s)] += 1
                for f in self.feats(side, m):
                    self.tab[f][(c, s)] += 1

    @staticmethod
    def feats(side, m):
        k = canon(m)
        pos = CORP_POS.get(k, "none")
        out = []
        for n in range(0, 5):
            if len(k) >= n:
                suf = k[len(k) - n:]
                out += [(side, pos, suf), (side, "*", suf)]
        return out

    def __call__(self, side, m):
        if m in self.info[side]:
            return self.info[side][m].most_common(1)[0][0]
        if m in self.info[3 - side]:
            return self.info[3 - side][m].most_common(1)[0][0]
        best, bc = ("u", ""), -1
        for f in self.feats(side, m):
            if f in self.tab:
                lab, h = self.tab[f].most_common(1)[0]
                c = confidence(h, sum(self.tab[f].values()))
                if c > bc:
                    best, bc = lab, c
        return best


class Analyzer:
    def __init__(self, train):
        R = rows(train)
        self.A1 = Grammar([(L, nearest_alt(a["m1"], L), (cls(Rr[0]),)) for it, a, L, Rr in R])
        self.A2 = Grammar([(Rr, nearest_alt(a["m2"], Rr), (cls(L[-1]),)) for it, a, L, Rr in R])
        self.restore = defaultdict(Counter)
        self.known = {1: set(), 2: set()}
        for it, a, L, Rr in R:
            for side, m in ((1, a["m1"]), (2, a["m2"])):
                for x in alts(m):
                    self.restore[x][m] += 1
                    self.known[side].add(x)
        self.cats = CatList(R)

    def member(self, key):
        if key in self.restore:
            return self.restore[key].most_common(1)[0][0]
        return CORP_ACC.get(key, key)

    def lex(self, side, key, w_corp, w_unk):
        if key in self.known[side] or key in self.known[3 - side]:
            return 0.0
        return w_corp if key in CORP_ACC else w_unk

    def analyse(self, lemma, w_corp, w_unk, k=5):
        key = strip(lemma)
        cands = []
        for i in range(1, len(key) - 1):
            L, Rr = key[:i], key[i:]
            c1 = self.A1.generate(L, (cls(Rr[0]),), 4)
            c2 = self.A2.generate(Rr, (cls(L[-1]),), 4)
            for y1, p1, _ in c1:
                for y2, p2, _ in c2:
                    s = (math.log(p1 + 1e-3) + math.log(p2 + 1e-3)
                         + self.lex(1, y1, w_corp, w_unk) + self.lex(2, y2, w_corp, w_unk))
                    cands.append((s, i, y1, y2))
        cands.sort(key=lambda t: -t[0])
        out, seen = [], set()
        for s, i, y1, y2 in cands:
            m1, m2 = self.member(y1), self.member(y2)
            if (i, m1, m2) in seen:
                continue
            seen.add((i, m1, m2))
            (c1, s1), (c2, s2) = self.cats(1, m1), self.cats(2, m2)
            l, r = cut_at(lemma, i)
            out.append({"seg": f"{l}+{r}", "boundary": i, "m1": m1, "c1": c1, "s1": s1,
                        "m2": m2, "c2": c2, "s2": s2, "score": s})
            if len(out) == k:
                break
        return out


def analysis():
    items = load_items()
    fold_ids = folds(items)
    preds = []
    grid = [(wc, wu) for wc in (0.0, -0.5, -1.0, -2.0) for wu in (-1.0, -2.0, -4.0, -8.0)]
    for fold in range(5):
        tr, val, test = split(items, fold_ids, fold, val_frac=0.1)
        an = Analyzer(tr)
        scores = {w: sum(score_one((an.analyse(it["lemma"], *w, k=1) or [None])[0], it["gold"])["full"] for it in val)
                  for w in grid}
        w = max(grid, key=lambda g: scores[g])
        an = Analyzer(tr + val)
        for it in test:
            preds.append({"fold": fold, "lemma": it["lemma"], "nbest": an.analyse(it["lemma"], *w), "w": list(w)})
        print(f"analysis fold {fold}: lexicon weights corp={w[0]} unknown={w[1]} (val full {scores[w]/len(val):.3f}); "
              f"{len(an.A1.rules)} + {len(an.A2.rules)} rules", flush=True)
    write_predictions("B3_rules", preds)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("formation", "all"):
        formation()
    if what in ("analysis", "all"):
        analysis()
