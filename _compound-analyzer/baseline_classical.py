"""B2: classical feature-based pipeline.

1. Seam: a logistic-regression ranker scores every cut position of the
   stripped headword from character n-grams around the cut and lexicon
   features (is the left side a known first-member surface, is the right
   side a corpus lemma, ...). The best-scoring position wins.
2. Member lemmas: the surface on each side is looked up in the training
   fold (surface -> member counts). Unknown surfaces get an edit script
   (cut n letters from the end, append a string), picked by a logistic-
   regression classifier over suffix features; among the top scripts the
   first one that yields a known lemma is taken (lemmatiser in the style of
   Chrupała 2008). Marks are restored from the training members and the
   corpus lemma list.
3. Categories: a member seen in training takes its commonest (category,
   subcategory); otherwise a classifier over the member's suffixes and its
   corpus part of speech decides.
"""
from collections import Counter, defaultdict

from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression

from common import corpus_lemmas, cut_at, folds, load_items, split, strip, write_predictions

VOW = set("αεηιουω")
CORPUS = corpus_lemmas()
CORP_KEYS = Counter()
CORP_POS = {}
CORP_ACC = {}
for lemma, pos, gender, conj, homer, n, forms in CORPUS:
    k = strip(lemma)
    if n > CORP_KEYS.get(k, -1):
        CORP_ACC[k] = lemma
        CORP_POS[k] = pos or "?"
    CORP_KEYS[k] = max(CORP_KEYS[k], n)
CORP_PREFIX = set()
for k in CORP_KEYS:
    for j in range(3, len(k) + 1):
        CORP_PREFIX.add(k[:j])


def cut_feats(k, i, S1, S2):
    L, R = k[:i], k[i:]
    f = {"bias": 1, f"len_l={min(len(L), 8)}": 1, f"len_r={min(len(R), 10)}": 1}
    for n in range(1, 5):
        if len(L) >= n:
            f[f"L{n}={L[-n:]}"] = 1
        if len(R) >= n:
            f[f"R{n}={R[:n]}"] = 1
    f[f"LR={L[-1:]}|{R[:1]}"] = 1
    if len(L) <= 6:
        f[f"Lfull={L}"] = 1
    Lx = L[:-1] if L[-1] in VOW and len(L) > 1 else L
    f["L_in_s1"] = L in S1
    f["Lx_in_s1"] = Lx in S1
    f["L_corp_prefix"] = len(L) >= 3 and L in CORP_PREFIX
    f["Lx_corp_prefix"] = len(Lx) >= 3 and Lx in CORP_PREFIX
    f["R_in_s2"] = R in S2
    f["R_corp"] = R in CORP_KEYS
    for cut in (1, 2, 3):
        st = R[:-cut]
        if len(st) >= 3:
            f[f"Rst{cut}_corp_prefix"] = st in CORP_PREFIX
            f[f"Rst{cut}_s2stem"] = any(s.startswith(st) for s in S2) if len(st) >= 3 else False
    return {k_: v for k_, v in f.items() if v}


def edit_script(s, t):
    p = 0
    while p < min(len(s), len(t)) and s[p] == t[p]:
        p += 1
    return (len(s) - p, t[p:])


def apply_script(s, sc):
    cut, add = sc
    return (s[: len(s) - cut] if cut else s) + add


def suffix_feats(s, side):
    f = {"bias": 1, f"side={side}": 1, f"len={min(len(s), 8)}": 1}
    for n in range(1, 5):
        if len(s) >= n:
            f[f"suf{n}={s[-n:]}"] = 1
    for n in range(1, 3):
        if len(s) >= n:
            f[f"pre{n}={s[:n]}"] = 1
    return f


def clf(X, y, C=1.0):
    v = DictVectorizer()
    m = LogisticRegression(C=C, max_iter=3000)
    m.fit(v.fit_transform(X), y)
    return v, m


def run_fold(train, test):
    golds = [(it, a) for it in train for a in it["gold"] if a["boundary"]]
    S1 = {it["key"][: a["boundary"]] for it, a in golds}
    S2 = {it["key"][a["boundary"]:] for it, a in golds}

    # 1. seam ranker
    X, y = [], []
    for it in train:
        k = it["key"]
        pos = {a["boundary"] for a in it["gold"] if a["boundary"]}
        if not pos:
            continue
        for i in range(1, len(k) - 1):
            X.append(cut_feats(k, i, S1, S2))
            y.append(int(i in pos))
    vb, mb = clf(X, y)

    # 2. members
    surf2mem = {1: defaultdict(Counter), 2: defaultdict(Counter)}
    acc = defaultdict(Counter)  # stripped -> accented member spellings
    for it, a in golds:
        k, b = it["key"], a["boundary"]
        for side, s, m in ((1, k[:b], a["m1"]), (2, k[b:], a["m2"])):
            if m:
                surf2mem[side][s][m] += 1
                acc[strip(m)][m] += 1
    known = set(acc) | set(CORP_KEYS)
    sc_models = {}
    for side in (1, 2):
        Xs, ys = [], []
        for s, cnt in surf2mem[side].items():
            for m, n in cnt.items():
                for _ in range(n):
                    Xs.append(suffix_feats(s, side))
                    ys.append(repr(edit_script(s, strip(m))))
        sc_models[side] = clf(Xs, ys)

    def restore(key):
        if key in acc:
            return acc[key].most_common(1)[0][0]
        return CORP_ACC.get(key, key)

    def member(side, s):
        if s in surf2mem[side]:
            return surf2mem[side][s].most_common(1)[0][0]
        v, m = sc_models[side]
        probs = m.predict_proba(v.transform([suffix_feats(s, side)]))[0]
        order = probs.argsort()[::-1][:10]
        cands = [apply_script(s, eval(m.classes_[j])) for j in order]
        for c in cands:
            if c in known:
                return restore(c)
        return restore(cands[0])

    # 3. categories
    info = {1: defaultdict(Counter), 2: defaultdict(Counter)}
    Xc, yc = [], []
    for it, a in golds:
        for side, m, c, s in ((1, a["m1"], a["c1"], a["s1"]), (2, a["m2"], a["c2"], a["s2"])):
            if not m:
                continue
            info[side][m][(c, s)] += 1
            f = suffix_feats(strip(m), side)
            f[f"pos={CORP_POS.get(strip(m), 'none')}"] = 1
            Xc.append(f)
            yc.append(f"{c}\t{s}")
    vc, mc = clf(Xc, yc)

    def cats(side, m):
        if m in info[side]:
            return info[side][m].most_common(1)[0][0]
        other = info[3 - side].get(m)
        if other:
            return other.most_common(1)[0][0]
        f = suffix_feats(strip(m), side)
        f[f"pos={CORP_POS.get(strip(m), 'none')}"] = 1
        return tuple(mc.predict(vc.transform([f]))[0].split("\t"))

    out = []
    for it in test:
        k = it["key"]
        if len(k) < 3:
            out.append({"lemma": it["lemma"], "nbest": []})
            continue
        cuts = list(range(1, len(k) - 1))
        p = mb.predict_proba(vb.transform([cut_feats(k, i, S1, S2) for i in cuts]))[:, 1]
        ranked = sorted(zip(cuts, p), key=lambda x: -x[1])[:5]
        nbest = []
        for i, pi in ranked:
            m1, m2 = member(1, k[:i]), member(2, k[i:])
            (c1, s1), (c2, s2) = cats(1, m1), cats(2, m2)
            l, r = cut_at(it["lemma"], i)
            nbest.append({"seg": f"{l}+{r}", "boundary": i, "m1": m1, "c1": c1, "s1": s1,
                          "m2": m2, "c2": c2, "s2": s2, "score": float(pi)})
        out.append({"lemma": it["lemma"], "nbest": nbest})
    return out


if __name__ == "__main__":
    items = load_items()
    fold_ids = folds(items)
    preds = []
    for fold in range(5):
        train, _, test = split(items, fold_ids, fold)
        for r in run_fold(train, test):
            preds.append({"fold": fold, **r})
        print("fold", fold, "done", flush=True)
    write_predictions("B2_classical", preds)
