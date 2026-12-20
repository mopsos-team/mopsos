"""Rule induction in the style of the Minimal Generalization Learner
(Albright 2002; Albright & Hayes 2003), for string mappings x -> y.

A rule is   I + A -> B / [klass] lit _ [rk] rl #   [cond]
  I      optional change of the first letter (composition lengthening,
         e.g. ο -> ω in ὄνομα -> -ωνυμος); None if the first letter is kept
  A, B   the change: A is replaced by B
  lit    literal left context (letters just before A)
  klass  'V' or 'C': the letter before lit must be a vowel / consonant, or None
  anch   True for word-specific rules: lit is the whole stem, nothing before it
  rk, rl right context: optionally one letter of class rk, then the literal rl,
         then the end of the word. Empty unless right=True (see word_rule).
  cond   tuple of morphological conditions; '*' matches anything

Word-specific rules are read off each training pair; every two rules with
the same change are then generalised by keeping the context they share (and
the class of the next letter if both agree), and the conditions they share.
One round of pairwise generalisation is done, not the full iteration of the
original learner.

Each rule is scored on the training pairs: scope = (weighted) pairs it
applies to, hits = pairs where it gives the right output. Confidence is the
lower limit of the 75% confidence interval of the reliability hits/scope
after Mikheev's adjustment (normal approximation), as in Albright & Hayes
(2003). To produce an output, every applicable rule proposes one and each
candidate takes the confidence of its best rule.
"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import combinations

VOW = set("αεηιουω")
LENGTHEN = ({"α", "ε", "ο"}, {"η", "ω"})


def cls(ch: str) -> str:
    return "V" if ch in VOW else "C"


def lcp(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def lcs(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return a[len(a) - n:] if n else ""


def word_rule(x: str, y: str, cond: tuple, right: bool = False):
    """Word-specific rule for x -> y. With right=True the material the changed
    tails share at the end becomes right context, so φρην -> φρων is
    η -> ω / φρ_ν# rather than ην -> ων / φρ_#, and can generalise with other
    root-vowel changes before a final consonant."""
    I = None
    if x and y and x[0] != y[0] and x[0] in LENGTHEN[0] and y[0] in LENGTHEN[1]:
        I = (x[0], y[0])
        x, y = x[1:], y[1:]
    p = lcp(x, y)
    A, B = x[p:], y[p:]
    rl = ""
    if right and A and B:
        s = min(len(lcs(A, B)), len(A) - 1, len(B) - 1)
        if s > 0:
            rl = A[len(A) - s:]
            A, B = A[: len(A) - s], B[: len(B) - s]
    return (I, A, B, x[:p], None, True, tuple(cond), None, rl)


def generalise(r1, r2):
    """Minimal generalisation of two rules with the same change; None if their
    right contexts cannot be covered by one context."""
    I, A, B, l1, _, _, c1, rk1, rl1 = r1
    l2, c2, rk2, rl2 = r2[3], r2[6], r2[7], r2[8]
    if (rk1, rl1) == (rk2, rl2):
        rk, rl = rk1, rl1
    elif rk1 is None and rk2 is None and len(rl1) == len(rl2) >= 1 and rl1[1:] == rl2[1:] \
            and cls(rl1[0]) == cls(rl2[0]):
        rk, rl = cls(rl1[0]), rl1[1:]
    else:
        return None
    lit = lcs(l1, l2)
    a, b = l1[: len(l1) - len(lit)], l2[: len(l2) - len(lit)]
    k = cls(a[-1]) if a and b and cls(a[-1]) == cls(b[-1]) else None
    cond = tuple(u if u == v else "*" for u, v in zip(c1, c2))
    return (I, A, B, lit, k, False, cond, rk, rl)


def apply(r, x: str, cond: tuple):
    I, A, B, lit, k, anch, rc, rk, rl = r
    for u, v in zip(rc, cond):
        if u != "*" and u != v:
            return None
    head = ""
    if I:
        if not x or x[0] != I[0]:
            return None
        head, x = I[1], x[1:]
    if rl and not x.endswith(rl):
        return None
    e = len(x) - len(rl)
    mid = ""
    if rk:
        if e < 1 or cls(x[e - 1]) != rk:
            return None
        mid = x[e - 1]
        e -= 1
    s = e - len(A)
    if s < 0 or x[s:e] != A:
        return None
    stem = x[:s]
    if anch:
        if stem != lit:
            return None
    else:
        if not stem.endswith(lit):
            return None
        if k:
            j = len(stem) - len(lit) - 1
            if j < 0 or cls(stem[j]) != k:
                return None
    return head + stem + B + mid + rl


def confidence(h: float, n: float, z: float = 0.674) -> float:
    if n <= 0:
        return 0.0
    p = (h + 0.5) / (n + 1)
    return max(0.0, p - z * math.sqrt(p * (1 - p) / n))


class Grammar:
    def __init__(self, pairs, max_group: int = 600, right: bool = False, min_weight: float = 0.0):
        """pairs: (input, output, cond) or (input, output, cond, weight). Groups
        larger than max_group are generalised over their heaviest members only.
        right=True adds right contexts (see word_rule)."""
        self.right = right
        pairs = [p if len(p) == 4 else (*p, 1.0) for p in pairs]
        wt = defaultdict(float)
        for x, y, c, w in pairs:
            if w > min_weight:
                wt[word_rule(x, y, c, right)] += w
        groups = defaultdict(list)
        for r in wt:
            groups[r[:3]].append(r)
        rules = set(wt)
        for g in groups.values():
            g = sorted(g, key=lambda r: (-wt[r], r[3], r[6], r[8]))[:max_group]
            for r1, r2 in combinations(g, 2):
                gr = generalise(r1, r2)
                if gr is not None:
                    rules.add(gr)
        self.rules = list(rules)
        self.index = defaultdict(list)
        for i, r in enumerate(self.rules):
            I, A, B, lit = r[:4]
            self.index[(I[0] if I else "", A, r[7] or "", r[8], lit[-1:] if lit else "")].append(i)
        self.hits = [0.0] * len(self.rules)
        self.scope = [0.0] * len(self.rules)
        agg = defaultdict(float)
        for x, y, c, w in pairs:
            agg[(x, y, c)] += w
        cand = {}
        for (x, y, c), w in agg.items():
            if x not in cand:
                cand[x] = self.candidates(x)
            for i in cand[x]:
                out = apply(self.rules[i], x, c)
                if out is not None:
                    self.scope[i] += w
                    if out == y:
                        self.hits[i] += w
        self.conf = [confidence(h, n) for h, n in zip(self.hits, self.scope)]

    def candidates(self, x):
        seen = []
        for first, body in (("", x), (x[:1], x[1:])):
            if not (first == "" or first in LENGTHEN[0]):
                continue
            n = len(body)
            for e in (range(n + 1) if self.right else (n,)):
                tail = body[e:]
                opts = [("", tail)]
                if self.right and tail:
                    opts.append((cls(tail[0]), tail[1:]))
                for rk, rl in opts:
                    for s in range(e + 1):
                        A, stem = body[s:e], body[:s]
                        for last in ({stem[-1:], ""} if stem else {""}):
                            seen.extend(self.index.get((first, A, rk, rl, last), ()))
        return seen

    def generate(self, x: str, cond: tuple, k: int = 5):
        """Ranked [(output, confidence, rule index)]."""
        best = {}
        for i in self.candidates(x):
            out = apply(self.rules[i], x, cond)
            if out is not None and (out not in best or self.conf[i] > best[out][0]):
                best[out] = (self.conf[i], i)
        ranked = sorted(((o, c, i) for o, (c, i) in best.items()), key=lambda t: -t[1])
        return ranked[:k] or [(x, 0.0, -1)]

    def describe(self, i: int) -> str:
        I, A, B, lit, k, anch, cond, rk, rl = self.rules[i]
        ctx = ("#" if anch else (k or "X")) + lit
        head = f"#{I[0]}→{I[1]}…  " if I else ""
        return f"{head}{A or '∅'} → {B or '∅'} / {ctx}_{rk or ''}{rl}#"
