"""Shared pieces for the compound analyzer experiments.

Data loading, Greek normalisation, the seam (boundary) definition, the
cross-validation folds, the text serialisation used by the seq2seq models,
the lexicon used for reranking, and the evaluation metric.

Every system writes predictions as JSONL, one line per test lemma:
    {"fold": 0, "lemma": "...", "nbest": [analysis, ...]}
where an analysis is a dict with the keys in FIELDS plus "seg" and "score".
"""
from __future__ import annotations

import csv
import json
import random
import re
import unicodedata as ud
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATA = REPO / "assets" / "data"
OUT = HERE / "output"
PRED = OUT / "predictions"
for p in (OUT, PRED):
    p.mkdir(parents=True, exist_ok=True)

N_FOLDS = 5
SEED = 13
FIELDS = ["boundary", "m1", "c1", "s1", "m2", "c2", "s2"]
EMPTY = "∅"  # written for an empty subcategory in serialised targets

# ---------------------------------------------------------------- strings
_COMB = re.compile(r"[̀-ͯ]")


def nfc(s: str) -> str:
    return ud.normalize("NFC", s or "")


def strip(s: str) -> str:
    """Same key as compound-engine.js: no marks, lower case, final sigma -> sigma, letters only."""
    s = _COMB.sub("", ud.normalize("NFD", s or "")).lower().replace("ς", "σ")
    return re.sub(r"[^α-ω]", "", s)


def boundary_of(lemma: str, seg: str) -> tuple[int | None, str]:
    """Seam position in strip(lemma) letters, and how it was found.

    The catalogue writes plain seams as A+B, letters missing from the surface
    as [x], and contraction across the seam as X(o+o)Y. The engine puts a
    contracted seam before the contracted vowel, and so do we.
    """
    k = strip(lemma)
    if "+" not in seg or not k:
        return None, "none"
    left, right = seg.split("+", 1)
    if "(" in left:
        base = strip(re.sub(r"\[[^\]]*\]", "", left.split("(")[0]))
        return (len(base), "contraction") if k.startswith(base) and 0 < len(base) < len(k) else (None, "bad")
    L = strip(re.sub(r"\[[^\]]*\]", "", left))
    R = strip(re.sub(r"\[[^\]]*\]", "", right))
    if L and k.startswith(L) and len(L) < len(k):
        return len(L), "prefix"
    if R and k.endswith(R) and len(R) < len(k):
        return len(k) - len(R), "suffix"
    if 0 < len(L) < len(k):
        return len(L), "approx"
    return None, "bad"


def cut_at(word: str, n: int) -> tuple[str, str]:
    """Cut an accented word after its n-th Greek letter, keeping the marks (engine's cutAt)."""
    d = ud.normalize("NFD", word)
    seen = 0
    j = 0
    while j < len(d):
        if re.match(r"[α-ωςΑ-Ω]", d[j]):
            if seen == n:
                break
            seen += 1
        j += 1
    return nfc(d[:j]), nfc(d[j:])


# ---------------------------------------------------------------- data
def load_rows() -> list[dict]:
    with open(DATA / "ncompounds" / "ncompounds_analysis.csv", encoding="utf8") as f:
        return [{k: nfc(v) for k, v in r.items()} for r in csv.DictReader(f)]


def analysis_from_row(r: dict) -> dict:
    b, how = boundary_of(r["lemma"], r["segmentation"])
    return {
        "seg": r["segmentation"], "boundary": b, "b_how": how,
        "m1": r["member1"], "c1": r["member1_category"], "s1": r["member1_subcategory"],
        "m2": r["member2"], "c2": r["member2_category"], "s2": r["member2_subcategory"],
    }


def load_items() -> list[dict]:
    """One item per headword, with every gold analysis it has."""
    by = {}
    for r in load_rows():
        it = by.setdefault(r["lemma"], {"lemma": r["lemma"], "key": strip(r["lemma"]), "gold": [],
                                        "inferred": r["inferred"] == "1", "uncertain": r["uncertain"] == "1"})
        a = analysis_from_row(r)
        if a not in it["gold"]:
            it["gold"].append(a)
    return list(by.values())


def folds(items: list[dict]) -> list[int]:
    """Fold id per item. Grouped by stripped key so accent or case variants share a fold."""
    keys = sorted({it["key"] for it in items})
    rnd = random.Random(SEED)
    rnd.shuffle(keys)
    fold_of = {k: i % N_FOLDS for i, k in enumerate(keys)}
    return [fold_of[it["key"]] for it in items]


def split(items, fold_ids, fold, val_frac=0.0):
    """train, val, test for one fold. val is carved out of train (by key) for early stopping/tuning."""
    train = [it for it, f in zip(items, fold_ids) if f != fold]
    test = [it for it, f in zip(items, fold_ids) if f == fold]
    if not val_frac:
        return train, [], test
    keys = sorted({it["key"] for it in train})
    rnd = random.Random(SEED + 100 + fold)
    rnd.shuffle(keys)
    vk = set(keys[: int(len(keys) * val_frac)])
    return [it for it in train if it["key"] not in vk], [it for it in train if it["key"] in vk], test


# ---------------------------------------------------------------- lexicon
def corpus_lemmas() -> list[list]:
    """[lemma, pos, gender, conj, homer, n, forms] rows from the encoder lexicon (treebank lemmas)."""
    with open(DATA / "encoder" / "lexicon.json", encoding="utf8") as f:
        return json.load(f)["lemmas"]


def lexicon_keys(train_items) -> tuple[set, set, set]:
    """Stripped keys of first members, second members (training fold) and all corpus lemmas."""
    m1 = {strip(a["m1"]) for it in train_items for a in it["gold"] if a["m1"]}
    m2 = {strip(a["m2"]) for it in train_items for a in it["gold"] if a["m2"]}
    corp = {strip(r[0]) for r in corpus_lemmas()}
    return m1, m2, corp


# ---------------------------------------------------------------- seq2seq text
SEP = " | "


def serialise(a: dict) -> str:
    return SEP.join([a["seg"], a["m1"] or EMPTY, a["c1"] or EMPTY, a["s1"] or EMPTY,
                     a["m2"] or EMPTY, a["c2"] or EMPTY, a["s2"] or EMPTY])


def parse(lemma: str, text: str) -> dict | None:
    parts = [p.strip() for p in nfc(text).split("|")]
    if len(parts) != 7:
        return None
    un = lambda x: "" if x == EMPTY else x
    seg = parts[0]
    b, _ = boundary_of(lemma, seg)
    return {"seg": seg, "boundary": b, "m1": un(parts[1]), "c1": un(parts[2]), "s1": un(parts[3]),
            "m2": un(parts[4]), "c2": un(parts[5]), "s2": un(parts[6])}


def rerank(nbest: list[dict], m1keys: set, m2keys: set, corp: set, w_train: float, w_corp: float) -> list[dict]:
    """Add a bonus for members the lexicon knows; nbest scores are log-probabilities."""
    def bonus(m, train_keys):
        k = strip(m)
        return w_train if k in train_keys else (w_corp if k in corp else 0.0)
    out = []
    for a in nbest:
        b = dict(a)
        b["score"] = a["score"] + bonus(a["m1"], m1keys) + bonus(a["m2"], m2keys)
        out.append(b)
    return sorted(out, key=lambda x: -x["score"])


# ---------------------------------------------------------------- evaluation
def field_ok(pred: dict, gold: dict, f: str, loose=False) -> bool:
    if f == "boundary":
        return gold["boundary"] is not None and pred.get("boundary") == gold["boundary"]
    if loose and f in ("m1", "m2"):
        return strip(pred.get(f, "")) == strip(gold[f])
    return (pred.get(f) or "") == (gold[f] or "")


def score_one(pred: dict | None, golds: list[dict]) -> dict:
    """Score one prediction against the gold analysis it agrees with most."""
    if pred is None:
        pred = {}
    best = max(golds, key=lambda g: sum(field_ok(pred, g, f) for f in FIELDS))
    res = {f: field_ok(pred, best, f) for f in FIELDS}
    res["m1_loose"] = field_ok(pred, best, "m1", True)
    res["m2_loose"] = field_ok(pred, best, "m2", True)
    res["full"] = all(res[f] for f in FIELDS)
    res["members"] = res["m1"] and res["m2"]
    return res


METRICS = ["boundary", "m1", "m1_loose", "c1", "s1", "m2", "m2_loose", "c2", "s2", "members", "full"]


def write_predictions(name: str, rows: list[dict]):
    with open(PRED / f"{name}.jsonl", "w", encoding="utf8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def counts(xs):
    return Counter(xs)
