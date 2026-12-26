# How credible fault-diagnosis benchmarks are run

Research for [issue 5](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/5), checked 2026-12-25. Facts and options only; the project's metrics, trial counts and decision rule are decided elsewhere.

## Short answer

- **Scoring:** credible benchmarks compare a structured answer (where, what kind of fault) with a label fixed at injection time. Healthy runs are scored separately. For several faults, they use exact-set scoring, per-fault precision and recall, or both.
- **Leakage:** hiding the label file is not enough. Names, task IDs, prompts, leftover state and the injector itself have given answers away.
- **Trials:** five trials of one scenario measure how consistent a variant is on that scenario. They do not make five scenarios. Average within a scenario first, then compare variants scenario by scenario.
- **Sample size:** 10-20 scenarios can show a large, one-sided difference. They cannot show that two variants are equal, or rank variants that differ on two or three scenarios.
- **Biggest validity risk here:** one person writes both the faults and the rules. Simple rules already match published methods on several public benchmarks because the faults are easy.

## Benchmarks and practices

| Benchmark | Size and ground truth | Correctness | Healthy runs | Repeats and uncertainty |
|---|---|---|---|---|
| [RCAEval](https://arxiv.org/pdf/2412.17015) | 735 injected cases; label is the injected service and indicator | Is the answer in the top *k* (AC@k)? Also runtime | None found | RE1 has 5 injections per fault-service pair, RE2 has 3; each counts as a case |
| [OpenRCA](https://proceedings.iclr.cc/paper_files/paper/2025/file/d29b8d53678015079e1d245c023e49d2-Paper-Conference.pdf) | 335 failure records, labels checked by three engineers | All requested elements (component, reason, time) must match; "partial" reported separately | None found | None found for agent runs |
| [AIOpsLab](https://arxiv.org/pdf/2501.06706) | Live injection; expected answer stored per problem | Separate detection, localisation, root-cause and mitigation tasks; time, steps, tokens | 2 no-fault problems | None found |
| [ITBench](https://arxiv.org/pdf/2502.05352) | 42 operations scenarios; label includes the propagation chain | pass@1, topology-aware partial credit, time to diagnosis | Not checked | 10 runs per scenario, standard errors |
| [ORCA-bench](https://arxiv.org/pdf/2607.28545) | 1,079 tasks from 13 fault scenarios in six recorded days | All causes named; also depth, precision, recall, hallucination rate | 195 control tasks | Judge checked against humans (weighted kappa 0.91) |
| [Cloud-OpsBench](https://arxiv.org/pdf/2603.00468) | Verified faults, captured and replayed | Outcome plus quality of evidence gathered | Not checked | Replay gives every agent the same evidence |
| [RoboDx](https://arxiv.org/pdf/2611.23816) | 94 analysed simulated-navigation tasks, 1-2 injected faults | Exact hypothesis; both faults needed on pairs | "No fault" is an answer option | One attempt; bootstrap over fault combinations |

"None found" means not found in a targeted search of the paper, not proven absent.

## ROS work

**RoboDx is the closest match.** Its diagnosis track hides the source, as this project does. The best agent named the cause on 32/44 single-fault tasks but only 10/50 two-fault tasks, often naming just one of the two. The prompt never said a cause could contain two faults, so the score mixes ability with a preference for single answers ([sections 4.2 and 6](https://arxiv.org/pdf/2611.23816)). It tests simulated navigation code, not live ROS 2 graph faults.

**ROS Help Desk** corrupts, delays or drops messages by remapping topics through an extra node, and kills nodes with a script ([section IV](https://arxiv.org/pdf/2507.07846)). *Inference:* such an injector node would be visible in the ROS graph and could reveal the answer.

We found no published benchmark for live ROS 2 graph diagnosis; the search was not exhaustive.

## Metrics

### Root cause and localisation

- **Exact match** is easy to explain but hides near misses. [OpenRCA](https://proceedings.iclr.cc/paper_files/paper/2025/file/d29b8d53678015079e1d245c023e49d2-Paper-Conference.pdf) uses it.
- **Separate fields** (right component, right fault type) show where diagnosis fails. [AIOpsLab](https://arxiv.org/pdf/2501.06706) splits its tasks this way.
- **Top-*k*** suits ranked lists but is generous when candidates are few. RCAEval's code includes a [chance baseline](https://github.com/phamquiluan/RCAEval/blob/9a0a23d439a9a0cc966e45681f943ddd366dfad3/RCAEval/benchmark/evaluation.py).
- **Evidence quality** catches right answers for wrong reasons, which [AIOpsLab](https://arxiv.org/pdf/2501.06706) observed. Hand-checking takes time; a model judge needs its own validation ([ABC checklist, O.c.1](https://arxiv.org/pdf/2507.02825)).

### False alarms and abstention

- **False alarm:** naming a fault on a healthy run. On AIOpsLab's two no-fault problems, all agents but one did this ([section 3.6.4](https://arxiv.org/pdf/2501.06706)).
- **Hallucinated cause:** naming an absent cause when something else is wrong. ORCA-bench reports this rate separately ([section 4](https://arxiv.org/pdf/2607.28545)).
- **Abstention:** answering "not enough evidence". AbstentionBench measures recall (abstained when it should) and precision (did not abstain needlessly) ([paper](https://arxiv.org/pdf/2506.09038)).

Scoring all three needs distinct "healthy" and "cannot tell" outputs. Abstention recall also needs scenarios where abstaining is correct.

A crash or empty output should not pass as "healthy": a do-nothing agent passed 38% of tau-bench airline tasks ([ABC](https://arxiv.org/pdf/2507.02825)). RoboBugBench excludes harness errors from rates but always reports their count ([section 3.4](https://arxiv.org/pdf/2610.16369)).

### Cost and time

AIOpsLab records time, steps and tokens ([section 3.2](https://arxiv.org/pdf/2501.06706)). Agents of similar accuracy can differ in cost by almost 100 times, so report both together ([AI Agents That Matter, section 2](https://arxiv.org/pdf/2407.01502)). *Inference:* for local models, time, tokens and tool calls say more than dollars. Include failed runs.

## Multi-fault scoring

| Option | Example | Trade-off |
|---|---|---|
| Exact set | [RoboDx](https://arxiv.org/pdf/2611.23816), section 3 | Strict and simple; finding one of two faults scores zero |
| Partial credit, zero if the count is wrong | [OpenRCA evaluator](https://github.com/microsoft/OpenRCA/blob/2a481ae63cb045c3eadbeca9eddaa10ec1151979/main/evaluate.py) | Ignores answer order; one extra or missing cause loses everything |
| All causes found, plus precision and recall | [ORCA-bench](https://arxiv.org/pdf/2607.28545), section 4 | Separates missed from invented causes; more numbers |
| Credit divided by answer length | [AIOpsLab example](https://github.com/microsoft/AIOpsLab/blob/576c3f080c7ae2459a972afd4a2f8d5f01828430/aiopslab/orchestrator/problems/k8s_target_port_misconfig/target_port.py) | Penalises listing everything; shown for one fault |

With recall alone, naming every possible fault scores 100%.

One fault can hide another: RoboDx has "quiet" faults that cause no failure alone ([section 2](https://arxiv.org/pdf/2611.23816)). If a fault leaves no observable evidence while the other is active, demanding both tests guessing.

## Ground truth and leakage

**Recording truth:**

1. Fix the label from the injection, not from a later diagnosis.
2. Verify that the fault took effect. One study kept 1,430 cases from 9,152 injections; many had no user-visible impact ([paper](https://arxiv.org/pdf/2510.04711)).
3. Check that the evidence identifies the cause. OpenRCA dropped records that failed this ([stage 2](https://proceedings.iclr.cc/paper_files/paper/2025/file/d29b8d53678015079e1d245c023e49d2-Paper-Conference.pdf)), yet a vendor of a root-cause product still disputes some labels ([Traversal](https://www.traversal.com/blog/openrca-isnt-root-cause-analysis-why-that-matters)).

**Known leaks:**

- **Names and IDs.** RoboDx renames identifiers, yet its task IDs and metadata revealed labels, and issue text identified the fault set for 96 of 100 tasks ([data appendix](https://arxiv.org/pdf/2611.23816)).
- **Prompt examples.** An official few-shot agent contained real benchmark examples ([HAL](https://arxiv.org/pdf/2510.11977)).
- **Prompt hints.** RCAEval's agent prompt says a fault was injected into one service at a known time ([prompt.py](https://github.com/phamquiluan/RCAEval/blob/9a0a23d439a9a0cc966e45681f943ddd366dfad3/RCAEval/agent/prompt.py)). That rules out "healthy" and "two faults".
- **Leftover state.** The ABC checklist asks for a full reset between runs and isolation from the ground truth ([T.4, T.5](https://arxiv.org/pdf/2507.02825)).

*Inference for ROS:* check node, topic and parameter names, `/rosout`, process arguments, container names, injector nodes and file paths. Use the same manifest for healthy and faulty runs.

## Trials and small-sample statistics

### What a repeat measures

A repeat shows randomness in the model and the run, not performance on faults you left out. Miller averages repeats per question and computes uncertainty across questions; pooling all answers as independent is wrong ([section 3.1](https://arxiv.org/pdf/2411.00640)).

Effective sample size ([Killip et al.](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1466680/)):

`n_eff = N × K / (1 + (K − 1) × ρ)`

N is scenarios, K is trials, and ρ is how alike trials of one scenario are. With 15 scenarios × 5 trials and an illustrative ρ = 0.5, 75 runs are worth about 25. At ρ = 1 they are worth 15.

Scenarios built from one base fault are also related. RoboDx says treating such tasks as independent overstates the evidence ([appendix D.1](https://arxiv.org/pdf/2611.23816)).

For consistency, tau-bench reports **pass^k**, the chance that all *k* trials succeed. Its estimate is `C(c,k) / C(n,k)` for *c* successes in *n* trials ([paper](https://arxiv.org/pdf/2406.12045)). With 4/5 successes, average success is 80% but pass^3 is 40%.

Miller advises against lowering temperature just to reduce variance, because it changes what is measured ([section 3.3](https://arxiv.org/pdf/2411.00640)).

### One proportion

For small samples, Brown, Cai and DasGupta recommend the Wilson or Jeffreys interval over the textbook one ([abstract](https://repository.upenn.edu/handle/20.500.14332/47517)). With p̂ = x/n and z = 1.96, Wilson is:

`(p̂ + z²/2n ± z√(p̂(1−p̂)/n + z²/4n²)) / (1 + z²/n)`

| One independent result per scenario | 95% Wilson interval |
|---|---|
| 0 false alarms in 3 healthy scenarios | 0-56% |
| 0 false alarms in 10 | 0-28% |
| 12 of 15 correct | 55-93% |
| 16 of 20 correct | 58-92% |

Pooling 60/75 repeated runs gives 70-87%, which is unjustifiably tight. In our simulation (15 scenarios with uniformly spread difficulty, 5 trials), pooled "95%" intervals contained the truth 77% of the time. A t interval on scenario averages contained it 95% of the time.

### Comparing two variants

Variants see the same scenarios, so the comparison is paired. With one yes/no result per scenario, McNemar's test uses only the scenarios where they disagree. For *b* wins and *c* losses:

`exact p = min(1, 2 × P(X ≤ min(b,c)))`, with X ~ Binomial(b+c, 0.5)

The mid-p version subtracts P(X = min(b,c)). Fagerland et al. recommend mid-p because the exact test is too conservative, although only the exact test guarantees its error rate ([paper](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3716987/)).

| Wins-losses | Exact p | Mid-p |
|---|---:|---:|
| 3-0 | 0.250 | 0.125 |
| 5-0 | 0.063 | 0.031 |
| 6-0 | 0.031 | 0.016 |
| 7-1 | 0.070 | 0.039 |

Suppose the hybrid truly wins on 35% of scenarios and loses on 5%. The chance of reaching p ≤ 0.05 is then:

| Scenarios | Exact | Mid-p |
|---:|---:|---:|
| 10 | 7% | 18% |
| 15 | 27% | 41% |
| 20 | 46% | 58% |
| 40 | 86% | 91% |

So "no significant difference" at this size is not evidence that the LLM added nothing.

### Worked example with repeats

These are invented successes out of 5 on 15 scenarios:

```text
Hybrid  5 5 5 5 5 5 5 4 4 3 2 5 0 0 1   = 54/75 (72%)
Rules   5 5 5 5 5 5 5 5 4 0 0 0 0 0 1   = 45/75 (60%)
```

- **Wrong:** treat 75 trials as independent pairs. With the fewest possible disagreements (10 wins, 1 loss), p = 0.012.
- **Right:** compare scenario averages. Only four scenarios differ: +3, +2, +5, −1. A sign-flip test tries all 16 sign patterns and counts totals at least as extreme: p = 4/16 = 0.25.
- **Effect size:** the difference is 12 percentage points. A bootstrap that resamples whole scenarios gives about −1 to +29 points. Bootstraps on so few scenarios are themselves rough.

What the data supports is "the hybrid did better on three scenarios and worse on one". SciPy supports the paired test through [`permutation_test`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html) with `permutation_type='samples'`.

Three variants give three comparisons, so chance findings become likelier. Options are the Holm correction, as in [RoboDx, appendix F.2](https://arxiv.org/pdf/2611.23816), or naming one main comparison in advance.

## What is feasible alone

| Option | Gain | Cost |
|---|---|---|
| More distinct scenarios | Best improvement in generality | Most authoring and checking work |
| More trials | Shows inconsistency; steadier averages | Compute only, with diminishing returns |
| More varied healthy runs | Tighter false-alarm bound | Cheap, but repeats of one setup count little |
| Replay captured evidence | All variants see identical evidence | Extra tooling; an agent cannot probe beyond the capture |
| Live runs | Tests the real tool | Differences mix model and system noise |

For example, 15 scenarios × 3 variants × 5 trials is 225 runs. At an assumed 3 minutes each, that is about 11 hours. A single hosted reference-model run per scenario shows one outcome each, not consistency.

## Common criticisms, and ways to avoid them

- **Easy faults.** A simple alert-counting rule matched or beat published methods on several datasets, because the faulty service usually showed the loudest symptom ([section 3](https://arxiv.org/pdf/2510.04711)). Options: report base and hard scenarios separately; include faults that share a symptom.
- **Tuning on the test.** Many agent benchmarks lack a held-out set ([AI Agents That Matter, section 5](https://arxiv.org/pdf/2407.01502)). One person cannot be blind to their own scenarios, but can hold some back, freeze rules and prompts before the final run, and disclose the limit.
- **Weak checker.** RoboBugBench's original rule accepted all 11 deliberately fake fixes ([section 4.1](https://arxiv.org/pdf/2610.16369)). Test the scorer with correct, wrong, empty and "list everything" answers.
- **Missing baselines and intervals.** The ABC checklist asks for both ([R.10, R.13](https://arxiv.org/pdf/2507.02825)). "Always healthy" and "always the commonest fault" are cheap baselines.
- **Scores without logs.** HAL found shortcuts and leakage by reading agent logs ([paper](https://arxiv.org/pdf/2510.11977)).

## Not verified

- Papers were read in part, by targeted search. Read them fully before quoting any "none found" or "not checked" entry as an absence.
- Several 2026 sources are preprints. We reproduced none of their results.
- Brown, Cai and DasGupta was read as an abstract only, so no cutoff for "small" is given.
- ρ, the win rates and the 3-minute run time are illustrations; only a pilot on the demo pipeline can supply real ones.
- Whether a ROS 2 capture can replay graph, QoS and parameter state was not investigated.

## Script

Needs Python 3, NumPy and SciPy; runs in seconds.

```python
from itertools import product
from math import comb
import numpy as np
from scipy.stats import binom, t

z = 1.959964

def wilson(x, n):
    p, d = x / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z / d * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return c - h, c + h

def mcnemar(b, c):  # exact, mid-p
    k, n = min(b, c), b + c
    tail = 2 * binom.cdf(k, n, 0.5)
    return min(1, tail), min(1, tail - binom.pmf(k, n, 0.5))

def power(n, win, lose, which):  # which: 0 exact, 1 mid-p
    return sum(comb(n, b) * comb(n - b, c) * win**b * lose**c
               * (1 - win - lose)**(n - b - c)
               for b in range(n + 1) for c in range(n - b + 1)
               if b + c and mcnemar(b, c)[which] <= 0.05)

for x, n in [(0, 3), (0, 10), (12, 15), (16, 20), (60, 75)]:
    print("wilson", x, n, wilson(x, n))
for b, c in [(3, 0), (5, 0), (6, 0), (7, 1), (8, 2), (10, 1)]:
    print("mcnemar", b, c, mcnemar(b, c))
for n in (10, 15, 20, 40):
    print("power", n, power(n, .35, .05, 0), power(n, .35, .05, 1))

hybrid = np.array([5, 5, 5, 5, 5, 5, 5, 4, 4, 3, 2, 5, 0, 0, 1])
rules = np.array([5, 5, 5, 5, 5, 5, 5, 5, 4, 0, 0, 0, 0, 0, 1])
d = hybrid - rules
nz = d[d != 0]
print("sign-flip p", np.mean([abs(np.dot(nz, s)) >= abs(d.sum())
                              for s in product((1, -1), repeat=len(nz))]))
rng = np.random.default_rng(0)
boot = d[rng.integers(0, 15, (20000, 15))].mean(1) / 5
print("difference", d.mean() / 5, np.percentile(boot, [2.5, 97.5]))

# Interval coverage: 15 scenarios, 5 trials, difficulty ~ Uniform(0, 1)
s = rng.binomial(5, rng.random((40000, 15)))
lo, hi = wilson(s.sum(1), 75)
m = s / 5
half = t.ppf(.975, 14) * m.std(1, ddof=1) / np.sqrt(15)
print("coverage pooled", np.mean((lo < .5) & (.5 < hi)),
      "by scenario", np.mean(abs(m.mean(1) - .5) < half))
```
