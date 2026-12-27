# Smoke test of local models on the RTX 3080 Laptop (8 GB)

Throwaway test for [issue 11](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/11), run 2026-12-26 on Ollama 0.30.11. **Not the benchmark**: four hand-written cases, three seeds each. Differences of a few runs mean little.

## Answer

- **Best two:** `qwen3.5:9b` with `presence_penalty` set to 0, and `ornith-1.5:9b`. This test can't separate them.
- **Suggested default:** `qwen3.5:9b`, penalty 0, thinking off. It got 8 of 12 at a median of 15 s. Thinking got 9 of 12 at 136 s.
- **Memory is not the limit:** both 9B models stay on the GPU at 48k context.
- **The weak point is diagnosis**, not the form of the tool calls.

## Diagnosis runs

12 runs per row, 16k context, at most 12 turns and 4,096 output tokens per turn. "Correct" means exactly the right set of fault types and nodes.

| Model | Thinking | Correct | Submitted an answer | Invalid / total calls | Unknown names | Median (max) time |
|---|---|---|---|---|---|---|
| `qwen3.5:9b`, penalty 0 | on | 9 | 12 | 0 / 180 | 10 | 136 s (253 s) |
| `qwen3.5:9b`, penalty 0 | off | 8 | 12 | 1 / 89 | 1 | 15 s (85 s) |
| `ornith-1.5:9b` | on | 9 | 10 | 0 / 134 | 32 | 133 s (297 s) |
| `ornith-1.5:9b` | off | 8 | 12 | 0 / 202 | 12 | 27 s (44 s) |
| `qwen3.5:4b`, penalty 0 | on | 8 | 10 | 0 / 124 | 2 | 36 s (73 s) |
| `qwen3.5:4b`, penalty 0 | off | 5 | 12 | 4 / 69 | 1 | 11 s (20 s) |
| `qwen3.5:9b`, as shipped | on | 4 | 10 | 1 / 162 | 22 | 59 s (219 s) |
| `qwen3.5:9b`, as shipped | off | 7 | 11 | 1 / 79 | 7 | 22 s (153 s) |
| `qwen3.5:4b`, as shipped | on | 3 | 6 | 0 / 118 | 1 | 42 s (59 s) |
| `qwen3.5:4b`, as shipped | off | 4 | 12 | 1 / 66 | 1 | 9 s (77 s) |
| `gemma4:e4b` | on | 4 | 11 | 1 / 23 | 3 | 22 s (38 s) |
| `gemma4:e4b` | off | 4 | 12 | 0 / 13 | 0 | 13 s (24 s) |
| `qwen3:8b` | on | 4 | 10 | 1 / 13 | 0 | 26 s (80 s) |
| `qwen3:8b` | off | 4 | 11 | 0 / 52 | 0 | 4 s (12 s) |

"Invalid" calls broke the tool's argument schema. "Unknown names" were well-formed calls for a node or topic that doesn't exist, mostly from a missing leading `/`.

Of the 87 wrong runs:

| What went wrong | Runs |
|---|---|
| Named the true fault, but also blamed something else, usually its downstream symptoms | 29 |
| Another wrong answer | 26 |
| No answer submitted | 17 |
| Found the QoS mismatch but not the right location | 14 |
| False alarm on the healthy case | 1 |

## Memory, speed and context

| Model | Tokens/s | Peak VRAM, 16k | Peak VRAM, 32k | Longest tested context fully on GPU | Next size tested |
|---|---|---|---|---|---|
| `qwen3.5:9b` | 61 | 6,827 MiB | 7,355 MiB | 48k | 64k: 86% on GPU, 38 tokens/s |
| `ornith-1.5:9b` | 61 | 6,827 MiB | 7,355 MiB | 48k | 64k: 86%, 38 tokens/s |
| `qwen3.5:4b` | 94 | 4,325 MiB | 4,869 MiB | 96k | 128k: 95%, 62 tokens/s |
| `gemma4:e4b` | 83 | 4,657 MiB | 4,929 MiB | 128k (model maximum) | - |
| `qwen3:8b` | 70 at 8k, 52 at 16k | 6,937 MiB, spills | not tested | 8k | 16k: 90%, 52 tokens/s |

With 28-30k tokens actually in a 32k context, all four newer models stayed on the GPU at 54-77 tokens/s and read the prompt at 1,900-2,900 tokens/s. Larger contexts were only allocated, not filled. At 48k the 9B models peak at 7,883 of 8,192 MiB, so 32k is the safer setting. The largest prompt in any diagnosis run was 13.8k tokens.

## Things that affect the agent loop

- **`presence_penalty`:** Ollama ships `qwen3.5` with 1.5. Setting it to 0 raised its four rows from 18 to 30 correct out of 48. `ornith-1.5` ships without one.
- **Structured output:** with a JSON schema in `format`, `gemma4`, `qwen3` and `ornith-1.5` returned valid JSON in all four combinations of thinking and tools. Neither `qwen3.5` size did in any: they returned prose, JSON of another shape, or nothing. This was one prompt per combination, and the cause wasn't investigated. Submitting through a tool call worked for every model.
- **Combining a schema with tools** made `ornith-1.5` return an empty diagnosis, without calling a tool, on a case with a clear fault.
- **Thinking can use a whole turn:** both 9B models hit 4,096 tokens in some turns and returned nothing.
- **Stopping:** some runs ended in plain text instead of a submit call. One reminder often fixed it. `tool_choice` can't force a call.

## The cases

All are base or healthy scenarios. No hard scenario was used, because [the benchmark rules](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/blob/main/docs/benchmark/scenarios.md) keep them from every diagnoser before the freeze.

| Case | Answer |
|---|---|
| B1 | QoS mismatch at `/object_detector` |
| B7 | Slow publisher at `/camera_driver` |
| B9 | Stale TF from `/object_detector` |
| N1 | No fault |

The model got the manifest and measurements with no verdicts, like the LLM-only variant. The hybrid's extra input was not tested.

## Limits

- Tool results are canned and the prompt was a first draft, so scores say little about the final tool.
- The cases overlap with the benchmark's base and healthy scenarios, which may be used for tuning.
- The canned log tool ignored its `min_level` argument.
- `gemma4:e4b` is the older 9.6 GB build already installed.
- Times include model loading on the first run of each batch.

## Files

[`smoke.py`](model-smoke-test/smoke.py) is the test, [`results.jsonl`](model-smoke-test/results.jsonl) the raw results, [`summary.py`](model-smoke-test/summary.py) the summary, and [`transcripts/`](model-smoke-test/transcripts) every conversation.
