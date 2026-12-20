"""N1: character-level Transformer encoder-decoder, trained from scratch.

Characters are taken in NFD, so base letters, breathings and accents are
separate symbols and the model can learn accent shifts (ἀκριτό- -> ἄκριτος)
as their own operation.

Stage 1 (shared by all folds): pretrain on lemmatisation of the Ancient
Greek Dependency Treebank forms in assets/data/morphology (form -> "lemma | pos",
~34.6k distinct pairs). The model learns how inflected and stem forms map
to citation forms, which is most of what naming a compound member needs.
No compound analysis is seen in this stage.

Stage 2 (per fold): fine-tune on the training compounds (lemma ->
serialised analysis), early-stopping on a validation slice of the training
fold. Decoding is beam search (k=8); the n-best list is then reranked with a
lexicon bonus whose weights are tuned on the validation slice (rerank output
written as N1_chartf_rerank). Several seeds can be run; their n-best lists
are merged by summing probabilities (N3 uses these too).

Usage: python neural_chartf.py [--seeds 0 1 2] [--no-pretrain]
"""
import argparse
import csv
import json
import math
import random
import time
import unicodedata as ud

import torch
import torch.nn as nn
import torch.nn.functional as F

from common import (DATA, OUT, corpus_lemmas, folds, lexicon_keys, load_items, nfc, parse, rerank,
                    score_one, serialise, split, write_predictions)

DEV = "cuda" if torch.cuda.is_available() else "cpu"
PAD, BOS, EOS, UNK = 0, 1, 2, 3
TASK_LEM, TASK_CMP = "①", "②"  # task tags put in front of the input


# ------------------------------------------------------------------ vocab
class Vocab:
    def __init__(self, texts):
        chars = sorted({c for t in texts for c in ud.normalize("NFD", t)})
        self.itos = ["<pad>", "<s>", "</s>", "<unk>"] + chars
        self.stoi = {c: i for i, c in enumerate(self.itos)}

    def enc(self, s, eos=True):
        ids = [self.stoi.get(c, UNK) for c in ud.normalize("NFD", s)]
        return ids + [EOS] if eos else ids

    def dec(self, ids):
        out = []
        for i in ids:
            if i == EOS:
                break
            if i > UNK:
                out.append(self.itos[i])
        return nfc("".join(out))


# ------------------------------------------------------------------ model
class Seq2Seq(nn.Module):
    def __init__(self, V, d=256, heads=4, layers=3, ff=1024, drop=0.2, maxlen=192):
        super().__init__()
        self.emb = nn.Embedding(V, d, padding_idx=PAD)
        self.pos = nn.Embedding(maxlen, d)
        self.tf = nn.Transformer(d, heads, layers, layers, ff, drop, batch_first=True, norm_first=True)
        self.out = nn.Linear(d, V)
        self.d = d

    def embed(self, x):
        p = torch.arange(x.size(1), device=x.device)
        return self.emb(x) * math.sqrt(self.d) + self.pos(p)[None]

    def encode(self, src):
        return self.tf.encoder(self.embed(src), src_key_padding_mask=src == PAD)

    def decode(self, mem, src, tgt_in):
        T = tgt_in.size(1)
        causal = torch.triu(torch.full((T, T), float("-inf"), device=src.device), 1)
        h = self.tf.decoder(self.embed(tgt_in), mem, tgt_mask=causal, tgt_key_padding_mask=tgt_in == PAD,
                            memory_key_padding_mask=src == PAD)
        return self.out(h)

    def forward(self, src, tgt_in):
        return self.decode(self.encode(src), src, tgt_in)


def pad(seqs, val=PAD):
    L = max(len(s) for s in seqs)
    return torch.tensor([s + [val] * (L - len(s)) for s in seqs], device=DEV)


def batches(pairs, bs, shuffle=True):
    idx = list(range(len(pairs)))
    if shuffle:
        random.shuffle(idx)
    for i in range(0, len(idx), bs):
        yield [pairs[j] for j in idx[i:i + bs]]


def train_epoch(model, opt, sched, pairs, bs, smoothing=0.1):
    model.train()
    tot = 0.0
    for b in batches(pairs, bs):
        src = pad([s for s, _ in b])
        tgt = pad([[BOS] + t for _, t in b])
        logits = model(src, tgt[:, :-1])
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), tgt[:, 1:].reshape(-1),
                               ignore_index=PAD, label_smoothing=smoothing)
        opt.zero_grad()
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        if sched:
            sched.step()
        tot += loss.item() * len(b)
    return tot / len(pairs)


@torch.no_grad()
def greedy(model, srcs, maxlen=120, bs=256):
    model.eval()
    outs = []
    for i in range(0, len(srcs), bs):
        src = pad(srcs[i:i + bs])
        mem = model.encode(src)
        ys = torch.full((src.size(0), 1), BOS, device=DEV)
        done = torch.zeros(src.size(0), dtype=torch.bool, device=DEV)
        for _ in range(maxlen):
            nxt = model.decode(mem, src, ys)[:, -1].argmax(-1)
            ys = torch.cat([ys, nxt[:, None]], 1)
            done |= nxt == EOS
            if done.all():
                break
        outs += ys[:, 1:].tolist()
    return outs


@torch.no_grad()
def beam(model, src_ids, k=8, maxlen=120, alpha=0.6):
    """Beam search for one source; returns [(token ids, length-normalised logprob)]."""
    model.eval()
    src = pad([src_ids])
    mem = model.encode(src)
    beams = [([BOS], 0.0)]
    final = []
    for _ in range(maxlen):
        ys = pad([b[0] for b in beams])
        logp = F.log_softmax(model.decode(mem.expand(len(beams), -1, -1), src.expand(len(beams), -1), ys)[:, -1], -1)
        cand = []
        top = logp.topk(k, -1)
        for bi, (seq, sc) in enumerate(beams):
            for lp, tok in zip(top.values[bi].tolist(), top.indices[bi].tolist()):
                cand.append((seq + [tok], sc + lp))
        cand.sort(key=lambda x: -x[1])
        beams = []
        for seq, sc in cand:
            if seq[-1] == EOS:
                final.append((seq[1:], sc / (((5 + len(seq) - 1) / 6) ** alpha)))
            else:
                beams.append((seq, sc))
            if len(beams) == k:
                break
        if len(final) >= k or not beams:
            break
    final.sort(key=lambda x: -x[1])
    return final[:k]


# ------------------------------------------------------------------ data
def treebank_pairs():
    pairs = set()
    with open(DATA / "morphology" / "morphology.csv", encoding="utf8") as f:
        for r in csv.DictReader(f):
            if r["form"] and r["lemma"]:
                pairs.add((nfc(r["form"]), nfc(r["lemma"]), r["pos"] or "-"))
    return sorted(pairs)


def cmp_pairs(V, items):
    return [(V.enc(TASK_CMP + it["lemma"]), V.enc(serialise(a))) for it in items for a in it["gold"]]


def nbest_for(model, V, it, k=8):
    out = []
    for ids, sc in beam(model, V.enc(TASK_CMP + it["lemma"]), k=k):
        a = parse(it["lemma"], V.dec(ids))
        if a:
            a["score"] = sc
            out.append(a)
    return out


def tune_rerank(val_nbest, val_items, keys):
    best = (-1, 0.0, 0.0)
    for wt in (0.0, 0.25, 0.5, 1.0, 2.0):
        for wc in (0.0, 0.25, 0.5, 1.0):
            acc = sum(score_one((rerank(nb, *keys, wt, wc) or [None])[0], it["gold"])["full"]
                      for nb, it in zip(val_nbest, val_items))
            if acc > best[0]:
                best = (acc, wt, wc)
    return best


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[0])
    ap.add_argument("--no-pretrain", action="store_true")
    ap.add_argument("--pre-epochs", type=int, default=25)
    ap.add_argument("--max-epochs", type=int, default=150)
    args = ap.parse_args()

    items = load_items()
    fold_ids = folds(items)
    tb = treebank_pairs()
    V = Vocab([TASK_LEM, TASK_CMP] + [x for p in tb for x in p[:2]] + [serialise(a) for it in items for a in it["gold"]]
              + [p[2] for p in tb])
    print("vocab", len(V.itos), "treebank pairs", len(tb), flush=True)
    tag = "" if not args.no_pretrain else "_nopre"

    for seed in args.seeds:
        torch.manual_seed(seed)
        random.seed(seed)
        ck = OUT / f"chartf_pretrained_s{seed}.pt"
        if not args.no_pretrain and not ck.exists():
            model = Seq2Seq(len(V.itos)).to(DEV)
            pre = [(V.enc(TASK_LEM + f), V.enc(f"{l} | {p}")) for f, l, p in tb]
            opt = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=0.01)
            steps = args.pre_epochs * math.ceil(len(pre) / 64)
            sched = torch.optim.lr_scheduler.OneCycleLR(opt, 5e-4, total_steps=steps, pct_start=0.05)
            dev = random.Random(1).sample(pre, 1000)
            for ep in range(args.pre_epochs):
                t = time.time()
                loss = train_epoch(model, opt, sched, pre, 64)
                if ep % 5 == 4 or ep == args.pre_epochs - 1:
                    g = greedy(model, [s for s, _ in dev])
                    acc = sum(V.dec(o) == V.dec(t_) for o, (_, t_) in zip(g, dev)) / len(dev)
                    print(f"pretrain s{seed} ep{ep} loss {loss:.3f} seen-pair acc {acc:.3f} {time.time()-t:.0f}s", flush=True)
            torch.save(model.state_dict(), ck)

        raw, rr = [], []
        for fold in range(5):
            train, val, test = split(items, fold_ids, fold, val_frac=0.1)
            keys = lexicon_keys(train + val)
            model = Seq2Seq(len(V.itos)).to(DEV)
            if not args.no_pretrain:
                model.load_state_dict(torch.load(ck, map_location=DEV))
            tr = cmp_pairs(V, train)
            # keep a little lemmatisation in the mix so the pretrained skill is not forgotten
            mix = random.Random(seed + fold).sample(
                [(V.enc(TASK_LEM + f), V.enc(f"{l} | {p}")) for f, l, p in tb], len(tr) // 2) if not args.no_pretrain else []
            opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=0.01)
            best, best_state, bad = -1, None, 0
            for ep in range(args.max_epochs):
                train_epoch(model, opt, None, tr + mix, 32)
                if ep % 3 == 2:
                    g = greedy(model, [V.enc(TASK_CMP + it["lemma"]) for it in val])
                    acc = sum(score_one(parse(it["lemma"], V.dec(o)), it["gold"])["full"] for o, it in zip(g, val)) / len(val)
                    if acc > best:
                        best, bad = acc, 0
                        best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                    else:
                        bad += 1
                    if bad >= 8:
                        break
            model.load_state_dict(best_state)
            val_nb = [nbest_for(model, V, it) for it in val]
            acc, wt, wc = tune_rerank(val_nb, val, keys)
            print(f"seed {seed} fold {fold}: stopped ep {ep}, val full {best:.3f}; rerank w_train={wt} w_corp={wc} "
                  f"-> val {acc/len(val):.3f}", flush=True)
            for it in test:
                nb = nbest_for(model, V, it)
                raw.append({"fold": fold, "lemma": it["lemma"], "nbest": nb})
                rr.append({"fold": fold, "lemma": it["lemma"], "nbest": rerank(nb, *keys, wt, wc),
                           "w": [wt, wc]})
        write_predictions(f"N1_chartf{tag}_s{seed}", raw)
        write_predictions(f"N1_chartf{tag}_rerank_s{seed}", rr)


if __name__ == "__main__":
    main()
