# Compound analyzer experiments

Learned analyzers for the Homeric nominal compounds in
`assets/data/ncompounds/ncompounds_analysis.csv`, compared with the rule-based
engine in `assets/js/compound-engine.js`, plus an induced grammar of compound
formation. The folder starts with `_`, so Jekyll leaves it out of the site.

## Task

Each analyzer reads a compound headword and returns its analysis in the seven
fields the catalogue uses.

| field | example (ἀασίφρων) |
|---|---|
| seam (position of `+` in the headword) | ἀασί+φρων |
| member 1 lemma, category, subcategory | ἀάω, v, thematic |
| member 2 lemma, category, subcategory | φρήν, n, n-stem |

The catalogue has 1,641 headwords and 1,802 analysis rows. 141 headwords have
more than one analysis. A prediction counts as right if it matches any of them,
and each field is scored against the gold analysis it agrees with most.

The seam is counted in letters of the headword with marks removed (as the
engine counts it). Letters written in brackets in the catalogue (`δύ[σ]+στηνος`)
are dropped, and a contracted seam (`κυαν(ό+ο)πις`) falls before the contracted
vowel. Four rows have no usable seam and are left out of the seam score only.

## Protocol

- 5-fold cross-validation over headwords, fixed seed. Headwords that differ only
  in accent or case share a fold.
- Anything tuned (early stopping, reranking weights, lexicon weights) is tuned on
  10% of the training part of a fold, never on the test fold.
- All systems may use the corpus lemma list in `assets/data/encoder/lexicon.json`
  and the treebank in `assets/data/morphology/morphology.csv`. Neither contains
  compound analyses.
- Scores are means ± standard deviation over the five folds. The loose lemma
  scores ignore accents and breathings. "Both lemmas" needs both members right,
  "full" needs all seven fields right, and "full@5" counts a headword as solved
  when a fully correct analysis is among the top five.

## Systems

| id | what it is | file |
|---|---|---|
| B0 | majority value for every field | `baseline_majority.py` |
| B1 | the MoPSoS engine, its catalogue index rebuilt from the training fold only | `baseline_engine.py` |
| B2 | feature-based pipeline. A logistic-regression ranker picks the seam, members are looked up, unseen surfaces get an edit script from a classifier (Chrupała et al. 2008), and a classifier assigns categories | `baseline_classical.py` |
| B3 | induced rules. The Minimal Generalization Learner (Albright 2002, Albright & Hayes 2003) runs in the surface → member direction at every seam, rule confidence and lexicon membership rank the candidates, and an induced suffix decision list assigns categories | `mgl.py`, `rules.py` |
| N1 | character Transformer encoder-decoder (Vaswani et al. 2017, Wu et al. 2021) trained from scratch. It is pretrained on treebank lemmatisation (34.6k form → lemma pairs), fine-tuned to emit the whole analysis as one string, and decoded with beam search plus lexicon reranking | `neural_chartf.py` |
| N2 | ByT5-small (Xue et al. 2022), a pretrained byte-level T5, fine-tuned the same way with lemmatisation as an auxiliary task | `neural_byt5.py` |
| E | reciprocal rank fusion of n-best lists (Cormack et al. 2009) | `ensemble.py` |

`evaluate.py` scores every file in `output/predictions/` and writes
`output/results.md`.

## Results: analysis

| system | seam | m1 | m1 loose | c1 | s1 | m2 | m2 loose | c2 | s2 | both lemmas | full | full@5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 majority | 31.5 ± 3.2 | 11.3 ± 1.9 | 11.3 ± 1.9 | 21.9 ± 3.4 | 51.2 ± 4.6 | 1.0 ± 0.5 | 1.0 ± 0.5 | 52.3 ± 3.1 | 58.3 ± 1.4 | 0.1 ± 0.1 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| B1 engine | 87.3 ± 2.3 | 78.4 ± 3.3 | 79.9 ± 3.0 | 82.2 ± 2.0 | 86.8 ± 2.2 | 62.0 ± 4.4 | 64.5 ± 4.3 | 73.5 ± 3.7 | 73.1 ± 3.6 | 52.1 ± 4.1 | **49.8 ± 3.6** | 55.0 ± 3.5 |
| B2 classical | 87.8 ± 1.7 | 78.7 ± 4.3 | 80.6 ± 4.4 | 85.1 ± 3.0 | 86.3 ± 3.0 | 58.9 ± 4.9 | 61.9 ± 4.4 | 79.0 ± 2.3 | 76.7 ± 3.0 | 48.9 ± 4.7 | 46.3 ± 4.7 | 48.6 ± 4.5 |
| B3 induced rules | 79.1 ± 1.7 | 72.3 ± 3.3 | 74.3 ± 2.7 | 78.3 ± 2.2 | 82.1 ± 3.6 | 55.0 ± 2.9 | 57.6 ± 2.2 | 70.6 ± 1.4 | 74.0 ± 3.3 | 46.1 ± 2.9 | 43.3 ± 3.1 | 47.3 ± 3.7 |
| E: B1+B2 | 87.9 ± 1.9 | 78.2 ± 2.9 | 79.6 ± 2.6 | 82.7 ± 1.6 | 86.5 ± 2.0 | 61.5 ± 3.9 | 64.3 ± 3.8 | 74.0 ± 3.3 | 73.7 ± 3.2 | 51.2 ± 3.7 | 48.8 ± 3.3 | 59.8 ± 4.2 |
| E: B1+B2+B3 | 81.0 ± 0.8 | 74.9 ± 1.4 | 76.2 ± 1.2 | 81.4 ± 1.0 | 84.2 ± 0.9 | 58.7 ± 4.2 | 61.7 ± 3.7 | 75.6 ± 3.7 | 76.3 ± 3.0 | 50.5 ± 4.3 | 48.3 ± 4.2 | 60.4 ± 4.3 |

Member lemma accuracy by whether the member occurs in the training fold
(30% of second members do not):

| system | m1 seen | m1 unseen | m2 seen | m2 unseen |
|---|---|---|---|---|
| B1 engine | 85.9 | 32.3 | 75.1 | 31.4 |
| B2 classical | 86.1 | 32.8 | 72.7 | 26.5 |
| B3 induced rules | 79.5 | 27.9 | 66.0 | 29.3 |

N1 and N2 have no full results yet (see "Status").

## Results: formation

`rules.py formation` runs the other way round. It starts from the two member
lemmas and their categories and predicts the compound they make, using two
induced rule sets.

- G1 maps the member 1 lemma to its composition form, conditioned on its
  category and subcategory and on whether member 2 begins with a vowel.
- G2 maps the member 2 lemma to its compound-final form, conditioned on its
  category and subcategory and on the category of member 1.

Accents are ignored here. 1,797 analyses, 5-fold CV:

| system | member 1 form | member 2 form | whole compound | whole, top 3 | m2 seen | m2 unseen |
|---|---|---|---|---|---|---|
| lookup (reuse the form a member took in training, else no change) | 66.1 ± 1.4 | 52.8 ± 4.6 | 34.6 ± 2.5 | n/a | 64.3 ± 4.9 | 26.0 ± 5.4 |
| induced rules alone | 67.7 ± 2.5 | 52.3 ± 5.0 | 35.7 ± 2.7 | 54.4 ± 2.3 | 58.1 ± 5.2 | 38.8 ± 5.6 |
| dual route (known members keep to their attested forms and the rules pick among them, new members go through the rules) | 71.5 ± 2.4 | 55.5 ± 4.8 | **39.7 ± 2.5** | n/a | 62.6 ± 4.9 | 38.8 ± 5.6 |

The rules alone generalise better to new members than lookup does (38.8 vs 26.0)
but are worse on known ones, because a broad rule supported by hundreds of words
outranks a word-specific rule supported by two or three. Combining stored forms
with rules gets the advantage of both.

The rules induced from all the data are in `output/grammar.md` (a summary) and
`output/grammar_G1.tsv`, `output/grammar_G2.tsv` (every generalised rule with at
least three hits, its scope and confidence). Some of them:

| rule | condition | hits/scope |
|---|---|---|
| `σ → ∅ / V_#` (thematic -ος → composition form in -ο-) | before a consonant | 380/556 |
| `οσ → ι / Xκαλλ_#` (κάλλος → καλλι-) | s-stem noun | 14/14 |
| `α → ∅ / X_#` (elision of a preverb) | before a vowel | 19/25 |
| `οσ → ησ / X_#` (s-stem noun → adjective in -ής) | s-stem noun | 99/136 |
| `ν → σ / Xο_#` (neuter in -ον → -ος) | thematic noun | 62/87 |
| `ην → ων / Xφρ_#` (φρήν → -φρων) | n-stem noun | 27/28 |
| `#ο→ω…` (composition lengthening) | noun after a noun | 6/7 |

Some errors come from the catalogue rather than the learner. A few member fields
give alternative lemmas rather than allomorphs (`ἀείρω/ἀραρίσκω`), and a few
headwords are plural forms (Παναχαιοί).

## Discovery: strategies not attested in the seeds

The analyzers above can only reproduce formation patterns that occur in their
training compounds. To find out whether any of them can learn a pattern it was
never shown, `discover.py` combines an adaptor grammar with the formation
rules and runs on the unannotated treebank vocabulary (9,356 lemma types:
Iliad, Odyssey, Theogony, Works and Days).

1. Seams come from an adaptor grammar (Johnson, Griffiths & Goldwater 2007) with
   Word → Stem Suffix | Stem Link Stem Suffix and Pitman-Yor caches on every
   non-terminal (`agc.py`). It includes the improvements reported in the
   literature: catalogue compounds as clamped seeds with extra weight (Sirts &
   Goldwater 2013), sampled Pitman-Yor hyperparameters, several chains,
   maximum-marginal decoding and batch initialization (Johnson & Goldwater
   2009), and, as the variant `ag_casc`, cascaded learning, where a first run
   seeds the link and suffix caches of the second (Eskander, Rambow & Yang
   2016). Chains alternate which half of the seeds they clamp, so that a seed's
   seam posterior comes only from chains that did not see it.
2. At a candidate seam, each side must be produced from an
   attested lemma by an induced formation rule (the MGL of `mgl.py`, now with
   right contexts, so that φρήν → -φρων is η → ω / _ν#). Changes that no rule
   covers get a small prior that halves with every letter changed.
3. Whether a word is a compound is decided by a logistic model of the
   linking score and the grammar's P(compound). It is fitted on cross-fitted seeds against 685 stand-in
   simplex words (lemmas that occur as members but are not catalogue
   headwords). Its intercept is set to an assumed 25% share of compounds.
4. In self-training, accepted analyses are fed back to the rule learner and
   the vocabulary is analysed again (Yarowsky 1995). Every word is scored by a
   grammar trained on the other half of the vocabulary, and the round kept is
   the one whose linking scores best separate seeds from stand-ins (AUC).

The systems compared are `seedonly` (rules from seeds, AG seams, no
self-training), `noag` (self-training, every seam a candidate), `ag` and
`ag_casc`.

### Leave one strategy out

Five strategies, each defined by its formation change, were removed in turn
from the seeds. Their compounds stay in the unannotated vocabulary and are the
test set. "Forced" scores the best analysis whether or not it was accepted, as
B1 and B3 do. "All" means seam and both members right, accents ignored. The
full tables are in `output/discovery/results.md`.

| strategy (n) | B1 forced all | B3 forced all | ag accepted | ag forced seam | ag forced all | noag forced all |
|---|---|---|---|---|---|---|
| οσ → -ησ, s-stems (123) | 52.0 | 8.9 | 83.7 | 92.7 | 34.1 | 33.3 |
| verbal -σι- first members (22) | 0.0 | 0.0 | 81.8 | 81.8 | 4.5 | 4.5 |
| φρήν → -φρων (25) | 48.0 | 0.0 | 20.0 | 44.0 | 24.0 | 60.0 |
| verb → -τος (159) | 25.2 | 1.9 | 83.6 | 66.0 | 1.9 | 1.9 |
| composition lengthening (100) | 7.0 | 0.0 | 73.0 | 59.0 | 8.0 | 8.0 |

What the experiment shows:

- The adaptor grammar is what makes the compound decision work. With it, 88
  to 91% of cross-fitted seeds and 5 to 6% of the stand-ins are accepted.
  Without it, only 16 to 30% of seeds are accepted at the same rate of
  stand-ins, and almost none of the held-out compounds.
- Linking to attested lemmas does better than the seed-only rule analyzer
  (B3) on three strategies: s-stems 34.1 against 8.9, φρήν 24.0 to 60.0
  against 0.0, lengthening 8.0 against 0.0. The engine (B1) does better
  still on s-stems, φρήν and -τος, but its hand-written tables of verb
  classes and stem types were not removed with the strategy.
- No strategy was learned. Self-training never raised the validation
  AUC above round 0, so `ag` and `seedonly` are the same run. The share of
  held-out member forms that the grammar generates as its first choice is
  unchanged by self-training for every strategy (0 to 1.8%). The summary
  table flags two strategies as recovered, but neither is: the rule found for
  verbal -σι- is the noun dative ἔγχεσι type (οσ → εσι, already attested 10
  times in the seeds), and the one found for -τος attaches τος to a lemma
  unchanged.
- Feeding back uncertain analyses as well (soft EM) was tried first and
  failed. The learner picks up truncation rules from wrong splits, these
  explain simplex words as well as compounds, and after one round the linking
  score no longer separated the two (the fitted coefficient turned negative).
  Every score also has to be cross-fitted. Scored by a grammar that had seen
  them, the seeds looked far better separated than they are.

### Discovery with all seeds

With every seed, 3,714 of 7,719 non-catalogue lemmas are accepted (1,180 of
them not attested in the Iliad), and 1,157 of these have P(compound) ≥ 0.7. In a random
sample of 40 of these, about 34 have the right seam. Most are preverb + verb
compounds (ἀπο+θνήσκω, παρα+δείκνυμι, ὑπο+ζεύγνυμι), a type the nominal
catalogue does not annotate, and some are nominal compounds outside the
catalogue (ἰσό+πεδον, ῥοδο+πῆχυς, ἁπαλό+χροος, μηλο+βοσις). Errors include
denominal verbs split at a suffix (γουν+άζομαι, ἐργ+άζομαι) and wrong members
for the right seam (ἐπ- linked to ἔπος, ἐξ- to ἕξ, privative ἀ- to ἀπό).
Between 0.5 and 0.6 most accepted words are not compounds (χο+ῖνιξ, ῥ+αφή).
The list, with the works each lemma occurs in, is
`output/discovery/discovered_by_work.tsv`, for checking by hand. No change in
member form was found in three or more discovered members that the seed
grammar lacks.

So the present system finds compounds and seams in new vocabulary, but it
does not induce new formation changes. The bottleneck is the step from a
recurring surface piece (-φρων, -τος) to the lemma it comes from, when that
step is a change the seeds never show.

## Status

- N1: one fold run. Validation full match was 16.7% (25.8% after reranking),
  well below the baselines, so the run was stopped and needs rework before it
  is worth five folds. The pretrained checkpoint is kept
  (`output/chartf_pretrained_s0.pt`, 22 MB).
- N2: not finished. Fine-tuning ByT5 needs more memory than is free on this
  machine, which had 1.3 to 2.7 GB of RAM free during these runs. The first
  attempt crashed when copying weights to RAM. The second keeps no weight
  copies, and its own guard stopped it when the growing Windows page file left
  less than 1 GB on C:. Nothing in the script is tied to this machine, so it
  can be run as is on one with more memory.

## Running

```bash
python baseline_majority.py
python baseline_engine.py          # needs node
python baseline_classical.py
python rules.py all                # formation grammar + B3
python neural_chartf.py --seeds 0  # GPU
python neural_byt5.py              # GPU, downloads google/byt5-small (1.2 GB)
python ensemble.py E_rrf_B1B2 B1_engine B2_classical
python evaluate.py
python loso_baselines.py           # B1 and B3 with each strategy left out; needs node
bash run_discovery.sh 4 120        # discovery runs, CPU, about 3 hours; then summarise_discovery.py
```

## References

Albright, Adam. 2002. *The identification of bases in morphological paradigms.*
PhD dissertation, University of California, Los Angeles.

Albright, Adam, and Bruce Hayes. 2003. Rules vs. analogy in English past tenses:
A computational/experimental study. *Cognition* 90(2): 119–161.
https://doi.org/10.1016/S0010-0277(03)00146-X

Chrupała, Grzegorz, Georgiana Dinu, and Josef van Genabith. 2008. Learning
morphology with Morfette. In *Proceedings of the Sixth International Conference
on Language Resources and Evaluation (LREC 2008)*. ELRA.

Cormack, Gordon V., Charles L. A. Clarke, and Stefan Buettcher. 2009. Reciprocal
rank fusion outperforms Condorcet and individual rank learning methods. In
*Proceedings of the 32nd International ACM SIGIR Conference on Research and
Development in Information Retrieval*, 758–759.
https://doi.org/10.1145/1571941.1572114

Eskander, Ramy, Owen Rambow, and Tianchun Yang. 2016. Extending the use of
adaptor grammars for unsupervised morphological segmentation of unseen
languages. In *Proceedings of COLING 2016, the 26th International Conference on
Computational Linguistics: Technical Papers*, 900–910.
https://aclanthology.org/C16-1086/

Eskander, Ramy, Francesca Callejas, Elizabeth Nichols, Judith Klavans, and
Smaranda Muresan. 2020. MorphAGram, evaluation and framework for unsupervised
morphological segmentation. In *Proceedings of the Twelfth Language Resources
and Evaluation Conference*, 7112–7122. https://aclanthology.org/2020.lrec-1.879/

Johnson, Mark, Thomas L. Griffiths, and Sharon Goldwater. 2007. Adaptor
grammars: A framework for specifying compositional nonparametric Bayesian
models. In *Advances in Neural Information Processing Systems 19*, 641–648.
MIT Press. https://doi.org/10.7551/mitpress/7503.003.0085

Johnson, Mark, and Sharon Goldwater. 2009. Improving nonparameteric Bayesian
inference: Experiments on unsupervised word segmentation with adaptor grammars.
In *Proceedings of Human Language Technologies: The 2009 Annual Conference of
the North American Chapter of the Association for Computational Linguistics*,
317–325. https://doi.org/10.3115/1620754.1620800

Neal, Radford M. 2003. Slice sampling. *The Annals of Statistics* 31(3):
705–767. https://doi.org/10.1214/aos/1056562461

Pitman, Jim, and Marc Yor. 1997. The two-parameter Poisson-Dirichlet
distribution derived from a stable subordinator. *The Annals of Probability*
25(2): 855–900. https://doi.org/10.1214/aop/1024404422

Sirts, Kairit, and Sharon Goldwater. 2013. Minimally-supervised morphological
segmentation using adaptor grammars. *Transactions of the Association for
Computational Linguistics* 1: 255–266. https://doi.org/10.1162/tacl_a_00225

Vaswani, Ashish, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones,
Aidan N. Gomez, Łukasz Kaiser, and Illia Polosukhin. 2017. Attention is all you
need. arXiv:1706.03762. https://doi.org/10.48550/arXiv.1706.03762

Wu, Shijie, Ryan Cotterell, and Mans Hulden. 2021. Applying the Transformer to
character-level transduction. In *Proceedings of the 16th Conference of the
European Chapter of the Association for Computational Linguistics: Main Volume*,
1901–1907. https://doi.org/10.18653/v1/2021.eacl-main.163

Xue, Linting, Aditya Barua, Noah Constant, Rami Al-Rfou, Sharan Narang, Mihir
Kale, Adam Roberts, and Colin Raffel. 2022. ByT5: Towards a token-free future
with pre-trained byte-to-byte models. *Transactions of the Association for
Computational Linguistics* 10: 291–306. https://doi.org/10.1162/tacl_a_00461

Yarowsky, David. 1995. Unsupervised word sense disambiguation rivaling
supervised methods. In *Proceedings of the 33rd Annual Meeting of the
Association for Computational Linguistics*, 189–196.
https://doi.org/10.3115/981658.981684
