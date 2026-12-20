"""B0: majority baseline. Every field gets its commonest training value; the seam
goes at the commonest position measured from the start of the word."""
from collections import Counter

from common import cut_at, folds, load_items, split, write_predictions

items = load_items()
fold_ids = folds(items)
out = []
for fold in range(5):
    train, _, test = split(items, fold_ids, fold)
    golds = [a for it in train for a in it["gold"]]
    maj = {f: Counter(a[f] for a in golds).most_common(1)[0][0] for f in ["m1", "c1", "s1", "m2", "c2", "s2"]}
    b = Counter(a["boundary"] for a in golds if a["boundary"]).most_common(1)[0][0]
    for it in test:
        bb = min(b, len(it["key"]) - 1)
        l, r = cut_at(it["lemma"], bb)
        out.append({"fold": fold, "lemma": it["lemma"],
                    "nbest": [dict(maj, boundary=bb, seg=f"{l}+{r}", score=0.0)]})
write_predictions("B0_majority", out)
print("wrote", len(out))
