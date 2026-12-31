# Tool

Watches a running ROS 2 system for one window, then says what is wrong and shows its evidence. It knows five faults: a dead node, a QoS mismatch, a wrong remap, a slow publisher and stale TF.

## Run it

From the repo root, with the [demo pipeline](../pipeline/README.md) running:

```sh
docker build -t fault-diagnosis tool
mkdir -p runs
docker run --rm --init --network container:demo-pipeline --ipc container:demo-pipeline \
  -v "$PWD/pipeline/manifest.yaml:/work/manifest.yaml:ro" -v "$PWD/runs:/work/runs" \
  fault-diagnosis run --manifest manifest.yaml
```

It waits 3 to 10 s for discovery, says `Observing...` on stderr, observes for 15 s (`--window` changes this), prints the report and saves:

```text
runs/recordings/<id>.json              # everything it observed
runs/diagnoses/<id>/report.json        # the diagnosis; the printed report shows nothing else
runs/diagnoses/<id>/transcript.jsonl   # the conversation, if an LLM diagnosed
```

To see it find a fault, kill the camera, wait about 20 s for it to leave the ROS graph, and run the same command again:

```sh
docker exec demo-pipeline pkill -9 camera_driver
```

The pipeline's [launch options](../pipeline/README.md#launch-options) can give its nodes wrong QoS, a wrong topic name or a low rate.

If the system uses a `ROS_DOMAIN_ID`, pass the same one with `-e ROS_DOMAIN_ID=...`.

The exit code is 0 when a diagnosis was made, whatever it found, 2 for an error such as a bad manifest, and 130 after Ctrl+C.

The report also lists nodes and topics that the manifest leaves out, and topic types that differ from it; they are never faults. It skips `/rosout` and `/parameter_events`, which every node has, and `/tf` and `/tf_static` if the manifest has frames.

## Without a manifest

Leave out `--manifest`, and the volume that mounts it, to diagnose a system that has none. `run` and `diagnose` both accept this. The tool then says less, and mostly only suspects:

| Fault | What it can say |
|---|---|
| QoS mismatch | Confirmed, but it names both sides, as nothing says which is wrong |
| Wrong remap | Suspected, if one topic has only publishers and another of the same type only subscribers |
| Dead node | Suspected, if a topic has subscribers but no publisher |
| Slow publisher | Suspected, if a deadline or a rate parameter states a target. Otherwise the rate is an observation |
| Stale TF | Suspected, if a frame on `/tf` is older than 1 s, which is this tool's default, for more than 10% of the window |

Each suspected cause names the manifest entry that would settle it, in `settled_by` in `report.json`. What is only observed is listed apart and is never a violation: nodes that left during the window or didn't answer, topics that nobody subscribes to, rates and frame ages. `report.json` has it under `observations`, and its `manifest` is null.

- **Wrong remap:** the evidence can't tell which end has the wrong name. The node that is alone on its side is suspected, or the subscriber if both are, and the advice names the other end. If several unused topics fit, all are named. If fewer fit than are missing, nobody is blamed.
- **Dead node:** the name of the missing node is usually unknown, so the cause's `location` is null and its `topic` is the one that lacks a publisher. If a node that published it left during the window, that node is suspected by name. A subscriber may not need the topic, and then this is no fault.
- **Subscriptions that come with ROS** are no sign of a missing node: `/rosout`, `/parameter_events`, and `/tf` or `/tf_static` if the other one is published. If neither is, that is one missing node.
- **A target** is only used if the topic's publishers were there throughout the window.
- **A deadline** counts as a minimum rate of one message per deadline. A publisher's own goes before a subscriber's.
- **A rate parameter** is a number whose name ends in one such as `publish_rate`, `publish_frequency`, `frame_rate` or `fps`; [`expectations.py`](fault_diagnosis/expectations.py) lists them all. It states an intended rate, so the minimum is 80% of it. It is held against the fastest topic that the node publishes, leaving out those stored for late subscribers. If that topic is `/tf` or has another publisher, or the node has several such parameters, its rate is not judged. With a manifest, parameter values are never used.
- **Stale TF** blames nobody if several nodes publish on `/tf`, since ROS doesn't say which one sent a frame. The frame is then reported as unexplained.

## Record and diagnose separately

`record` takes the place of `run --manifest manifest.yaml` above and only saves the recording. `diagnose` needs Python 3.10 or newer, but not ROS or Docker. `record` doesn't see the manifest, so it listens only to topics that are in the live graph:

```sh
pip install ./tool
fault-diagnosis diagnose runs/recordings/<id>.json --manifest pipeline/manifest.yaml
```

## Diagnose with a local LLM

By default, the rules diagnose, and no model or GPU is needed. With `--variant LLM-only`, a local model does it instead, through [Ollama](https://ollama.com):

```sh
ollama pull qwen3.5:9b
fault-diagnosis diagnose runs/recordings/<id>.json --manifest pipeline/manifest.yaml --variant LLM-only
```

`run` takes the same options, but its container shares the demo pipeline's network, which can't reach Ollama. So for the demo, record in the container and diagnose outside it, as above.

- `--model` chooses another model that can call tools, `--ollama-url` another address, and `--seed` repeats a seed. The seed is random otherwise, and is saved.
- `qwen3.5:9b` is pinned to one build, so that results stay comparable. Another build is an error, which says how to use it anyway. Other models aren't pinned, but their build is saved.
- The temperature is the one the model ships with. The presence penalty is 0, thinking is off and the context is 32k tokens.

**What the model gets:** the manifest, every measurement with its ID, and the checks that couldn't be run. It isn't told which measurements are violations, nor what the rules make of them. It can look up nodes, topics, frames, parameters and logs in the same recording, and nothing else: it has no shell, files or web access. A long result is cut to about 1,000 tokens and says what was left out.

- **Parameters:** the names and values of a node, or why they are unknown, such as a node that didn't answer. A value is cut to 200 characters.
- **Logs:** what the nodes logged to `/rosout`, for all nodes or one, and from a chosen level up. Entries with the same logger, level and text are one, with a count and the times of the first and last. At most 20 are given, the most severe first and then the earliest, each cut to 200 characters. A node's child loggers count as its own. The result says how many messages the tool missed in the window, but this is only known if a single node logs.

The rules use no logs, and with a manifest no parameter values either.

**Without a manifest** it works too. The model is then told that nobody stated the intent, gets what the tool [expects instead](#without-a-manifest), and gets the observations, apart from the frame ages, which are among the measurements anyway. It names one side of a QoS mismatch, which is only suspected, as nothing says which side is wrong; the mismatch itself is still printed as confirmed. For a dead node that was never seen, it can give the topic that lacks a publisher instead of a name.

**What is checked:** only the form of its answer. The fault type must be a known one, the names must exist, the cited evidence must have been shown to it, each cause must explain at least one violation, and a slow publisher must name its topic if it explains the rate of only one that the node sends. Otherwise it is told what is wrong and can try once more. Whether its reasoning is right is not checked, so the report quotes it as "not checked". If it calls something a violation that passed its check, or leaves out one that failed, it isn't corrected, as that would give the checks' result away. The report lists the failed checks that it didn't mention.

**Confirmed or suspected** is decided by the tool, not the model. A cause is confirmed only if a measurement that the model cites proves that very fault, by the same standard as for the rules.

**Limits:** however the model behaves, the diagnosis ends, and says why.

| Limit per diagnosis | Value |
|---|---|
| Turns | 12 |
| Tool calls | 30, several allowed per turn |
| Output per turn | 4,096 tokens, or 16,000 for [Claude](#use-claude-instead-of-a-local-model) |
| Time | 5 minutes, including loading the model but not recording |
| Context | 32k tokens |

- **The last turn** is the 12th, or the one after the 30th call. The model is told that only a submission is accepted, and anything else ends the run.
- **A reply without a tool call** gets one reminder, and a second one ends the run. Prose is never read as an answer.
- **An answer in the wrong form** is sent back once with the error, even after the last turn. A second one ends the run.
- **A failed call**, such as one of an unknown tool, returns the error to the model and counts as a call. A call beyond the limit is refused, and only `transcript.jsonl` shows it.
- **A reply that is cut off**, at the output limit or because the context is full, ends the run.
- **A server error or rate limit** is retried at most twice for each request, within the 5 minutes. A server that can't be reached, or that rejects the request, isn't asked again.

**No answer:** if the run ends without a diagnosis, the outcome is "no answer", which is not the same as "I don't know". The report and transcript are saved all the same, and the exit code is 0. That includes Ollama not running. An Ollama that runs but can't use the model, for example because it isn't pulled, is an error with exit code 2, before anything is recorded.

In `report.json`, `stopped_because` under `llm` is `submitted`, `turn limit`, `tool call limit`, `output limit`, `time limit`, `context limit`, `refusal`, `no tool call`, `invalid answer`, `server error` or `spending cap`. `failed_by` is `server` for a server error, `cap` for the spending cap, `model` for the other failures, and null if there is an answer. Once the model has been asked, a server that hangs can't be told from a slow model, so that is a `time limit`. `server_errors` lists the errors that were retried.

`report.json` has the lookups under `evidence`, and the model, build, seed, settings, turns, tokens, time and reason for stopping under `llm`, with the calls that failed and the submissions under `other_calls`. `rules_answer` is null. `transcript.jsonl` beside it holds the whole conversation, one message on each line, after a first line with the tools that the model was given.

## Let a local LLM review the rules

With `--variant hybrid`, the rules diagnose first, and the model then reviews their answer. It takes the same options as LLM-only, and has the same system prompt, tools, limits and answer format:

```sh
fault-diagnosis diagnose runs/recordings/<id>.json --manifest pipeline/manifest.yaml --variant hybrid
```

- **When it is asked:** only if there is at least one violation, which includes a suspected one without a manifest. Checks that couldn't be run and observations don't count. Otherwise the rules' answer stands, and `llm` in `report.json` is null.
- **What it gets besides:** which measurements are violations, the rules' root causes, each symptom they dismissed and why, and what they left unexplained. It is told that the measurements are reliable and that the explanation may be wrong. Without a manifest, it doesn't get the observations, since no rule checks them, but it can look them up.
- **What it can change:** which violations are causes or symptoms, and the fault type and location of each cause. It can't drop or add a violation: an answer that leaves one out, or that calls something a violation that passed its check, counts as one in the wrong form.
- **Its answer is final**, even if it is "I don't know". Its causes are labelled confirmed or suspected in the same way as for LLM-only.
- **If it fails**, for any of the reasons [above](#diagnose-with-a-local-llm), the rules' answer is returned instead, and the report says why: "Blamed by the rules only; the LLM hit its 12-turn limit". A model that can't be used, for example because it isn't pulled, is still an error with exit code 2 before anything is recorded.

The report says of each cause whether the rules, the LLM or both blamed it, and shows what the LLM rejected of the rules' reasoning. Both blame the same fault if its type and location agree. Four cases also count as the same, if both explain at least one violation in common:

- The rules name both sides of a QoS mismatch, and the LLM one of them.
- The rules name several topics that may be meant by a wrong remap, and the LLM one of them.
- One of them gives a single topic that a slow publisher sends too slowly, and the other gives none, which means several.
- The rules name a stale TF for each frame of a node, and the LLM one for several of them. What they have in common must then be that a frame is too old or missing, not only a symptom of it.

In `report.json`, each cause has `blamed_by`, a list of `rules` and `llm`. `source` under `answer` is `llm`, or `rules` if the LLM failed or wasn't asked, and `fallback_reason` says why it failed. `rules_answer` always has the rules' whole answer, and `rejected` what the LLM changed in it: a `cause`, whether that `cause_kept` is still one of the LLM's, and the `violations` that it no longer explains. A symptom of something unexplained, which the LLM gives a cause of its own, has a null `cause` there.

## Use Claude instead of a local model

LLM-only and the hybrid can use Claude, a stronger model that Anthropic hosts. **It costs money, and what was recorded leaves your machine:** the manifest, the measurements and whatever the model looks up, including parameter values and log messages. This only happens if you choose such a model.

```sh
pip install './tool[claude]'
export ANTHROPIC_API_KEY=...
fault-diagnosis diagnose runs/recordings/<id>.json --manifest pipeline/manifest.yaml \
  --variant LLM-only --model claude-opus-5-6 --max-dollars 2
```

- Like Ollama, it can't be used from the tool's image, which lacks the `anthropic` package. Record in the container and diagnose outside it.
- `--model` is `claude-opus-5-6` or `claude-sonnet-5-6`, which costs half as much.
- `--effort` is `high` by default, or `medium`.
- `--max-dollars` caps the cost of one diagnosis. There is no cap by default.
- Claude Opus 5.6 needs an Anthropic organization that keeps data for 30 days, so it rejects one with zero data retention.

**What differs from a local model:** its thinking can't be turned off and counts as output, so it can write 16,000 tokens per turn. `max_output_tokens` in `report.json` has the limit that applied. The prompts, tools and other limits are the same. That includes the context of 32k tokens, which its thinking doesn't count towards, as a local model doesn't think. It accepts no temperature or seed, so both are null in `report.json`, and `--seed` is an error. If it refuses to go on, that is a failure like any other, and no other model takes over.

**The key** is read only from `ANTHROPIC_API_KEY`, and is never printed or saved. Without one, LLM-only is an error with exit code 2 before anything is recorded, and the hybrid returns the rules' answer as a [fallback](#let-a-local-llm-review-the-rules), with `failed_by` set to `server`.

**The cost** is printed, and is `dollars` under `llm` in `report.json`, which is null for a local model. It is worked out from the tokens and the prices in `claude.py`, so update those if Anthropic changes them. `input_tokens` counts all input, of which `cached_tokens` were read from the prompt cache and `cache_write_tokens` written to it. A request that broke off or ran out of time may be billed, but its tokens are unknown. So `dollars` leaves it out, `dollars_at_risk` says what such requests cost at most, and the report prints the cost as a range.

**The cap** is checked before each request, against the most that the request could cost: a full output of 16,000 tokens, and one token for each byte of new input. So a diagnosis stops before it reaches the cap, never after. Requests that may have been billed count towards it in full. As the output alone can cost $0.32 with Claude Opus 5.6, a cap below about $0.50 can allow no request at all.

**Rate limits** are retried as for a local model, but after the wait that Anthropic asks for, if that is longer and still within the 5 minutes.

## Manifest

The [demo pipeline's manifest](../pipeline/manifest.yaml) shows the format. Every field is optional, and what is left out isn't checked. Names are fully qualified and match exactly, without wildcards. A frame may also have `static: true`, and then no `max_age_s`.

A topic's `reliability` and `durability` are what its publishers offer. A subscriber may ask for less, as `/robot_state_publisher` does on `/joint_states`.

If `nodes` is given, every publisher and subscriber must be in it; one that isn't is treated as a contradiction, since it is usually a typo.

**Checked so far:** that each node runs, that it has its publishers and subscribers, that publishers and subscribers have compatible QoS, that each listed frame arrives, [isn't too old](#frames) and has the right parent, and that each topic with a `min_rate_hz` is published at least that often, if the [window is long enough](#rates) to tell.

## What it can and can't blame

- **QoS mismatch:** ROS itself judges every pair, on every topic, and the recording stores its result. The manifest's `reliability` and `durability` only decide which side is wrong. If it leaves them out, or the pair differs in something a manifest can't state, such as a deadline, one cause names both sides: its `location` is a list of the two nodes. If the manifest does state the setting but doesn't list both nodes, or a node was never discovered, the pair is reported as unexplained and nobody is blamed. A compatible difference from the manifest is not a fault.
- **Wrong remap of a topic:** a node lacks an intended topic and uses one that isn't intended for it, or has a second endpoint on one that is. This is always suspected, never confirmed: a node that always publishes an unlisted `/chatter_debug`, and lacks its `/chatter` publisher for another reason, looks exactly like one whose `/chatter` was remapped. That the endpoint is missing is still confirmed, unless an endpoint on the topic belongs to an undiscovered node. If the manifest gives a `type`, only topics of that type count, and if several fit, all are named. If exactly one unintended topic fits, a QoS mismatch that the node has there is expected to recover with the remap. If fewer topics are found than are missing, nothing is blamed.
- **Node under a wrong name:** recognised only if the node took the name of another node in the manifest, and has an endpoint that the other shouldn't have. A node running under an unlisted name is reported as a dead node, with the unlisted name in the notes.

## What couldn't be checked

A check that couldn't be run is neither passed nor failed. The printed report lists such checks under "Not checked", grouped by reason, and `report.json` gives them the status `not_run`, with the reason under `reason`, and under `problem` if several checks can share it. If nothing failed but a check wasn't run, the outcome is "no fault found, but checks incomplete". Violations are diagnosed all the same. What the manifest sets no limit for isn't checked at all, and isn't listed.

- **Nothing was received** on any topic, although publishers are listed. No rate or frame is checked then, and the report starts with "Couldn't check the system: no messages received", or says so below the diagnosis if something did fail. The usual reason is that the tool doesn't share the system's IPC namespace, which is what `--ipc` is for [above](#run-it): Fast DDS sends messages through shared memory on one machine.
  - Fast DDS then hides the names of the nodes too, so a node, publisher or subscriber that isn't visible is listed as not checked. Otherwise every node would look dead.
  - The reason can also be that the only publishing node has hung. So wherever the report advises sharing IPC, it also names every visible node that [didn't answer a parameter call](#causes-and-symptoms). It blames none of them, since the call may have been lost like the messages. A node that couldn't be asked isn't named. `report.json` lists the nodes that didn't answer under `notes`, as `unanswered_nodes`, even if something was received.
  - `/rosout` and `/parameter_events` don't count as listed publishers if every publisher's and subscriber's node is known, since a healthy node may have nothing to say there.
- **A rate or a frame's age** can't be told from what was heard: see [Rates](#rates) and [Frames](#frames). A message type that isn't installed beside the tool is one such reason.
- **Simulated time:** a stamp's age can't be told if it may be in simulated time. If nothing publishes or subscribes to `/clock`, that is ruled out. Otherwise it is decided for each moving frame. Its age isn't checked if at least one of these holds:
  - **It depends on the clock:** the node that publishes the frame, or any node [upstream](#causes-and-symptoms) of it, publishes or subscribes to `/clock`. A node with `use_sim_time` set subscribes to it.
  - **Its stamps are far from real time:** they are usually (by the median) more than a day from when they were sent. This catches a simulator that sends its frames through a separate bridge node.
  - **Its publisher isn't known:** the manifest gives none and `/tf` doesn't have exactly one, or the one in the manifest has no publisher there, so another node must have sent the frame.

  A `/clock` publisher or subscriber that was there for only part of the window counts too. If its node was never discovered, it could be any node, so no moving frame's age is checked. That a frame never arrives is still a violation.

  This has two limits. While something uses `/clock`, a frame in real time that is more than a day too old isn't checked. And a bridge that has no link to `/clock`, neither its own nor upstream, can still be judged wrongly if its simulated clock starts at the current time.
- **The tool stopped listening early** because of an error of its own. The graph is still recorded. What was heard by then still counts: a rate can pass, and a frame can be too old. Silence after it proves nothing.
- **ROS can't judge** the QoS of a publisher and subscriber.

## Recordings

Recordings in an older format, made before QoS pairs (1), messages (2), nodes' answers (3) or transforms (4) were stored, can't be diagnosed; record again. One made before parameters were stored can, but without rate parameters. If it was made before logs were stored, the LLM is told so when it asks for them.

## Rates

A topic's rate is the number of messages sent in the window, divided by its length. `report.json` gives the rate of every topic, and the printed report shows the ones that are too low.

- **The tool can miss messages** if it is overloaded. It counts them from the gaps in the publisher's sequence numbers, and a rate says when it was corrected this way.
- **A gap can also lie between two publishers**, one of which the graph doesn't show. So a rate is only corrected for a gap whose messages would have been sent at most twice as fast as the usual pace, which is the median over the rest of the recording. To show a pace, the recording needs two consecutive messages, or at least five other gaps. The messages of any other gap are doubtful: `report.json` counts them, but the rate leaves them out. If they decide whether the topic meets its minimum, it is listed under "Not checked".
- **With several publishers** in the graph, missed messages can't be counted, because `rclpy` doesn't say which one sent a message. A rate that is high enough still passes, but one that seems too low is listed under "Not checked".
- **Message types** must be installed beside the tool. Its image has those of `ros:jazzy` and `vision_msgs`. A topic of another type is listed under "Not checked" too; to measure it, add its package to the [`Dockerfile`](Dockerfile).
- **A short window can't judge a low rate.** Where the window starts decides whether it catches one message more or less. So a rate is only too low if more than one message is missing from what the minimum asks for, or more than one per publisher if the topic is silent and has several. Otherwise a low count is listed under "Not checked", with a `--window` to try. A longer one may still be needed if the rate is very close to the minimum. The extra message can also make a rate slightly below its minimum pass, so a pass alone doesn't prove that a [slow publisher's input is healthy](#causes-and-symptoms).
- **Silence follows the same rule.** With a minimum of 0.1 Hz, a silent topic with one publisher isn't checked in a window of 10 s or less, and is a violation in a longer one.
- `/parameter_events` can't be measured.

## Frames

A frame's age is the time since the stamp of its newest transform. A moving frame is a violation if it is older than its `max_age_s` for more than 10% of the window, so a shorter hiccup is no fault. A listed frame that never arrives is a violation too. `report.json` gives each frame's worst age and the share of the window for which it was too old.

- **Stale TF** names the publishing node and the frame. The node is the frame's `publisher` in the manifest, or else the only node that publishes on `/tf`. The printed report puts frames from one publisher that fail in the same way on one line; `report.json` has a cause for each. If the node also publishes a topic too slowly, its frames can be part of [one slow publisher](#causes-and-symptoms) instead.
- It is confirmed by the same rule as a [slow publisher](#causes-and-symptoms), as long as the node has a publisher on `/tf` and didn't fail to answer a parameter call. It is only suspected if the transforms are sent often enough but their stamps are already old, since those may come from the node's input, or if an input paused for longer than the maximum age. The tool doesn't look into other messages, so a node whose input arrives but lacks what it needs for a frame is blamed itself.
- **A static frame** has no maximum age and only has to arrive. If it doesn't, although its publisher runs, that is reported as unexplained.
- **The tool can miss transforms** if it is overloaded. ROS doesn't say which publisher sent a message, so the tool counts them for each child frame on its own, from the sequence numbers. Each missed one may have kept the frame fresh for its maximum age. If that decides the result, the frame is listed under "Not checked".
- **The window** should be at least 10 times the maximum age. In a shorter one, a frame can be listed under "Not checked", with a `--window` to try.
- **A wrong parent** is a violation of its own, for a moving or a static frame. Every parent that the frame arrived under must be the manifest's `parent`, so arriving under that one and another is a violation too. A leading slash doesn't matter. Transforms that the tool received shortly before or after the window count too.
  - It is always unexplained: no known fault gives a frame another parent, and ROS doesn't say which node sent a transform. It is neither a symptom of another violation nor the cause of one.
  - The frame's age is measured whatever its parent. A frame that never arrived gets no parent check.
- The age of a frame that may be in [simulated time](#what-couldnt-be-checked) isn't checked.

## Causes and symptoms

If a topic is too slow, or a frame too old or missing, and another violation is upstream of it, it is a symptom. What is upstream comes from the manifest's `publishers` and `subscribers`, from the `publisher` of each frame, and from any other links in the live graph. No fault is taken to pass through a topic that clearly meets its minimum rate, or a frame that was never too old: what fails behind it has a cause of its own. It is only suspected, though, as the tool can't see whether what passed through the healthy topic was right. `report.json` gives the reason for each symptom under `dismissed_symptoms`.

- A fault that is downstream of another one is therefore not named until the first is fixed. Faults on separate branches are all named.
- A **slow publisher** is confirmed if every topic that the node subscribes to has a minimum rate and clearly meets it, the node had its publisher throughout the window, and it either didn't fail to answer a parameter call or kept publishing to the end, as described below. Otherwise there could be another reason, and it is suspected.
- **One slow node** can fail several checks. Its topics that are too slow, and its frames that are sent too rarely, are then one slow publisher, as long as at least one topic is among them:
  - All of the failed checks are its evidence. The recording can't tell an overloaded node from one with several wrong settings, so the advice is to check for overload first.
  - It is confirmed only if each of the checks would be confirmed by itself.
  - In `report.json`, `topic` is the slow topic, or null if there are several, and `frame` is always null. `evidence` leads to every topic and frame, and the printed report names them all.
  - What fails in another way stays a cause of its own: a topic that is silent, and a moving frame that never arrives, wasn't sent during the window, or is too old only because of its stamps. A frame that is sent too rarely and has old stamps as well counts as sent too rarely.
  - None of these checks is a symptom of another one, even if the node listens to its own output, such as `/tf`.
- An input **clearly meets** its minimum if it still would with one message fewer in the window, or one fewer per publisher if it has several. An input published exactly at its minimum passes its own check, but not clearly: the count can't tell it from one that is slightly too slow. So the node after it is only suspected, however long the window, unless uneven timing happens to fit an extra message in. To have it confirmed, set the minimum a little below the intended rate.
- The graph may not show every publisher of an input. So only messages that the tool received count towards clearly meeting the minimum, not those it seems to have missed: the gap could lie between two publishers. An input with one known publisher, whose sequence numbers are out of order, never clearly meets it.
- **A running node that publishes nothing** may have hung. Just after the window, the tool asks every node for its parameters, with list, get and describe calls only, and gives it 2 s to answer:
  - A node that answers is a slow publisher, confirmed by the same rule as above.
  - A node that doesn't answer, and from which no message was heard on any topic, is a dead node. This is always suspected: a node that is only busy, or that never spins, doesn't answer either.
  - A node that couldn't be asked is a suspected slow publisher. Usually it has no parameter services, or shares its name with another node.
- **A silent topic that several nodes publish** blames one of them only if it is a suspected dead node by the rule above, and all the others answer. Those aren't blamed: one may be a standby that is meant to be silent. If two didn't answer, or it is unclear what another one is doing, nobody is blamed. The report names every node that didn't answer either way. One node with several publishers on the topic is judged like a node with one.
- **A node that publishes too slowly and doesn't answer** may have hung during the window, or may never spin, such as one that publishes from its own loop. It is a slow publisher, and is confirmed by the same rule as above if it clearly kept publishing to the end. Otherwise it is only suspected. It kept publishing if all of these hold:
  - The tool received at least three of its messages in the window.
  - The silence after the last one received is at most twice the median interval at which it sent them, allowing for those that the tool missed in between.
  - Its rate was already too low up to that last message, by the same tolerance as for the whole window. Otherwise it may have kept its rate, and hung just before the end.
- [Stale TF](#frames) differs here: a node that doesn't answer is only ever suspected of it, even if it kept sending transforms.
- Not answering is never a fault by itself.
- A node whose whole process is stopped also leaves the ROS graph after about 20 s, and never appears in it if the tool starts later. It is then absent, which confirms the dead node.
- In a **closed loop**, each violation can have caused the others. If something outside the loop and upstream of it is failing, the whole loop is a symptom. Otherwise nobody is blamed, and its violations are listed as unexplained. `report.json` lists the loops under `loops`.
- One exception: if exactly one of the nodes that publish something in the loop doesn't answer, and it publishes nothing either, it is a suspected dead node. Silent input doesn't keep a node from answering, so the loop doesn't explain that.
- Whatever is left unexplained is printed with the reason why. `report.json` has it under `unexplained_reasons`.

## Layout

`recorder.py`, and the `probe.py` that it listens with, are the only modules that need ROS. They are read-only, as [`GLOSSARY.md`](../GLOSSARY.md) defines it. A recording holds each message's times and sequence number, but no contents, except for the transforms on `/tf` and `/tf_static`, and the logger, level and text of each entry on `/rosout`. Entries from before the tool listened are included if their node still stores them: with Fast DDS, its last 400 from the last 10 s. The source file, function and line of an entry are never stored. The recording also holds the value and description of every node's parameters, so look through it before you share it. The rest reads only a recording and a manifest.

For LLM-only and the hybrid, `investigation.py` holds the conversation, `prompt.py` and `lookups.py` what the model gets, and `submission.py` checks its answer. For the hybrid, `review.py` compares that with the rules' answer. `ollama.py` and `claude.py` are the adapters to a model, one of which `cli.py` creates; `llm.py` describes what an adapter must do. Only `claude.py` needs the `anthropic` package, and only once a Claude model is chosen.

The tool never imports from `benchmark/`, and its image doesn't contain it.

## Test it

```sh
pip install './tool[test]'
pytest tool/tests                # the core; no ROS, Docker or model
pytest -n 2 tool/live_tests      # real containers; build both images first
```
