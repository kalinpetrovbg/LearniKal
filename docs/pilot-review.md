# LearniKal English pilot audit

14 December 2026 / Python 3.11 / 150 drafts

The two models assessed the same questions and private marking keys. Terra received more explicit criterion definitions and did not see Luna's verdicts. The comparison measures agreement between the two runs. It cannot isolate model quality from prompt effects.

The audited [pilot](../pilot/python.json) had normalized SHA-256 digest `ef67f274db32c5358aa06bf0d6a404cba2675edcdd9b5d18b5dbc9a8b8523d3f` as computed by `pilot/check.py`.

## Agreement by subtopic

| Subtopic | Both flagged | Luna only | Terra only | Neither flagged |
| --- | ---: | ---: | ---: | ---: |
| functions | 11 | 5 | 5 | 9 |
| mutability | 6 | 10 | 3 | 11 |
| iterators | 12 | 11 | 2 | 5 |
| exception_handling | 12 | 10 | 1 | 7 |
| context_managers | 13 | 13 | 1 | 3 |
| Total | 54 | 49 | 12 | 35 |

## Concerns by criterion

A single item may have multiple concerns. A flag is a request to check a criterion. It does not confirm an error.

| Criterion | Luna | Terra | Both |
| --- | ---: | ---: | ---: |
| plain_answer | 0 | 0 | 0 |
| english | 1 | 0 | 0 |
| correct | 20 | 33 | 14 |
| unambiguous | 20 | 15 | 8 |
| fair_rubric | 31 | 14 | 5 |
| matches_level | 33 | 29 | 20 |
| matches_objective | 82 | 12 | 12 |
| distinct | 1 | 0 | 0 |

## Calibration

Each reviewer saw three unchanged reference answers paired with deliberately false syntax-error claims. Terra accepted all three originals and flagged all three false answers. Luna flagged two false answers and returned an incomplete response on one. It raised other concerns on two originals. These examples are too few to establish accuracy.

The independent checks agreed on at least one specific concern for 40 questions. Start with the 14 shared reference concerns in the private review queue. Resolve the cases with the two blind worksheets and independently scored answers before calibrating automatic approval. No draft was published.

## Metered usage

| Review | Recorded input | Recorded output | Estimated USD |
| --- | ---: | ---: | ---: |
| Luna including blind sample | 81,655 | 159,667 | 0.0880 |
| Terra | 106,596 | 29,306 | 0.2531 |

Estimates use [OpenAI list prices](https://openai.com/api/). The incomplete control has no recorded usage. Actual billing may differ.

[Blind sample](https://github.com/kalinpetrovbg/LearniKal/actions/runs/49352638538) / [Luna](https://github.com/kalinpetrovbg/LearniKal/actions/runs/49353567624) / [Terra](https://github.com/kalinpetrovbg/LearniKal/actions/runs/49355634751)
