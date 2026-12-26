# Local models that can call tools in 8 GB

Research for [issue 4](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/4). Checked 2026-12-25. Nothing was downloaded, loaded or benchmarked: memory figures are estimates, and scores are the publishers' own unless noted.

## Short answer

- **Yes, 8 GB is enough** for a multi-step tool-calling loop with a 4B–9B model at Q4_K_M. Whether such a model diagnoses *well* is for the hands-on trial.
- **Trial shortlist:** `qwen3.5:9b`, `qwen3.5:4b`, `ornith-1.5:9b` and the installed `gemma4:e4b`. Keep the installed `qwen3:8b` as a free baseline.
- **Set the context length explicitly.** Ollama defaults to 4k tokens below 24 GB VRAM ([docs](https://docs.ollama.com/context-length)), too small for a loop that accumulates tool results.
- **Hosted reference model:** Claude Opus 5.6 or GPT-6.2 Sol. Under the assumptions below, $20 buys about 20 or 40 typical diagnoses uncached, and 53 or 107 with full prompt caching.
- **A thin loop is technically sufficient.** Pydantic AI, LangGraph and LangChain need Python 3.11+; Humble on Ubuntu 22.04 has 3.10.

## Shortlist

All are Q4_K_M. VRAM is **estimated** at 16k / 32k context with the default f16 cache; the card has 8.0 GiB.

| Model | Download | Est. VRAM, 16k / 32k | Licence | Tool-calling evidence | Installed? |
|---|---|---|---|---|---|
| `qwen3.5:9b` | [6.6 GB](https://ollama.com/library/qwen3.5) | 7.2 / 7.7 GiB | Apache 2.0 | BFCL-V4 66.1, TAU2 79.1 ([card](https://huggingface.co/Qwen/Qwen3.5-9B)) | No |
| `qwen3.5:4b` | [3.3 GB](https://ollama.com/library/qwen3.5) | 4.2 / 4.7 GiB | Apache 2.0 | BFCL-V4 50.3, TAU2 79.9 ([card](https://huggingface.co/Qwen/Qwen3.5-4B)); **at Q4**: BFCL-v3 70.6, Tau2 61.7 ([NVIDIA](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16)) | No |
| `ornith-1.5:9b` | [6.6 GB](https://ollama.com/library/ornith-1.5) | 7.2 / 7.7 GiB | MIT | MCP-Atlas 54.2 vs 46.8 for Qwen3.5-9B; Toolathlon-Verified 41.2 vs 29.6 ([card](https://huggingface.co/ornith-ai/Ornith-1.5-9B)) | No |
| `gemma4:e4b` | [6.6 GB](https://ollama.com/library/gemma4) (current build) | 6.9 / 7.2 GiB (current build) | Apache 2.0 | Tau2 42.2 ([card](https://huggingface.co/google/gemma-4-E4B-it)); **at Q4**: BFCL-v3 65.0, Tau2 38.7 ([NVIDIA](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16)) | Yes, older 9.6 GB build |
| *Baseline:* `qwen3:8b` | 5.2 GB | 7.7 / 9.9 GiB (32k spills) | Apache 2.0 | BFCL V4 42.6 overall, 41.8 multi-turn ([leaderboard data](https://gorilla.cs.berkeley.edu/data_overall.csv)) | Yes |

The three downloads total 16.5 GB against 18 GB free, so pull and remove them one at a time.

**Do not rank across rows.** Harnesses, benchmark versions and precision differ. Only the `qwen3:8b` figures come from the Berkeley leaderboard, last updated [2026-04-12](https://gorilla.cs.berkeley.edu/leaderboard.html), which lists none of the four shortlisted models. NVIDIA's table is the most useful like-for-like comparison because it tests at Q4_K_M. In it, Qwen3.5-4B's Tau2 score falls from 75.1 at BF16 to 61.7 at Q4: full-precision card scores can overstate what this GPU will run.

## Installed models

| Model | Worth testing? | Why |
|---|---|---|
| `qwen3:8b` | Yes, as baseline | Independent BFCL entry. Superseded by Qwen3.5. |
| `gemma4:e4b` | Yes | A different model family, with a very small context cache. Re-pulling gets the smaller current build. |
| `granite3.3:8b` | No | Superseded by [`granite4.2:8b`](https://ollama.com/library/granite4.2). Its 3.2 predecessor scored 26.9 on [BFCL V4](https://gorilla.cs.berkeley.edu/data_overall.csv); 3.3 is not listed. |
| `qwen2.5-coder:7b` | No | An older coding model; no agentic evidence found on a par with the shortlist. |
| `qwen3-coder:30b` | Only as a slow check | At 18.6 GB, more than half must sit in system RAM. Speed is unmeasured. |

## Considered, not shortlisted

- **[`mimo-v2.6:9b`](https://ollama.com/library/mimo-v2.6)** (6.6 GB, MIT): Toolathlon-Verified 35.2 vs 25.9 for Qwen3.5-9B ([card](https://huggingface.co/XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B)). A close alternative to Ornith, but its [registry config](https://registry.ollama.ai/v2/library/mimo-v2.6/manifests/9b) requires Ollama 0.40.15; this machine has 0.30.11.
- **[`granite4.2:8b`](https://ollama.com/library/granite4.2)** (5.3 GB, Apache 2.0): BFCL v4 52.4, τ³-bench average 58.1 ([card](https://huggingface.co/ibm-granite/granite-4.2-8b)). About 8.0 GiB at 16k, so it needs a quantised cache.
- **[`ministral-3:8b`](https://ollama.com/library/ministral-3)** (6.0 GB, Apache 2.0): about 8.3 GiB at 16k. Its [card](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512) claims native function calling but gives no BFCL or Tau score.
- **[`nemotron-3.5-bolt:e4b`](https://ollama.com/library/nemotron-3.5-bolt)** (7.9 GB): beats Gemma 4 E4B on Tau2 at Q4 (52.3 vs 38.7) but trails Qwen3.5-4B (61.7) ([card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16)). Requires Ollama 0.40.10.
- **Too large:** [`gemma4:12b`](https://ollama.com/library/gemma4) (7.7–8.0 GB before any context), [`qwen3.8`](https://ollama.com/library/qwen3.8) (18 GB+) and [`qwen4`](https://ollama.com/library/qwen4) (37 GB).

## How memory was estimated

`total = model weights + vision projector + context cache + 0.6 GB assumed overhead`

`cache bytes per token = attention layers × 2 (key, value) × KV heads × head size × 2 bytes (f16)`

Weights are layer sizes in Ollama's registry manifests; layer counts come from each model's `config.json` on Hugging Face.

| Model | Cache bytes per token | Sum at 16,384 tokens (GB) | GiB |
|---|---|---|---|
| `qwen3.5:9b`, `ornith-1.5:9b` | 8 × 2 × 4 × 256 × 2 = 32,768 | 5.63 + 0.92 + 0.54 + 0.6 = 7.69 | 7.2 |
| `qwen3.5:4b` | 8 × 2 × 4 × 256 × 2 = 32,768 | 2.65 + 0.68 + 0.54 + 0.6 = 4.47 | 4.2 |
| `qwen3:8b` | 36 × 2 × 8 × 128 × 2 = 147,456 | 5.23 + 0 + 2.42 + 0.6 = 8.24 | 7.7 |
| `gemma4:e4b` | 4 × 2 × 2 × 512 × 2 = 16,384 | 5.49 + 1.09 + 0.27 + 0.6 = 7.45 | 6.9 |
| `granite4.2:8b` | 40 × 2 × 8 × 128 × 2 = 163,840 | 5.35 + 0 + 2.68 + 0.6 = 8.63 | 8.0 |
| `ministral-3:8b` | 34 × 2 × 8 × 128 × 2 = 139,264 | 6.02 + 0 + 2.28 + 0.6 = 8.90 | 8.3 |

Qwen3.5's cache grows slowly because only 8 of its 32 layers use full attention ([card](https://huggingface.co/Qwen/Qwen3.5-9B)); its small fixed recurrent state is left out. Ornith is assumed to match Qwen3.5-9B, since its Ollama files have the same architecture and sizes. Gemma's figure assumes two global KV heads and omits its small sliding-window cache.

The 0.6 GB overhead is a guess, so totals within about 0.5 GiB of the limit are uncertain. Setting `OLLAMA_KV_CACHE_TYPE=q8_0` roughly halves the cache ([FAQ](https://docs.ollama.com/faq)). `ollama ps` shows the real CPU/GPU split.

## Runtime behaviour

**Context.** Ollama's OpenAI-compatible API cannot set context length per request; it takes a Modelfile `num_ctx` ([docs](https://docs.ollama.com/api/openai-compatibility)) or the server-wide `OLLAMA_CONTEXT_LENGTH` ([docs](https://docs.ollama.com/context-length)). Ollama recommends at least 64k for agents. By the same estimate only `qwen3.5:4b` (5.6 GiB) and `gemma4:e4b` (7.7 GiB) would hold that on the GPU, so compact tool output matters.

**Structured output.** Ollama accepts a JSON schema through `format` ([docs](https://docs.ollama.com/capabilities/structured-outputs)) or `response_format` ([docs](https://docs.ollama.com/api/openai-compatibility)). In 0.30.11, for thinking models, the schema is applied only once thinking ends ([source](https://github.com/ollama/ollama/blob/v0.30.11/server/routes.go#L2762-L2948)). Combining a schema with tools in one request is untested here; a separate final request for the report avoids the question. llama.cpp also supports JSON schemas ([docs](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)).

**Tool calls.** Ollama documents an agent loop ([docs](https://docs.ollama.com/capabilities/tool-calling)); llama.cpp supports tools through `--jinja` ([docs](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md)). Known gaps in Ollama:

- `tool_choice` is unsupported ([docs](https://docs.ollama.com/api/openai-compatibility)), so a tool call cannot be forced.
- Calls to an unlisted tool can vanish, leaving an empty reply ([issue 19187](https://github.com/ollama/ollama/issues/19187)).
- Some malformed Gemma 4 calls are dropped ([issue 20022](https://github.com/ollama/ollama/issues/20022)), and malformed Qwen-format calls can return HTTP 500 ([issue 16383](https://github.com/ollama/ollama/issues/16383)).

These are user reports, mostly on newer versions. A loop should count empty replies and server errors separately from wrong diagnoses.

**Repeatability.** Ollama says a fixed `seed` gives the same text for the same prompt ([docs](https://docs.ollama.com/modelfile)). llama.cpp warns that prompt caching can still cause nondeterministic results, because logits may differ with batch size; `cache_prompt: false` avoids that cause ([docs](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)). Live ROS data also changes the prompt between runs. A seed therefore helps, but does not replace repeated runs. Temperature 0 is not a free fix: Qwen3 warns against greedy decoding in thinking mode ([card](https://huggingface.co/Qwen/Qwen3-8B)).

## Hosted reference model

| Model | Input / cached read / output, per million tokens | Typical: uncached → cached | Heavy: uncached → cached |
|---|---|---|---|
| Claude Opus 5.6 | $4 / $0.20 / $20 ([Anthropic](https://platform.claude.com/docs/en/about-claude/pricing)) | 20 → 53 | 4 → 16 |
| GPT-6.2 Sol | $2 / $0.10 / $10 ([OpenAI](https://developers.openai.com/api/docs/models/gpt-6.2-sol)) | 40 → 107 | 8 → 32 |

The last two columns are **diagnoses per $20**. Alternatives: Claude Sonnet 5.6 costs the same as GPT-6.2 Sol, and Gemini Neon is $3 / $0.15 / $15 ([Google](https://ai.google.dev/gemini-api/docs/pricing)), giving 26 typical diagnoses uncached.

**Assumptions**

- *Typical:* 12 model calls; 4,000 starting tokens; each call adds 1,500 tokens of tool results and 800 of output. Total 199,800 input and 9,600 output.
- *Heavy:* 20 calls; 6,000 starting tokens; 3,000 and 1,500 added per call. Total 975,000 input and 30,000 output.
- Opus typical, uncached: 0.1998 × $4 + 0.0096 × $20 = **$0.99**. Sol: 0.1998 × $2 + 0.0096 × $10 = **$0.50**.
- "Cached" assumes every repeated prefix hits the cache and new input is billed at the cache-write rate ($5 and $2.50). That is a best case.
- Hidden reasoning is billed as output and tokenisers differ, so real costs may be higher.

As an example, 12 scenarios × 5 repeats × 2 LLM variants is 120 diagnoses: over budget for both models in the typical case, even fully cached. One repeat (24) costs about $24 on Opus uncached, $9 cached, or $12 on Sol uncached.

**Limits on "same code, different URL".** Anthropic's OpenAI-compatible endpoint ignores `seed`, has no prompt caching, and rejects non-default temperature on current models; Anthropic describes it as mainly for testing ([docs](https://platform.claude.com/docs/en/api/openai-sdk)). Cached Claude costs therefore need the native API. OpenAI describes `seed` as best-effort beta ([reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)); support on GPT-6.2 Sol was not confirmed. The hosted run should be treated as unrepeatable, with full transcripts saved.

## Thin loop or framework

Facts for [issue 12](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/12), which decides.

| Option | Python | What it adds |
|---|---|---|
| Thin loop with [`openai`](https://pypi.org/project/openai/) 3.76.1 or [`ollama`](https://pypi.org/project/ollama/) 0.6.5 | 3.10+ / 3.8+ | Nothing beyond the API client: limits, validation and logging are ours to write |
| [Pydantic AI](https://pypi.org/project/pydantic-ai-slim/) 2.84.0 | **3.11+** | Validated output, retries, [usage limits](https://ai.pydantic.dev/agent/), an [Ollama model class](https://ai.pydantic.dev/models/ollama/) |
| [LangGraph](https://pypi.org/project/langgraph/) 1.3.6 | **3.11+** | [Durable execution, persistence, human-in-the-loop](https://docs.langchain.com/oss/python/langgraph/overview) |
| [smolagents](https://pypi.org/project/smolagents/) 1.26.2 | 3.10+ | A ready-made agent loop |

Humble targets Python 3.10 on Ubuntu 22.04 ([REP 2000](https://www.ros.org/reps/rep-2000.html)). A 3.11+ framework would need a separate environment or process from the ROS code, or an older release. LangGraph's headline features target long-running, resumable agents; v1 is a single command.

## Not verified

- Real VRAM use, speed and tool-call reliability of every model on this GPU.
- Diagnosis quality: no published benchmark covers ROS 2 faults.
- `ornith-1.5:9b` tool calls in Ollama. Its registry config names no tool-call parser, unlike `qwen3.5:9b`, and its card documents tool use for vLLM and SGLang.
- Whether `qwen3.5:9b` leaves enough headroom at 32k.
- Actual hosted token use per diagnosis. A few paid pilot diagnoses would replace the assumptions above.
