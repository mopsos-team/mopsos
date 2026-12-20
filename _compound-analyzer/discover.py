"""Discovering compounding strategies from unannotated vocabulary.

Pipeline (one run):
  1. Seams. Either the adaptor grammar of agc.py gives every word a posterior
     over seams (and over "not a compound"), or, without it, every seam of
     every word is a candidate with equal weight.
  2. Linking. At a candidate seam the left side L and the right side R must
     each come from an attested word (treebank lemma, or a member named in the
     seed compounds). How well a lemma k yields a side X is the confidence of
     the best induced formation rule k -> X (mgl.py); a change no rule covers
     gets a small prior that shrinks with the length of the change, so new
     changes can enter. Score of an analysis =
        log P(seam) + log score(k1 -> L) + log score(k2 -> R).
  3. Bootstrapping (hard EM). Formation rules are induced from the seeds,
     words are linked, the accepted analyses are added to the rule learner's
     data, the rules re-induced, and the words linked again (3 rounds). A
     change gains confidence by recurring across distinct members, which is
     how a strategy absent from the seeds can be learned.
  4. Decision. A word is a compound if its best score passes a threshold
     tuned on training-side data only: seed compounds (positives) against
     catalogue member lemmas that are not themselves compounds (a stand-in
     for simplex words).

Systems:  seedonly  rules from the seeds, AG seams, no bootstrapping
          noag      bootstrapping, every seam a candidate
          ag        bootstrapping, AG seams (the full system)

Leave-one-strategy-out: --heldout NAME removes that strategy's compounds from
the seeds (they stay in the unannotated vocabulary) and scores the system on
them. --heldout none runs discovery with every seed.

Usage: python discover.py --system ag --heldout s_stem_es [--chains 3 --iters 120 --cascade]
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import time
from collections import Counter, defaultdict
from multiprocessing import Pool

from agc import Model, max_marginal
from common import OUT, corpus_lemmas, load_items, strip
from mgl import Grammar, apply, cls, word_rule
from rules import alts, canon, rows


def lcp_len(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n

DISC = OUT / "discovery"
DISC.mkdir(exist_ok=True)

# ---------------------------------------------------------------- strategies
# Each strategy is defined by its formation change, so that leaving it out removes
# every seed showing that change (defining s_stem_es by the catalogue's stem-class
# tags left 22 seeds with the same οσ -> ησ change in the training data).
STRATEGIES = {
    # name: (predicate on (analysis, left surface, right surface), side, signature on a change (I, A, B))
    "s_stem_es": (lambda a, L, R: canon(a["m2"]).endswith("οσ") and R.endswith("ησ"), 2,
                  lambda I, A, B: A.endswith("οσ") and B.endswith("ησ")),
    "verbal_si": (lambda a, L, R: a["c1"] == "v" and L.endswith("σι") and not canon(a["m1"]).startswith(L), 1,
                  lambda I, A, B: B.endswith("σι")),
    "phron": (lambda a, L, R: canon(a["m2"]).endswith("ην") and R.endswith("ων"), 2,
              lambda I, A, B: A.endswith("ην") and B.endswith("ων")),
    "verbal_tos": (lambda a, L, R: a["c2"] == "v" and R.endswith("τοσ"), 2,
                   lambda I, A, B: B.endswith("τοσ")),
    "lengthening": (lambda a, L, R: R[:1] in "ηω" and canon(a["m2"])[:1] in "αεο", 2,
                    lambda I, A, B: I is not None),
}


# ---------------------------------------------------------------- data
def load(heldout):
    items = load_items()
    R = rows(items)
    held = set()
    if heldout != "none":
        pred = STRATEGIES[heldout][0]
        held = {it["key"] for it, a, L, Rr in R if pred(a, L, Rr)}
    seeds_rows = [(it, a, L, Rr) for it, a, L, Rr in R if it["key"] not in held]
    seeds = {}
    for it, a, L, Rr in seeds_rows:
        seeds.setdefault(it["key"], len(L))
    lex = {}  # key -> (display, cat, freq)
    for lemma, pos, gender, conj, homer, n, forms in corpus_lemmas():
        k = strip(lemma)
        if len(k) >= 1 and (k not in lex or n > lex[k][2]):
            lex[k] = (lemma, pos or "?", n)
    for it, a, L, Rr in seeds_rows:
        for m, c in ((a["m1"], a["c1"]), (a["m2"], a["c2"])):
            for x in alts(m):
                if x and x not in lex:
                    lex[x] = (m, c, 1)
    vocab = [k for k in dict.fromkeys([strip(r[0]) for r in corpus_lemmas()] + [it["key"] for it in items]) if len(k) >= 2]
    heldrows = [(it, a, L, Rr) for it, a, L, Rr in R if it["key"] in held]
    # stand-in negatives: lemmas named as members that are not catalogue headwords
    cat_keys = {it["key"] for it in items}
    neg = sorted({canon(a[m]) for it, a, L, Rr in R for m in ("m1", "m2")
                  if a[m.replace("m", "c")] in ("n", "a", "v")} - cat_keys)
    neg = [k for k in neg if k in set(vocab) and len(k) >= 4]
    return items, seeds_rows, seeds, held, heldrows, lex, vocab, neg


def seed_pairs(seeds_rows, lex, weight=2):
    g1, g2 = [], []
    for it, a, L, Rr in seeds_rows:
        x1, x2 = canon(a["m1"]), canon(a["m2"])
        c1 = lex.get(x1, ("", a["c1"], 0))[1]
        c2 = lex.get(x2, ("", a["c2"], 0))[1]
        for _ in range(weight):
            g1.append((x1, L, (c1, cls(Rr[0]))))
            g2.append((x2, Rr, (c2,)))
    return g1, g2


# ---------------------------------------------------------------- seams
def ag_seams(vocab, seeds, chains, iters, cascade, log):
    """Seam posteriors from adaptor-grammar chains. Chain c clamps only the
    seeds in half c % 2; a seed's posterior is read from the chains that did not
    clamp it, so that seeds can calibrate the compound decision fairly. Every
    other word pools all chains."""
    kw = dict(seed_weight=3.0, hyper=True)
    chains = max(2, chains + chains % 2)
    sl = sorted(seeds)
    halves = [{k: seeds[k] for k in sl[0::2]}, {k: seeds[k] for k in sl[1::2]}]
    pre = None
    if cascade:
        log("cascade: first run (all seeds) to seed the link and suffix caches")
        s = Model(vocab, seeds, rng_seed=99, **kw).run(iters=iters // 2, burn=iters // 4)
        mm = max_marginal(vocab, [s])
        links = Counter(a_[2] for a_, p in mm.values() if a_[0] == "C")
        sufs = Counter(a_[4] for a_, p in mm.values())
        pre = {"link": {x: 5.0 for x, _ in links.most_common(15)}, "suf": {x: 5.0 for x, _ in sufs.most_common(40)}}
        log(f"cascade seeds: links {list(pre['link'])}")
    jobs = [(vocab, halves[c % 2], dict(kw, preseed=pre), iters, 1000 + c) for c in range(chains)]
    with Pool(min(chains, 2)) as pool:
        results = pool.map(_chain, jobs)
    words = list(dict.fromkeys(vocab))
    seams = {}
    for k, w in enumerate(words):
        c = Counter()
        for ci, s in enumerate(results):
            if w in halves[ci % 2]:
                continue
            c.update(s[k])
        tot = sum(c.values())
        d = defaultdict(float)
        for a_, n in c.items():
            d[len(a_[1] + a_[2]) if a_[0] == "C" else None] += n / tot
        seams[w] = dict(d)
    return seams


def _chain(args):
    words, seeds, kw, iters, seed = args
    return Model(words, seeds, rng_seed=seed, **kw).run(iters=iters, burn=iters // 2)


def all_seams(vocab):
    out = {}
    for w in vocab:
        bs = list(range(1, len(w) - 1))
        out[w] = {b: 1.0 / max(1, len(bs)) for b in bs}
    return out


# ---------------------------------------------------------------- linking
class Linker:
    """Scores how well attested lemmas yield the two sides of a seam.

    score(k -> X) = confidence of the best induced rule (right contexts on),
    or, for a change no rule covers, 0.05 * 0.5^(letters changed);
    times P(category of k | side), estimated from the seeds (add-0.5), which
    keeps conjunctions and particles out of member slots without listing them;
    times (1 + frequency of k)^0.05, a tie-breaker towards common words."""

    def __init__(self, lex, g1_pairs, g2_pairs, catp):
        self.lex = lex
        self.G1 = Grammar(g1_pairs, right=True)
        self.G2 = Grammar(g2_pairs, right=True)
        self.catp = catp
        self.by3 = defaultdict(list)
        for k, (disp, cat, n) in lex.items():
            for j in range(1, 4):
                self.by3[k[:j]].append(k)
        for v in self.by3.values():
            v.sort(key=lambda k: -lex[k][2])
        self.out_cache = {}

    def outputs(self, G, k, cond):
        key = (id(G), k, cond)
        if key not in self.out_cache:
            self.out_cache[key] = {o: c for o, c, i in G.generate(k, cond, 10 ** 6) if c > 0}
        return self.out_cache[key]

    def score(self, side, k, X, cond):
        G = self.G1 if side == 1 else self.G2
        c = self.outputs(G, k, cond).get(X)
        if not c:
            I, A, B = word_rule(k, X, (), right=True)[:3]
            c = 0.05 * 0.5 ** (len(A) + len(B) + (1 if I else 0))
        cat = self.lex[k][1]
        return math.log(c) + math.log(self.catp[side].get(cat, self.catp[side]["_unk"])) \
            + 0.05 * math.log(1 + self.lex[k][2])

    def cands_left(self, L, w):
        need = max(1, min(3, len(L) - 1))
        return sorted((k for k in self.by3.get(L[:need], [])[:400] if k != w), key=lambda k: -lcp_len(k, L))[:15]

    def cands_right(self, R, w):
        # two letters, not three: ablaut and other root-vowel changes often hit the
        # third letter (φρην -> -φρων)
        need = min(2, len(R))
        out = [k for k in self.by3.get(R[:need], [])[:400] if k != w]
        if R[:1] in "ηω":
            for v in "αεο":
                out += [k for k in self.by3.get(v + R[1:need], [])[:200] if k != w]
        alt = [R] + ([v + R[1:] for v in "αεο"] if R[:1] in "ηω" else [])
        out = list(dict.fromkeys(out))
        return sorted(out, key=lambda k: -max(lcp_len(k, x) for x in alt))[:30]

    def per_seam(self, w, seams, top=3):
        """Candidate analyses (score, seam, k1, k2, P(seam)): at every seam the
        top members on each side, all combinations."""
        out = []
        for b, p in seams.items():
            if b is None or p <= 0 or not (0 < b < len(w) - 1):
                continue
            L, R = w[:b], w[b:]
            bl = sorted(((self.score(1, k, L, (self.lex[k][1], cls(R[0]))), k) for k in self.cands_left(L, w)), reverse=True)[:top]
            br = sorted(((self.score(2, k, R, (self.lex[k][1],)), k) for k in self.cands_right(R, w)), reverse=True)[:top]
            for sl, k1 in bl:
                for sr, k2 in br:
                    out.append((math.log(p) + sl + sr, b, k1, k2, p))
        return out


def category_prior(seeds_rows, lex):
    catp = {}
    for side, m in ((1, "m1"), (2, "m2")):
        c = Counter(lex.get(canon(a[m]), ("", a[m.replace("m", "c")], 0))[1] for it, a, L, R in seeds_rows)
        cats = set(c) | {v[1] for v in lex.values()}
        tot = sum(c.values()) + 0.5 * len(cats)
        catp[side] = {k: (c.get(k, 0) + 0.5) / tot for k in cats}
        catp[side]["_unk"] = 0.5 / tot
    return catp


def auc_of(pos, neg):
    """Probability that a random positive outscores a random negative."""
    import numpy as np
    s = np.array(pos + neg)
    r = s.argsort().argsort().astype(float) + 1
    # average ranks over ties
    for v in np.unique(s):
        m = s == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    n1, n0 = len(pos), len(neg)
    return float((r[:n1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def rep(seeds_rows, weight=2):
    """seed_pairs repeats each seed row `weight` times; this lines rows up with pairs."""
    for r in seeds_rows:
        for _ in range(weight):
            yield r


FLOOR = -25.0


def features(score, pnc, use_ag):
    """Score clipped at FLOOR (words with no analysis at all get FLOOR, and
    unclipped outliers flattened the fitted curve), plus, with the adaptor
    grammar, log P(compound) from its seam posterior."""
    f = [max(FLOOR, score)]
    if use_ag:
        f.append(math.log(max(1e-4, 1.0 - pnc)))
    return f


def calibrate(pos, neg, prior=0.25):
    """P(compound | features): logistic regression of cross-fitted seeds
    against stand-in simplex words, classes balanced, then the intercept moved
    to the assumed share of compounds in the vocabulary."""
    from sklearn.linear_model import LogisticRegression
    import numpy as np
    X = np.array(pos + neg, dtype=float)
    y = np.array([1] * len(pos) + [0] * len(neg))
    m = LogisticRegression(class_weight="balanced").fit(X, y)
    w, b = m.coef_[0].astype(float), float(m.intercept_[0]) + math.log(prior / (1 - prior))
    return lambda f: 1 / (1 + math.exp(-max(-50.0, min(50.0, float(np.dot(w, f)) + b)))), (w.tolist(), b)


def threshold(scores_pos, scores_neg, max_fp=0.05):
    """Precision-first cut: the lowest score that lets through at most max_fp of
    the stand-in simplex words. Returns the cut and the share of seeds above it.
    (Maximising F1 instead let a third of the simplex words through, and the
    bootstrapping then learned from them.)"""
    neg = sorted(scores_neg, reverse=True)
    k = int(len(neg) * max_fp)
    t = neg[k] + 1e-9 if k < len(neg) else -1e9
    recall = sum(s >= t for s in scores_pos) / max(1, len(scores_pos))
    return t, recall


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", choices=["seedonly", "noag", "ag"], default="ag")
    ap.add_argument("--heldout", default="none")
    ap.add_argument("--chains", type=int, default=3)
    ap.add_argument("--iters", type=int, default=120)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--cascade", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--accept", type=float, default=0.5, help="only words with P(compound) at least this feed the rule learner")
    ap.add_argument("--prior", type=float, default=0.25, help="assumed share of compounds in the unannotated vocabulary")
    args = ap.parse_args()
    name = f"{args.system}{'_casc' if args.cascade else ''}{args.tag}__{args.heldout}"
    logf = open(DISC / f"{name}.log", "w", encoding="utf8")

    def log(m):
        print(m, flush=True)
        logf.write(m + "\n")
        logf.flush()

    t0 = time.time()
    items, seeds_rows, seeds, held, heldrows, lex, vocab, neg = load(args.heldout)
    log(f"{name}: vocab {len(vocab)}, seeds {len(seeds)}, held out {len(held)}, stand-in negatives {len(neg)}")
    if args.system == "noag":
        seams = all_seams(vocab)
    else:
        cache = DISC / f"seams_{args.heldout}_c{args.chains}_i{args.iters}{'_casc' if args.cascade else ''}.pkl"
        if cache.exists():
            seams = pickle.loads(cache.read_bytes())
            log(f"AG seams read from {cache.name}")
        else:
            seams = ag_seams(vocab, seeds, args.chains, args.iters, args.cascade, log)
            cache.write_bytes(pickle.dumps(seams))
            log(f"AG done {time.time()-t0:.0f}s")
    g1s, g2s = seed_pairs(seeds_rows, lex)
    seed_g1, seed_g2 = Grammar(g1s, right=True), Grammar(g2s, right=True)
    catp = category_prior(seeds_rows, lex)
    rounds = 1 if args.system == "seedonly" else args.rounds
    pool_words = [w for w in vocab if w not in seeds]
    soft1, soft2 = [], []
    use_ag = args.system != "noag"

    def feat(w, score):
        return features(score, seams[w].get(None, 0.0), use_ag)

    # Cross-fitting over the whole vocabulary: every word is scored by a grammar
    # that was trained neither on it as a seed nor on its own analyses from the
    # previous round. (With one shared grammar, each pool word's own soft
    # analyses confirmed it in the next round, so simplex stand-ins rose above
    # the held-out seeds and the calibration turned upside down.)
    fold = {w: i % 2 for i, w in enumerate(sorted(vocab))}
    soft1 = soft2 = [[], []]
    best = None
    for rnd in range(rounds):
        soft_in = (soft1, soft2)
        lks = []
        for j in (0, 1):
            other = 1 - j
            sg1 = [x for x, r in zip(g1s, rep(seeds_rows)) if fold.get(r[0]["key"], 0) == other]
            sg2 = [x for x, r in zip(g2s, rep(seeds_rows)) if fold.get(r[0]["key"], 0) == other]
            lks.append(Linker(lex, sg1 + soft1[other], sg2 + soft2[other], catp))
        cand = {w: lks[fold[w]].per_seam(w, seams[w]) for w in vocab}
        res = {w: max(c) if c else None for w, c in cand.items()}
        pos = [feat(w, res[w][0] if res.get(w) else FLOOR) for w in seeds]
        negs = [feat(w, res[w][0] if res.get(w) else FLOOR) for w in neg]
        cal, coef = calibrate(pos, negs, prior=args.prior)
        pcomp = {w: cal(feat(w, r[0] if r else FLOOR)) for w, r in res.items()}
        acc = {w: r for w, r in res.items() if r and pcomp[w] >= 0.5 and w not in seeds}
        rec = sum(cal(f) >= 0.5 for f in pos) / len(pos)
        fpr = sum(cal(f) >= 0.5 for f in negs) / len(negs)
        log(f"round {rnd}: calibration {[round(x, 3) for x in coef[0]]} {coef[1]:.2f}; cross-fitted seeds accepted "
            f"{rec:.3f}, stand-in simplex words accepted {fpr:.3f}; accepted {len(acc)} of {len(pool_words)} non-seed "
            f"words  {time.time()-t0:.0f}s")
        # early stopping: keep the round whose linking scores separate the
        # cross-fitted seeds from the stand-in simplex words best (AUC); later
        # rounds can learn from their own mistakes and lose that separation
        auc = auc_of([f[0] for f in pos], [f[0] for f in negs])
        log(f"  linking-score AUC, seeds vs stand-ins: {auc:.3f}")
        if best is None or auc > best["auc"]:
            best = dict(auc=auc, rnd=rnd, res=res, pcomp=pcomp, acc=acc, rec=rec, fpr=fpr, coef=coef, soft_in=soft_in)
        soft1, soft2 = [[], []], [[], []]
        for w in pool_words:
            c = cand[w]
            if not c:
                continue
            m = max(x[0] for x in c)
            z = sum(math.exp(x[0] - m) for x in c)
            pc = pcomp[w] if pcomp[w] >= args.accept else 0.0
            if pc == 0.0:
                continue
            for (s_, b, k1, k2, p) in c:
                wgt = pc * math.exp(s_ - m) / z
                if wgt < 0.01:
                    continue
                L, R = w[:b], w[b:]
                soft1[fold[w]].append((k1, L, (lex[k1][1], cls(R[0])), wgt))
                soft2[fold[w]].append((k2, R, (lex[k2][1],), wgt))
        log(f"  soft pairs for the next round: {len(soft1[0]) + len(soft1[1])} "
            f"(total weight {sum(x[3] for f in soft1 for x in f):.0f})")
    res, pcomp, acc, rec, fpr, coef = (best[k] for k in ("res", "pcomp", "acc", "rec", "fpr", "coef"))
    soft1, soft2 = best["soft_in"]
    log(f"kept round {best['rnd']} (AUC {best['auc']:.3f}); {len(acc)} non-seed words accepted")
    extra1 = [(k1, w[:b], (lex[k1][1], cls(w[b])), 1.0) for w, (s, b, k1, k2, p) in acc.items()]
    extra2 = [(k2, w[b:], (lex[k2][1],), 1.0) for w, (s, b, k1, k2, p) in acc.items()]

    # ---- strategy inventory: rules that recur over distinct discovered members
    G1 = Grammar(g1s + soft1[0] + soft1[1], right=True)
    G2 = Grammar(g2s + soft2[0] + soft2[1], right=True)

    def change_of(r):
        """A rule's change with its right context folded in: η -> ω / _ν# is
        reported as ην -> ων, and a class context as V or C."""
        I, A, B, rk, rl = r[0], r[1], r[2], r[7], r[8]
        ctx = (rk or "") + rl
        return (I, A + ctx, B + ctx)

    def inventory(G, seedG, discovered):
        hits = defaultdict(set)
        for x, y, c, _w in discovered:
            for i in G.candidates(x):
                r = G.rules[i]
                if not r[5] and apply(r, x, c) == y:
                    hits[change_of(r)].add(x)
        seed_changes = Counter()
        for i, r in enumerate(seedG.rules):
            ch = change_of(r)
            seed_changes[ch] = max(seed_changes[ch], seedG.hits[i])
        out = []
        for ch, xs in hits.items():
            if len(xs) >= 3:
                out.append({"change": [ch[0], ch[1], ch[2]], "members": len(xs), "seed_hits": seed_changes.get(ch, 0),
                            "new": seed_changes.get(ch, 0) < 2, "examples": sorted(xs)[:8]})
        return sorted(out, key=lambda d: -d["members"])

    inv1 = inventory(G1, seed_g1, extra1)
    inv2 = inventory(G2, seed_g2, extra2)

    # ---- held-out evaluation
    report = {"name": name, "system": args.system, "heldout": args.heldout, "n_heldout": len(held),
              "calibration": coef, "round_kept": best["rnd"], "auc": best["auc"], "accepted": len(acc), "pool": len(pool_words),
              "seed_recall_crossfit": rec, "standin_fp": fpr,
              "new_rules_G1": sum(d["new"] for d in inv1), "new_rules_G2": sum(d["new"] for d in inv2)}
    if held:
        pred, side, sig = STRATEGIES[args.heldout]
        per = []
        for key in sorted(held):
            golds = [(a, L, Rr) for it, a, L, Rr in heldrows if it["key"] == key]
            ok = {}
            # 'forced' scores the best analysis whether or not it passed the
            # threshold, comparable to analyzers that assume a compound
            for mode, r in (("", acc.get(key)), ("forced_", res.get(key))):
                ok[mode + "detected"] = r is not None
                for m in ("seam", "m1", "m2"):
                    ok[mode + m] = False
                if r is not None:
                    s_, b, k1, k2, _p = r
                    for a, L, Rr in golds:
                        if b == len(L):
                            ok[mode + "seam"] = True
                            ok[mode + "m1"] |= k1 in alts(a["m1"])
                            ok[mode + "m2"] |= k2 in alts(a["m2"])
                ok[mode + "all"] = ok[mode + "seam"] and ok[mode + "m1"] and ok[mode + "m2"]
            per.append(ok)
        for m in per[0]:
            report[m] = sum(p[m] for p in per) / len(per)
        inv = inv1 if side == 1 else inv2
        match = [d for d in inv if sig(*d["change"])]
        report["strategy_rules"] = match[:5]
        # formation recovery: does the grammar now generate the held-out
        # compounds' member forms as its first choice? seed-only vs final grammar
        for tag, G in (("seed", seed_g2 if side == 2 else seed_g1), ("final", G2 if side == 2 else G1)):
            hit = []
            for it, a, L, Rr in heldrows:
                x = canon(a["m2"] if side == 2 else a["m1"])
                cat = lex.get(x, ("", a["c2"] if side == 2 else a["c1"], 0))[1]
                cond, y = ((cat,), Rr) if side == 2 else ((cat, cls(Rr[0])), L)
                hit.append(G.generate(x, cond, 1)[0][0] == y)
            report[f"form_top1_{tag}"] = sum(hit) / len(hit)
        report["strategy_recovered"] = any(d["members"] >= 3 for d in match)
        log(f"held-out {args.heldout}: " + ", ".join(f"{m} {100*report[m]:.1f}" for m in ("detected", "seam", "m1", "m2", "all", "forced_seam", "forced_all"))
            + f"; member form top-1 seed {100*report['form_top1_seed']:.1f} -> final {100*report['form_top1_final']:.1f}"
            + f"; strategy rule recovered: {report['strategy_recovered']} "
            + str([(d['change'], d['members'], d['seed_hits']) for d in match[:3]]))
    with open(DISC / f"{name}.json", "w", encoding="utf8") as f:
        json.dump({"report": report, "inventory_G1": inv1[:60], "inventory_G2": inv2[:60]}, f, ensure_ascii=False, indent=1)
    with open(DISC / f"{name}_analyses.tsv", "w", encoding="utf8") as f:
        f.write("word\tseam\tleft\tright\tmember1\tmember2\tscore\tp_compound\tseed\n")
        for w, r in sorted(res.items()):
            if r and (pcomp[w] >= 0.5 or w in seeds):
                s, b, k1, k2, _p = r
                f.write(f"{w}\t{b}\t{w[:b]}\t{w[b:]}\t{lex[k1][0]}\t{lex[k2][0]}\t{s:.2f}\t{pcomp[w]:.3f}\t{int(w in seeds)}\n")
    log(f"done {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
