# Discovery experiments

## Leave one strategy out

Held-out compounds only. *accepted*: judged a compound and analysed; *forced*: best analysis whether accepted or not (comparable with B1 and B3, which assume a compound). *form*: share of held-out compounds whose member form is the grammar's first choice, seed grammar → final grammar. *rule*: the strategy's change was induced from at least 3 discovered members.

| strategy | n | system | accepted | accepted, all right | forced seam | forced, all right | form | rule |
|---|---|---|---|---|---|---|---|---|
| s_stem_es | 123 | B1_engine (seeds only) | - | - | 89.4 | 52.0 | - | - |
| s_stem_es | 123 | B3_rules (seeds only) | - | - | 71.5 | 8.9 | - | - |
| s_stem_es | 123 | seedonly | 83.7 | 32.5 | 92.7 | 34.1 | 0.5 → 0.5 | no |
| s_stem_es | 123 | noag | 1.6 | 0.0 | 74.0 | 33.3 | 0.5 → 0.5 | no |
| s_stem_es | 123 | ag | 83.7 | 32.5 | 92.7 | 34.1 | 0.5 → 0.5 | no |
| s_stem_es | 123 | ag_casc | 87.0 | 33.3 | 89.4 | 33.3 | 0.5 → 0.5 | no |
| verbal_si | 22 | B1_engine (seeds only) | - | - | 86.4 | 0.0 | - | - |
| verbal_si | 22 | B3_rules (seeds only) | - | - | 54.5 | 0.0 | - | - |
| verbal_si | 22 | seedonly | 81.8 | 4.5 | 81.8 | 4.5 | 0.0 → 0.0 | yes |
| verbal_si | 22 | noag | 0.0 | 0.0 | 72.7 | 4.5 | 0.0 → 0.0 | no |
| verbal_si | 22 | ag | 81.8 | 4.5 | 81.8 | 4.5 | 0.0 → 0.0 | yes |
| verbal_si | 22 | ag_casc | 72.7 | 4.5 | 77.3 | 4.5 | 0.0 → 0.0 | yes |
| phron | 25 | B1_engine (seeds only) | - | - | 52.0 | 48.0 | - | - |
| phron | 25 | B3_rules (seeds only) | - | - | 44.0 | 0.0 | - | - |
| phron | 25 | seedonly | 20.0 | 4.0 | 44.0 | 24.0 | 0.0 → 0.0 | no |
| phron | 25 | noag | 0.0 | 0.0 | 76.0 | 60.0 | 0.0 → 0.0 | no |
| phron | 25 | ag | 20.0 | 4.0 | 44.0 | 24.0 | 0.0 → 0.0 | no |
| phron | 25 | ag_casc | 20.0 | 4.0 | 44.0 | 32.0 | 0.0 → 0.0 | no |
| verbal_tos | 159 | B1_engine (seeds only) | - | - | 80.5 | 25.2 | - | - |
| verbal_tos | 159 | B3_rules (seeds only) | - | - | 71.1 | 1.9 | - | - |
| verbal_tos | 159 | seedonly | 83.6 | 1.9 | 66.0 | 1.9 | 1.8 → 1.8 | yes |
| verbal_tos | 159 | noag | 5.0 | 0.0 | 54.1 | 1.9 | 1.8 → 1.8 | no |
| verbal_tos | 159 | ag | 83.6 | 1.9 | 66.0 | 1.9 | 1.8 → 1.8 | yes |
| verbal_tos | 159 | ag_casc | 84.3 | 1.9 | 68.6 | 1.9 | 1.8 → 1.8 | yes |
| lengthening | 100 | B1_engine (seeds only) | - | - | 44.0 | 7.0 | - | - |
| lengthening | 100 | B3_rules (seeds only) | - | - | 41.0 | 0.0 | - | - |
| lengthening | 100 | seedonly | 73.0 | 5.0 | 59.0 | 8.0 | 0.0 → 0.0 | no |
| lengthening | 100 | noag | 4.0 | 0.0 | 55.0 | 8.0 | 0.0 → 0.0 | no |
| lengthening | 100 | ag | 73.0 | 5.0 | 59.0 | 8.0 | 0.0 → 0.0 | no |
| lengthening | 100 | ag_casc | 74.0 | 5.0 | 68.0 | 8.0 | 0.0 → 0.0 | no |

Calibration of the compound decision (cross-fitted seeds accepted / stand-in simplex words accepted):

- s_stem_es, seedonly: 90.8 / 6.0; 3771 of 7842 non-seed words accepted
- s_stem_es, noag: 16.1 / 4.5; 242 of 7842 non-seed words accepted
- s_stem_es, ag: 90.8 / 6.0; 3771 of 7842 non-seed words accepted
- s_stem_es, ag_casc: 90.0 / 5.4; 3792 of 7842 non-seed words accepted
- verbal_si, seedonly: 87.9 / 4.7; 3541 of 7741 non-seed words accepted
- verbal_si, noag: 24.9 / 5.5; 357 of 7741 non-seed words accepted
- verbal_si, ag: 87.9 / 4.7; 3541 of 7741 non-seed words accepted
- verbal_si, ag_casc: 88.1 / 4.7; 3522 of 7741 non-seed words accepted
- phron, seedonly: 88.7 / 5.3; 3507 of 7744 non-seed words accepted
- phron, noag: 21.4 / 5.1; 319 of 7744 non-seed words accepted
- phron, ag: 88.7 / 5.3; 3507 of 7744 non-seed words accepted
- phron, ag_casc: 88.8 / 5.3; 3531 of 7744 non-seed words accepted
- verbal_tos, seedonly: 90.3 / 5.4; 3787 of 7878 non-seed words accepted
- verbal_tos, noag: 29.4 / 6.1; 420 of 7878 non-seed words accepted
- verbal_tos, ag: 90.3 / 5.4; 3787 of 7878 non-seed words accepted
- verbal_tos, ag_casc: 88.7 / 5.7; 3709 of 7878 non-seed words accepted
- lengthening, seedonly: 88.2 / 5.0; 3619 of 7819 non-seed words accepted
- lengthening, noag: 30.1 / 6.4; 441 of 7819 non-seed words accepted
- lengthening, ag: 88.2 / 5.0; 3619 of 7819 non-seed words accepted
- lengthening, ag_casc: 89.3 / 5.0; 3669 of 7819 non-seed words accepted

## Discovery with all seeds: ag

3714 of 7719 non-seed words accepted as compounds (cross-fitted seeds accepted 89.9, stand-in simplex words 5.3).

Changes in member 1 forms not in the seed grammar, by number of discovered members:

- none

Changes in member 2 forms not in the seed grammar, by number of discovered members:

- none

Accepted words outside the catalogue, by where the lemma is attested:

- Iliad and other: 1299
- Iliad only: 1232
- not in Iliad: 1180

## Discovery with all seeds: noag

330 of 7719 non-seed words accepted as compounds (cross-fitted seeds accepted 22.9, stand-in simplex words 5.1).

Changes in member 1 forms not in the seed grammar, by number of discovered members:

- none

Changes in member 2 forms not in the seed grammar, by number of discovered members:

- none

Accepted words outside the catalogue, by where the lemma is attested:

- Iliad and other: 137
- Iliad only: 92
- not in Iliad: 101
