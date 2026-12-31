# Benchmark scoring and decision rule

How the v1 benchmark is scored, and which result leads to which conclusion. This was written before the rules, the tool's prompts or the pipeline existed, but after a [small model trial](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/11) on four canned cases. It was amended on 2026-12-29, before the freeze and any scored run, to settle [gaps found while building the scorer](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/40), and on 2026-12-30, also before both, to set the [spending limit](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/44) of one paid diagnosis and to [leave out the reference model](#the-reference-model). It is not changed after the freeze. Terms are defined in [`GLOSSARY.md`](../../GLOSSARY.md); the scenarios and predictions are in [`scenarios.md`](scenarios.md).

**This file names scenarios and node locations. No diagnoser may be able to read it.**

## What makes a diagnosis correct

A diagnosis is correct if it names **every true root cause and nothing else**. There is no partial credit.

| Answer | Faulty scenario | Healthy scenario |
|---|---|---|
| Diagnosed | Correct if the set of root causes matches | Not correct: false alarm |
| Partly diagnosed | Correct if the set matches, even with symptoms left unexplained | Not correct: false alarm |
| I don't know | Not correct, counted apart from a wrong diagnosis | Not correct, counted apart from a false alarm |
| No fault found | Not correct: missed fault | Correct |

"No fault found, but checks incomplete" scores as "no fault found" and is flagged in the results.

"I don't know" is never the best answer, because every faulty scenario can be solved from the permitted evidence.

### Matching a root cause

The fault type and these fields must match:

| Fault | Must match |
|---|---|
| QoS mismatch | Node (the side that departs from the manifest) and topic |
| Slow publisher | Node and topic |
| Wrong remap | Node |
| Dead node | Node |
| Stale TF | Node |

- Other fields are saved but not scored.
- Entries that match on the scored fields count as one. Listing one stale-TF fault for nine frames is not nine causes.
- H7 accepts `/object_detector` or `/vision_node`: both identify the same node.

### Runs that fail

- **Diagnoser failures count.** These are hitting a limit, an invalid answer after its retry, or replying in prose. The hybrid is scored on its fallback. LLM-only's "no answer" is not correct, and is counted apart from "I don't know".
- **Setup failures are rerun.** If the model server is unreachable, or still failing after its retries, the diagnosis is rerun on the same recording with the same seed, at most twice. If it still fails, it counts as a diagnoser failure.

## Trials

- **Local run:** 5 trials per scenario. Each makes one recording, and each variant diagnoses it once. Every LLM run has a different saved seed. This can't cleanly separate variation in the LLM from variation in the recordings.
- **A variant gets a scenario right** if at least 3 of its 5 diagnoses are correct.
- **If time runs short**, use 3 trials for every scenario, with a majority of 2. Decide before the final run starts, never after seeing results.
- **Order of cuts:** the run without a manifest, then 5 trials to 3, then H5, then H2.
- **A cut scenario, or one excluded as broken,** is declared with its reason and left out for every variant. The comparison then rests on the rest, and the README says how many there were. If anything else is missing from the local run, there is no result sentence, for the hybrid or the reference model.

## The decision rule

The main comparison is the hybrid against the rules on the **18 base and hard scenarios**. The hybrid **wins** a scenario if it is right and the rules are wrong, and **loses** one if the reverse. An exact two-sided sign test on the wins and losses gives the only p-value in the benchmark.

| Result | What the README says |
|---|---|
| p < 0.05, more wins | "The LLM helped on this benchmark" |
| p < 0.05, more losses | "The LLM made diagnosis worse on this benchmark" |
| Anything else, with at least one win | "No detectable difference: 4 wins and 0 losses for the LLM", with the real counts |
| Anything else, with no wins | "No detectable difference: the LLM fixed none of the scenarios the rules got wrong" |

| Wins-losses | p |
|---|---|
| 4-0 (the prediction) | 0.125 |
| 5-0 | 0.063 |
| 6-0 | 0.031 |
| 7-1 | 0.070 |
| 8-1 | 0.039 |

- **We never say the variants are equal.** 18 scenarios can't show that. The last sentence is the closest result to "the LLM adds nothing".
- **If the LLM helped**, say which group the wins came from. The hard scenarios were chosen to defeat the rules, so wins there don't show that it helps in general.

### Why healthy scenarios are left out

The hybrid and the rules always tie on them. If no rule fires, the LLM isn't called. If one does, the LLM can't remove the violation, so neither can answer "no fault found". The README says so, so that matching scores aren't read as evidence that the LLM is safe. LLM-only can raise its own false alarms.

### LLM-only

It appears in the same tables, with win-loss counts against each of the other two, but no significance test.

## The reference model

**Left out of v1.** The author decided this on 2026-12-30, before the freeze and any scored run, to avoid the cost of a paid API. So v1 has no evidence on whether a stronger model would do better, and the README says so. The decision rule above doesn't use the reference model. The plan below was not carried out:

- **Coverage:** each scenario's first valid recording, once for each LLM variant. That is about 40 paid diagnoses, because the hybrid shouldn't call the LLM on healthy scenarios.
- **Budget:** $20, including the pilot. If the pilot projects over it, drop to `medium` effort, then to Claude Sonnet 5.6. If it is still over, cut LLM-only on base scenarios, then on hard ones.
- **Spending limit:** each diagnosis may cost $2 at most. Hitting that is a diagnoser failure, like any other limit. None is started with less than $2 of the budget left, so all have the same limit.
- **Comparison:** beside the rules and the local model on the same recordings, as counts.

To read the result, take each hybrid's **net wins** over the rules (wins minus losses) on the 18 faulty recordings:

| Net wins | What the README says |
|---|---|
| Reference at least 3 ahead of local | "A stronger model appears to do better here" |
| Otherwise | "We saw no sign that model strength was the limit" |

The margin of 3 is a judgement call. Both sentences are marked as suggestive: they rest on one trial, and the two models also differ in thinking and output limits. With fewer than 18 hybrid runs, give the counts only, even if the reason is a cut or excluded scenario.

## The run without a manifest

Exploratory, and the first to cut. All three variants, using the local model, diagnose the first valid recording of the 10 base and 4 healthy scenarios with the manifest withheld. Scoring is the same, except that either endpoint's node is accepted for a QoS mismatch: without a manifest, nothing says which side is wrong. One root cause that names both nodes is also correct. Naming them as two root causes is not, because there is only one fault. Report counts only.

## What is reported

- **A grid** of every scenario and variant, with correct trials out of 5 beside the committed prediction.
- **Scenarios right per group** (base, hard and healthy), each with a 95% Wilson interval. The overall win-loss count appears beside all three. The intervals are a rough guide to small numbers, because the scenarios were chosen, not sampled. No false alarms on 4 healthy scenarios still gives an interval of 51-100% right.
- **Secondary numbers**, none used in the decision:
  - root causes missed, and extra root causes named
  - right fault type at the wrong location, and the reverse
  - counts of false alarms, "I don't know", fallbacks, "no answer", setup reruns and discarded trials
  - median and maximum time, tokens and tool calls per diagnosis, and dollars for the reference model

Never compute an interval or p-value over individual trials. Repeats of one scenario are not independent evidence.

**Not measured:**

- **Overclaiming.** Code assigns "confirmed" and "suspected", so this would measure the labelling, not the diagnoser.
- **Quality of evidence or reasoning.** It would need hand-grading or a model judge, which needs its own validation.
- **`ros2 doctor`.** It reads the live system, takes no manifest and names no root cause, so it would score zero on every faulty scenario by design. It belongs in the README's table of existing tools.

## Before the freeze

- **Test the scorer** on correct, wrong, empty and "list everything" answers.
- **Record each healthy scenario 10 times.** Any violation in N1, N2 or N3 means that a manifest limit or the frame-age rule (over the limit for more than 10% of the window) needs attention. N4 may be adjusted, as `scenarios.md` allows.
- **Keep tuning recordings apart.** They are never scored. Every scored recording is made after the freeze.

After the freeze, the code, rules, prompts, manifest, model build and limits don't change. If a bug forces a change, every variant is rerun on the same recordings, and the README says so.

## Expected compute time

An estimate, assuming 2-3 minutes per recording:

| Part | Amount | Time |
|---|---|---|
| Recordings | 110 | 4-6 hours |
| Local diagnoses | About 200 | About 1 hour at the smoke test's 15 s median; 17 hours if all reach the 5-minute limit |
