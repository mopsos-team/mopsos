"""N2: fine-tuned ByT5-small (Xue et al. 2022), a pretrained byte-level T5.

Text-to-text: the headword goes in, the serialised analysis comes out
("seg | m1 | c1 | s1 | m2 | c2 | s2"). Operating on UTF-8 bytes, ByT5 needs no
Greek tokenizer and sees every accent and breathing. As in N1, a share of
treebank lemmatisation pairs is mixed into fine-tuning as an auxiliary task
(prefix "lemma: "), training uses Adafactor in bf16, the test fold is decoded
whenever validation exact match improves (no weights are copied or saved),
decoding is beam search (k=8), and the n-best list is reranked with lexicon
weights tuned on the validation slice.

Usage: python neural_byt5.py [--epochs 30] [--folds 0 1 2 3 4] [--aux 0.5]
"""
import argparse
import shutil
import random
import time

import torch
from transformers import AutoTokenizer, T5ForConditionalGeneration
from transformers.optimization import Adafactor

from common import folds, lexicon_keys, load_items, parse, rerank, score_one, serialise, split, write_predictions, PRED, OUT
from neural_chartf import treebank_pairs, tune_rerank

DEV = "cuda"
NAME = "google/byt5-small"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--folds", type=int, nargs="+", default=[0, 1, 2, 3, 4])
    ap.add_argument("--aux", type=float, default=0.5, help="lemmatisation pairs per compound pair")
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--patience", type=int, default=4)
    ap.add_argument("--min-free-gb", type=float, default=1.0)
    args = ap.parse_args()

    def disk_guard():
        free = shutil.disk_usage(OUT).free / 2**30
        if free < args.min_free_gb:
            raise SystemExit(f"stopping: only {free:.2f} GB free on the output disk")

    tok = AutoTokenizer.from_pretrained(NAME)
    items = load_items()
    fold_ids = folds(items)
    tb = treebank_pairs()
    tag = f"_s{args.seed}"

    def enc(src, tgt=None):
        x = tok(src, padding=True, return_tensors="pt").to(DEV)
        if tgt is None:
            return x
        y = tok(tgt, padding=True, return_tensors="pt").input_ids.to(DEV)
        y[y == tok.pad_token_id] = -100
        return x, y

    @torch.no_grad()
    def generate(model, lemmas, k=1, bs=64):
        model.eval()
        out = []
        for i in range(0, len(lemmas), bs):
            x = enc(["compound: " + l for l in lemmas[i:i + bs]])
            with torch.autocast("cuda", dtype=torch.bfloat16):
                g = model.generate(**x, max_new_tokens=160, num_beams=k, num_return_sequences=k,
                                   output_scores=True, return_dict_in_generate=True, )
            texts = tok.batch_decode(g.sequences, skip_special_tokens=True)
            scores = g.sequences_scores.tolist() if k > 1 else [0.0] * len(texts)
            for j in range(0, len(texts), k):
                out.append(list(zip(texts[j:j + k], scores[j:j + k])))
        return out

    def to_nbest(lemma, cands):
        nb = []
        for t, s in cands:
            a = parse(lemma, t)
            if a:
                a["score"] = s
                nb.append(a)
        return nb

    raw, rr = [], []
    for fold in args.folds:
        random.seed(args.seed + fold)
        torch.manual_seed(args.seed + fold)
        train, val, test = split(items, fold_ids, fold, val_frac=0.1)
        keys = lexicon_keys(train + val)
        model = T5ForConditionalGeneration.from_pretrained(NAME).to(DEV)
        model.gradient_checkpointing_enable()
        opt = Adafactor(model.parameters(), lr=1e-3, relative_step=False, scale_parameter=False, warmup_init=False)
        tr = [("compound: " + it["lemma"], serialise(a)) for it in train for a in it["gold"]]
        best, bad = -1.0, 0
        test_nb = val_nb = None
        for ep in range(args.epochs):
            t0 = time.time()
            mix = random.sample(tb, int(len(tr) * args.aux))
            data = tr + [("lemma: " + f, f"{l} | {p}") for f, l, p in mix]
            random.shuffle(data)
            model.train()
            tot = 0.0
            for i in range(0, len(data), args.bs):
                if i % (args.bs * 20) == 0:
                    disk_guard()
                b = data[i:i + args.bs]
                x, y = enc([s for s, _ in b], [t for _, t in b])
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    loss = model(**x, labels=y).loss
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                tot += loss.item() * len(b)
            g = generate(model, [it["lemma"] for it in val])
            acc = sum(score_one(parse(it["lemma"], c[0][0]), it["gold"])["full"] for c, it in zip(g, val)) / len(val)
            print(f"fold {fold} ep {ep} loss {tot/len(data):.4f} val full {acc:.3f} {time.time()-t0:.0f}s", flush=True)
            if acc > best:
                # No copy of the weights is kept (RAM and disk are short): decode
                # validation and test now, with the weights that just improved.
                best, bad = acc, 0
                val_nb = [to_nbest(it["lemma"], c) for c, it in zip(generate(model, [it["lemma"] for it in val], k=8, bs=16), val)]
                test_nb = [to_nbest(it["lemma"], c) for c, it in zip(generate(model, [it["lemma"] for it in test], k=8, bs=16), test)]
            else:
                bad += 1
                if bad >= args.patience:
                    break
        acc, wt, wc = tune_rerank(val_nb, val, keys)
        print(f"fold {fold}: best val {best:.3f}; rerank w_train={wt} w_corp={wc} -> val {acc/len(val):.3f}", flush=True)
        for nb, it in zip(test_nb, test):
            raw.append({"fold": fold, "lemma": it["lemma"], "nbest": nb})
            rr.append({"fold": fold, "lemma": it["lemma"], "nbest": rerank(nb, *keys, wt, wc), "w": [wt, wc]})
        # write after every fold so a crash keeps what is done
        write_predictions(f"N2_byt5{tag}_partial", raw)
        write_predictions(f"N2_byt5_rerank{tag}_partial", rr)
        del model, opt
        torch.cuda.empty_cache()
    if sorted(args.folds) == [0, 1, 2, 3, 4]:
        write_predictions(f"N2_byt5{tag}", raw)
        write_predictions(f"N2_byt5_rerank{tag}", rr)
        for p in PRED.glob(f"*{tag}_partial.jsonl"):
            p.unlink()


if __name__ == "__main__":
    main()
