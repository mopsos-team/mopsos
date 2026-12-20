"""Adaptor grammar for compound discovery (Johnson, Griffiths & Goldwater 2007).

The grammar only states the shape of a word:

    Word      -> Simplex | Compound
    Simplex   -> Stem Suffix
    Compound  -> Stem Link Stem Suffix          (Link may be empty)

Stem, Link and Suffix are adapted: each is a Pitman-Yor process over strings
(Pitman & Yor 1997) whose base distribution knows only letter frequencies and
a length distribution. Nothing tells the model which links, suffixes or
stems exist. One Stem cache serves simplex words and both compound members,
so a word is analysed as a compound when its parts recur as stems elsewhere
in the vocabulary: compound members are words.

Words are lemma types without marks (common.strip), each counted once
(type-based adaptation, as is usual for morphology). Inference is collapsed
Gibbs sampling over whole-word analyses, enumerating every parse of a word.
The model uses the minimal-path approximation: each distinct string sits at
one table.

Improvements from later work, each switchable:
  seeds       semi-supervised AG (Sirts & Goldwater 2013): annotated compounds
              keep their seam fixed (Stem+Link = annotated first-member
              surface) while the rest of the analysis is resampled.
  seed_weight labelled words count more than unlabelled ones. Sirts &
              Goldwater (2013) note that their semi-supervised AG lacked this,
              while other semi-supervised systems weight labelled data
              (e.g. Morfessor FlatCat, Grönroos et al. 2014).
  hyper       sample the Pitman-Yor hyperparameters a, b by slice sampling
              (Johnson & Goldwater 2009).
  chains, mm  several chains, then the most frequent analysis of each word
              over all collected samples: maximum marginal decoding
              (Johnson & Goldwater 2009).
  batch init  every word starts from a random analysis at once (Johnson &
              Goldwater 2009 compare batch and incremental initialisation).
  cascade     a first run's most frequent links and suffixes are seeded into
              the caches of a second run (the Cascaded setting of Eskander
              et al. 2016), see discover.py.
Table label resampling (Johnson & Goldwater 2009) does not apply: the grammar
has no adapted nonterminal inside another.
"""
from __future__ import annotations

import math
import random
from collections import Counter

import numpy as np
from scipy.special import gammaln

MAX_LINK, MAX_SUF, MIN_STEM2 = 2, 5, 2
CATS = ("stem", "link", "suf")


class PYP:
    """Pitman-Yor cache over interned strings, minimal-path tables."""

    def __init__(self, p0: np.ndarray, a=0.5, b=10.0):
        self.p0 = p0
        self.n = np.zeros(len(p0))
        self.a, self.b = a, b
        self.N = 0.0
        self.T = 0

    def add(self, i, w):
        if self.n[i] <= 0 and w > 0:
            self.T += 1
        self.n[i] += w
        self.N += w
        if self.n[i] <= 1e-9 and w < 0:
            self.n[i] = 0.0
            self.T -= 1

    def prob(self, ids):
        n = self.n[ids]
        occ = n > 0
        return (np.where(occ, n - self.a, 0.0) + (self.b + self.a * self.T) * self.p0[ids]) / (self.N + self.b)

    def loglik(self, a, b):
        n = self.n[self.n > 0]
        T, N = len(n), n.sum()
        if T == 0:
            return 0.0
        k = np.arange(1, T)
        return (np.log(b + k * a).sum() - (gammaln(b + N) - gammaln(b + 1))
                + (gammaln(n - a) - gammaln(1 - a)).sum())


def slice1(f, x, lo, hi, w=0.5, steps=20):
    """Univariate slice sampler with stepping out (Neal 2003)."""
    fx = f(x)
    y = fx + math.log(random.random())
    l = max(lo, x - w * random.random())
    r = min(hi, l + w)
    while l > lo and f(l) > y:
        l = max(lo, l - w)
    while r < hi and f(r) > y:
        r = min(hi, r + w)
    for _ in range(steps):
        x1 = random.uniform(l, r)
        if f(x1) > y:
            return x1
        if x1 < x:
            l = x1
        else:
            r = x1
    return x


class Model:
    def __init__(self, words, seeds=None, seed_weight=3.0, hyper=True, preseed=None, rng_seed=0):
        """words: stripped keys; seeds: {key: seam}; preseed: {cat: {string: pseudo-count}}."""
        random.seed(rng_seed)
        np.random.seed(rng_seed)
        self.words = list(dict.fromkeys(words))
        self.seeds = seeds or {}
        self.sw = seed_weight
        self.hyper = hyper
        chars = Counter(c for w in self.words for c in w)
        tot = sum(chars.values())
        self.q = {c: n / tot for c, n in chars.items()}
        self.ix = {c: {} for c in CATS}
        self.strs = {c: [] for c in CATS}
        self.parses = []
        for w in self.words:
            self.parses.append(self._enumerate(w, self.seeds.get(w)))
        p0 = {c: np.array([self._p0(c, s) for s in self.strs[c]]) for c in CATS}
        self.pyp = {c: PYP(p0[c]) for c in CATS}
        self.kind = np.zeros(2)  # simplex, compound weights
        if preseed:
            for c, d in preseed.items():
                for s, cnt in d.items():
                    if s in self.ix[c]:
                        self.pyp[c].add(self.ix[c][s], cnt)
        self.state = [None] * len(self.words)

    # ---------------------------------------------------------------- parses
    def _id(self, cat, s):
        d = self.ix[cat]
        if s not in d:
            d[s] = len(self.strs[cat])
            self.strs[cat].append(s)
        return d[s]

    def _enumerate(self, w, seam):
        n = len(w)
        rows = []
        if seam is None:
            for j in range(2, n + 1):
                if n - j <= MAX_SUF:
                    rows.append((0, self._id("stem", w[:j]), -1, -1, self._id("suf", w[j:])))
        for i in range(1, n):
            for l in range(0, MAX_LINK + 1):
                if seam is not None and i + l != seam:
                    continue
                for j in range(i + l + MIN_STEM2, n + 1):
                    if n - j > MAX_SUF:
                        continue
                    rows.append((1, self._id("stem", w[:i]), self._id("link", w[i:i + l]),
                                 self._id("stem", w[i + l:j]), self._id("suf", w[j:])))
        if not rows:  # a seed whose seam leaves no room: fall back to the free parses
            return self._enumerate(w, None)
        return np.array(rows, dtype=np.int64)

    def _p0(self, cat, s):
        """Base distribution: letter frequencies times a length distribution.
        Stems: Poisson(5) length (a geometric length prior made the model split
        words into many 2-letter 'stems'); links and suffixes: short."""
        letters = math.prod(self.q.get(c, 1e-4) for c in s)
        L = len(s)
        if cat == "stem":
            return letters * math.exp(-5.0) * 5.0 ** L / math.factorial(L)
        if cat == "link":
            return letters * [0.7, 0.2, 0.1][L]
        return letters * 0.5 * 0.5 ** L

    # ---------------------------------------------------------------- counts
    def _apply(self, k, row, w):
        kind, s1, li, s2, su = row
        self.kind[kind] += w
        self.pyp["stem"].add(s1, w)
        self.pyp["suf"].add(su, w)
        if kind:
            self.pyp["link"].add(li, w)
            self.pyp["stem"].add(s2, w)

    def weight(self, k):
        return self.sw if self.words[k] in self.seeds else 1.0

    def probs(self, k, temp=1.0):
        P = self.parses[k]
        pk = (self.kind + 1.0) / (self.kind.sum() + 2.0)
        st = self.pyp["stem"]
        p = st.prob(P[:, 1]) * self.pyp["suf"].prob(P[:, 4])
        comp = P[:, 0] == 1
        if comp.any():
            pc = np.ones(len(P))
            pc[comp] = st.prob(P[comp, 3]) * self.pyp["link"].prob(P[comp, 2])
            p = p * pc
        p = p * np.where(comp, pk[1], pk[0])
        if temp != 1.0:
            p = p ** (1.0 / temp)
        s = p.sum()
        return p / s if s > 0 else np.full(len(P), 1.0 / len(P))

    # ---------------------------------------------------------------- inference
    def init(self):
        """Batch initialisation: a random analysis for every word at once."""
        for k, P in enumerate(self.parses):
            r = P[random.randrange(len(P))]
            self.state[k] = r
            self._apply(k, r, self.weight(k))

    def sweep(self, temp=1.0):
        order = list(range(len(self.words)))
        random.shuffle(order)
        for k in order:
            w = self.weight(k)
            self._apply(k, self.state[k], -w)
            p = self.probs(k, temp)
            r = self.parses[k][np.random.choice(len(p), p=p)]
            self.state[k] = r
            self._apply(k, r, w)

    def sample_hyper(self):
        for c in CATS:
            y = self.pyp[c]
            y.a = slice1(lambda a: y.loglik(a, y.b), y.a, 1e-3, 0.999, w=0.2)
            # b ~ Gamma(10, 0.1) prior, sampled on log scale
            f = lambda lb: y.loglik(y.a, math.exp(lb)) + 10 * lb - 0.1 * math.exp(lb)
            y.b = math.exp(slice1(f, math.log(y.b), -5, 9, w=1.0))

    def analysis(self, k):
        kind, s1, li, s2, su = self.state[k]
        S = self.strs
        if kind == 0:
            return ("S", S["stem"][s1], "", "", S["suf"][su])
        return ("C", S["stem"][s1], S["link"][li], S["stem"][s2], S["suf"][su])

    def run(self, iters=150, burn=75, every=5, anneal=30, log=None):
        self.init()
        samples = [Counter() for _ in self.words]
        for it in range(iters):
            temp = max(1.0, 3.0 - 2.0 * it / anneal) if anneal else 1.0
            self.sweep(temp)
            if self.hyper:
                self.sample_hyper()
            if it >= burn and (it - burn) % every == 0:
                for k in range(len(self.words)):
                    samples[k][self.analysis(k)] += 1
            if log and it % 10 == 0:
                log(f"  it {it} T={temp:.2f} compounds={self.kind[1]:.0f} "
                    + " ".join(f"{c}:a={self.pyp[c].a:.2f},b={self.pyp[c].b:.1f}" for c in CATS))
        return samples


def run_chain(args):
    words, seeds, kw, iters, seed = args
    m = Model(words, seeds, rng_seed=seed, **kw)
    return m.run(iters=iters, burn=iters // 2)


def max_marginal(words, chains_samples):
    """Most frequent analysis of each word over every chain's samples."""
    words = list(dict.fromkeys(words))
    out = {}
    for k, w in enumerate(words):
        c = Counter()
        for s in chains_samples:
            c.update(s[k])
        a, n = c.most_common(1)[0]
        out[w] = (a, n / sum(c.values()))
    return out
