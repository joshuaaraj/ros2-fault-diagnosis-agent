# Benchmark results

## Result

> No detectable difference: the LLM fixed none of the scenarios the rules got wrong.

Hybrid against rules-only on the 18 base and hard scenarios: 0 wins, 1 loss (B10). An exact two-sided sign test gives p = 1.000.

Predicted: No detectable difference: 4 wins and 0 losses for the LLM. (p = 0.125)

## Scenarios right per group

| Group | rules-only | rules-only predicted | hybrid | hybrid predicted | LLM-only |
| --- | --- | --- | --- | --- | --- |
| base | 10 of 10 (72-100%) | 10 of 10 | 9 of 10 (60-98%) | 10 of 10 | 2 of 10 (6-51%) |
| hard | 1 of 8 (2-47%) | 0 of 8 | 1 of 8 (2-47%) | 4 of 8 | 0 of 8 (0-32%) |
| healthy | 4 of 4 (51-100%) | 4 of 4 | 4 of 4 (51-100%) | 4 of 4 | 4 of 4 (51-100%) |

On the base and hard scenarios together:

- hybrid against rules-only: 0 wins, 1 loss.
- LLM-only against rules-only: 0 wins, 9 losses.
- LLM-only against hybrid: 0 wins, 8 losses.

Intervals are 95% Wilson intervals. They are a rough guide to small numbers, because the scenarios were chosen, not sampled. The hybrid and the rules always tie on healthy scenarios, so matching scores there don't show that the LLM is safe.

## Every scenario

| Scenario | rules-only | rules-only predicted | hybrid | hybrid predicted | LLM-only |
| --- | --- | --- | --- | --- | --- |
| B1 | 5/5 right | right | 5/5 right | right | 0/5 wrong |
| B2 | 5/5 right | right | 3/5 right | right | 2/5 wrong |
| B3 | 5/5 right | right | 5/5 right | right | 1/5 wrong |
| B4 | 5/5 right | right | 5/5 right | right | 1/5 wrong |
| B5 | 5/5 right | right | 5/5 right | right | 2/5 wrong |
| B6 | 5/5 right | right | 5/5 right | right | 4/5 right |
| B7 | 5/5 right | right | 5/5 right | right | 0/5 wrong |
| B8 | 5/5 right | right | 5/5 right | right | 5/5 right |
| B9 | 5/5 right | right | 5/5 right | right | 1/5 wrong |
| B10 | 5/5 right | right | 2/5 wrong | **right (prediction wrong)** | 0/5 wrong |
| H1 | 0/5 wrong | wrong | 0/5 wrong | **right (prediction wrong)** | 0/5 wrong |
| H2 | 0/5 wrong | wrong | 0/5 wrong | **right (prediction wrong)** | 0/5 wrong |
| H3 | 0/5 wrong | wrong | 0/5 wrong | wrong | 0/5 wrong |
| H4 | 0/5 wrong | wrong | 0/5 wrong | wrong | 0/5 wrong |
| H5 | 0/5 wrong | wrong | 0/5 wrong | wrong | 0/5 wrong |
| H6 | 0/5 wrong | wrong | 0/5 wrong | wrong | 0/5 wrong |
| H7 | 0/5 wrong | wrong | 0/5 wrong | **right (prediction wrong)** | 0/5 wrong |
| H8 | 5/5 right | **wrong (prediction wrong)** | 5/5 right | right | 2/5 wrong |
| N1 | 5/5 right | right | 5/5 right | right | 5/5 right |
| N2 | 5/5 right | right | 5/5 right | right | 5/5 right |
| N3 | 5/5 right | right | 5/5 right | right | 4/5 right |
| N4 | 5/5 right | right | 5/5 right | right | 4/5 right |

Correct trials, out of 5. A scenario is right with at least 3. No prediction was made for LLM-only.

## Without a manifest

| Scenario | rules-only | hybrid | LLM-only |
| --- | --- | --- | --- |
| B1 | right | right | right |
| B2 | right | right | right |
| B3 | right | right | wrong |
| B4 | right | wrong | wrong |
| B5 | wrong | wrong | wrong |
| B6 | wrong | wrong | wrong |
| B7 | wrong | wrong | wrong |
| B8 | wrong | wrong | wrong |
| B9 | wrong | wrong | right |
| B10 | wrong | wrong | wrong |
| N1 | right | right | right |
| N2 | right | right | right |
| N3 | right | right | right |
| N4 | right | right | right |
| base | 4 of 10 | 3 of 10 | 3 of 10 |
| healthy | 4 of 4 | 4 of 4 | 4 of 4 |

Exploratory: one diagnosis of each scenario's first valid recording. For a QoS mismatch, either endpoint's node is accepted.

## Secondary numbers: local model

| Count | rules-only | hybrid | LLM-only |
| --- | --- | --- | --- |
| Diagnoses | 110 | 110 | 110 |
| Correct | 75 | 70 | 36 |
| Wrong diagnoses | 25 | 34 | 33 |
| Missed faults | 0 | 0 | 0 |
| False alarms | 0 | 0 | 0 |
| "I don't know" | 10 | 6 | 1 |
| "No answer" | 0 | 0 | 40 |
| "No fault found, but checks incomplete" | 0 | 0 | 0 |
| Root causes missed | 40 | 43 | 65 |
| Extra root causes named | 15 | 28 | 43 |
| Right fault type, wrong location | 10 | 15 | 10 |
| Right location, wrong fault type | 5 | 8 | 7 |
| Fallbacks | 0 | 20 | 0 |
| Setup reruns | 0 | 0 | 0 |
| Diagnoses that called the LLM | 0 | 90 | 110 |
| Seconds, median / maximum | - | 35.06 / 178.22 | 55.24 / 201.55 |
| Tokens, median / maximum | - | 25854 / 125604 | 26513 / 131359 |
| Tool calls, median / maximum | - | 7 / 31 | 9 / 26 |

Counts are over single diagnoses, and none is used in the decision. The two "right, wrong" rows count missed root causes. Time, tokens and tool calls cover only diagnoses that called the LLM.

## Secondary numbers: without a manifest

| Count | rules-only | hybrid | LLM-only |
| --- | --- | --- | --- |
| Diagnoses | 14 | 14 | 14 |
| Correct | 8 | 7 | 7 |
| Wrong diagnoses | 2 | 5 | 4 |
| Missed faults | 2 | 2 | 2 |
| False alarms | 0 | 0 | 0 |
| "I don't know" | 2 | 0 | 0 |
| "No answer" | 0 | 0 | 1 |
| "No fault found, but checks incomplete" | 0 | 0 | 0 |
| Root causes missed | 6 | 7 | 7 |
| Extra root causes named | 2 | 5 | 4 |
| Right fault type, wrong location | 2 | 2 | 2 |
| Right location, wrong fault type | 0 | 2 | 1 |
| Fallbacks | 0 | 1 | 0 |
| Setup reruns | 0 | 0 | 0 |
| Diagnoses that called the LLM | 0 | 8 | 14 |
| Seconds, median / maximum | - | 30.08 / 65.12 | 31.86 / 124.84 |
| Tokens, median / maximum | - | 28587.5 / 63896 | 20872.5 / 54769 |
| Tool calls, median / maximum | - | 12 / 16 | 10 / 26 |

Counts are over single diagnoses, and none is used in the decision. The two "right, wrong" rows count missed root causes. Time, tokens and tool calls cover only diagnoses that called the LLM.

## Discarded trials

None.
