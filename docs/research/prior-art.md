# What existing tools already cover

Research for [issue 2](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/2), checked 2026-12-25. Terms follow [GLOSSARY.md](../../GLOSSARY.md).

## Short answer

- **The named tools barely diagnose.** `ros2 doctor` has rules for QoS mismatch and one-sided topics only. ROSA, RAI and the main ROS MCP server give an LLM access to ROS; they contain no diagnosis rules of their own and publish no diagnosis benchmark that we found.
- **Closer tools exist, most of them from 2026.** Each of the five base faults is already detected by at least one open-source tool.
- **RobotOps is the closest match.** It combines a manifest, coded findings, a local LLM and cited evidence, and it publishes fault-injection results. It has no QoS finding and supports only ROS 2 Lyrical.
- **"The LLM added nothing" has a precedent.** In ROS LLM Ops, a fixed playbook did at least as well as two local models on mission recovery.
- **What we did not find:** a tool that covers all five faults on Humble and names root causes, or a public benchmark that compares rules-only, LLM-only and hybrid on them.

Everything here comes from reading source and documentation. **No tool was run.** Published results are the authors' own.

## Comparison

- **Yes**: code raises a specific finding.
- **Part**: code reports only a symptom, or only some cases.
- **LLM**: the data is available, but only an LLM or a human can judge it.
- **No**: we found no check and no dedicated data source.

| Tool | QoS mismatch | Wrong remap | Dead node | Slow publisher | Stale TF | Names a root cause? | Rules + LLM? | Humble |
|---|---|---|---|---|---|---|---|---|
| `ros2 doctor` | Yes | Part | No | No | No | No, warnings | Rules only | Yes |
| ROSA | LLM | LLM | LLM | No | No | Free text | LLM can call `ros2 doctor` | Yes, in CI |
| RAI debugging assistant | LLM | LLM | LLM | LLM | No | Free text | LLM only | No, Jazzy |
| ros-mcp-server | No | LLM | LLM | LLM | No | Left to the client | No rules | Yes |
| ros2_medkit graph watchdog | Yes | Yes, near-miss names | Yes, if seen alive | No | No, planned | Fault code and evidence | Rules; separate MCP adapter | Yes, plugin from source |
| ROS Graph Debugger | Yes | Part | Part | Yes, needs expected rate | Yes | Mostly symptoms | Rules, then MCP or briefing | Yes |
| RobotOps | LLM | Yes | Yes | Yes, needs manifest | Yes | Yes, cites evidence | **Yes** | No, Lyrical |
| ros2-detective | LLM | LLM | LLM | No | LLM | Yes | LLM only | No, Jazzy |
| DDS AutoDiag | Yes | No | No | No | No | Yes, communication only | Rules; optional LLM | Smoke-tested |
| `nav2_doctor` family | Yes, `qos_lint` | Part | Part, Nav2 servers | Yes, needs expected rate | Yes | Likely cause and hint | Rules; MCP wrapper | Yes |

## The named tools

### `ros2 doctor`

Humble registers five checks: platform, network, topic, QoS compatibility and package ([setup.py][doc-setup]).

- **QoS:** it tests every publisher/subscriber pair and prints the topic and reason, but the check omits the node names ([qos_compatibility.py][doc-qos]). The full report does list them.
- **Wrong remap:** it warns about a publisher without a subscriber, or the reverse ([topic.py][doc-topic]). It never links the two halves of a bad remap, and it also warns on harmless unused topics.
- **Rest:** no rate, TF or expected-node check, and the development branch adds none ([rolling setup.py][doc-rolling]).
- **State:** maintained; last Humble-branch commit 2026-12-14 ([commit][doc-commit]).

### ROSA

ROSA is a general ROS agent. Its ROS 2 tools list and inspect nodes, topics, services and parameters, echo topics, read logs and run `ros2 doctor` ([ros2.py][rosa-tools]). None is a dedicated rate or TF tool. It can also publish, set parameters and call services, so it is not read-only by our definition.

A 2025 paper tested ROSA as a baseline. When asked about image or lidar errors, it identified 29% of the injected fault categories, and missed node crash and message delay ([ROS Help Desk][helpdesk], Table I).

**State:** active; v1.0.11 released 2026-11-18 ([releases][rosa-rel]). CI includes a Humble job ([ci.yml][rosa-ci]).

### RAI

RAI ships a "ROS 2 Debugging Assistant": a chat window over `ros2` CLI commands ([docs][rai-docs]). Its tools include `topic hz` and `topic info`, but it has no diagnosis rules or TF tool ([cli.py][rai-cli]; [example][rai-example]).

- **Not read-only:** the docs say it runs "safe, read-only commands by default". The code also offers `param set`, `topic pub`, `service call` and `action send_goal`.
- **Benchmark:** RAI has one, but its tool-calling tasks are basic, custom-interface, manipulation and warehouse tasks, not fault diagnosis ([tasks][rai-bench]).
- **State:** active; last commit 2026-12-06 ([commit][rai-commit]). Setup requires Jazzy ([install][rai-install]).

### ROS MCP servers

- **[ros-mcp-server][rmcp]** works through rosbridge. It returns a topic's type, publishers and subscribers, but no QoS ([topics.py][rmcp-topics]). It can also publish and set parameters. The README lists Humble; v3.1.2 was released 2026-09-23 ([releases][rmcp-rel]).
- **[wise-vision/ros2_mcp][wv]** uses `rclpy` directly, supports Humble, and has a real read-only mode. Its documented tools are for access, not diagnosis ([tool list][wv-tools]).

## Closer competitors

### ros2_medkit graph watchdog

The strongest rule-based overlap. Its tracking issue describes QoS mismatch, remap typo, node death and stale TF in nearly our terms ([issue 570][mk-570]).

- **Delivered:** QoS mismatch, orphan, node death, parameter drift and lifecycle state. Stale TF and latency budgets are reserved but not delivered ([README][mk-readme]).
- **Remap limit:** by default it pairs topics only when the final name differs by one character. A dropped namespace is documented as undetectable.
- **State:** very active; 0.8.0 released 2026-12-22 ([releases][mk-rel]). The gateway is packaged for Humble, but the watchdog is excluded from the binary release and must be built from source ([changelog][mk-change]).
- **LLM:** a separate, thin [MCP adapter][mk-mcp] exposes the gateway.

### ROS Graph Debugger

It covers QoS mismatch, low rate and stale TF on Humble, with evidence and suggested actions ([analysis.py][rgd-analysis]). A wrong remap appears as separate `no_publisher` and `no_subscriber` issues, and we found no live "expected node is missing" issue. An LLM can read results through MCP. It publishes no AI diagnosis accuracy ([evaluation][rgd-eval]). Last default-branch commit: 2026-10-14.

### RobotOps

The closest overall design ([README][ro-readme]).

- **Method:** a local `qwen3:4b` picks read-only tools. Code turns results into numbered findings by comparing them with a [manifest][ro-manifest]. The model names the faulty component and cites findings, and code rejects unsupported diagnoses ([diagnosis.py][ro-diag]).
- **Results:** 15 of 15 correct (five faults, three runs each, on its own demo robot; [results][ro-results]). The faults include TF failure, topic mismatch and node crash.
- **Limits:** "correct" means the right component was named. The [runner][ro-bench] has no rules-only variant and never asks the agent to diagnose a healthy run. QoS values are returned without a compatibility check ([topics.py][ro-topics]). Low rate raises a finding, but was not a benchmarked fault.
- **State:** created 2026-09-20, last commit 2026-10-02. Tested only on Lyrical, and the README says no licence has been added.

### ros2-detective

It sends one snapshot of TF, graph, QoS, parameters and logs to Claude, and gets back a root cause, reasons and a fix ([prompt.py][det-prompt]). Its stated v0.1 scope is TF faults on Jazzy ([README][det-readme]). First published 2026-12-18 ([PyPI][det-pypi]).

**Watch this one:** it plans a 30-bug benchmark, ROSBench-Fault, with `ros2 doctor` and bare Claude as baselines. It is not published yet ([plan][det-bench]).

### DDS AutoDiag

It has 23 communication rules, including reliability and durability mismatch, with optional local or hosted LLM explanations ([rules][dds-rules]). It is read-only and smoke-tested on Humble ([README][dds-readme]). Its [AI benchmark][dds-bench] scores RViz configuration, including one QoS fix, not fault diagnosis.

### `nav2_doctor` and related tools

[nav2_doctor][n2d] is a read-only Nav2 checker for Humble that covers stale TF, silent sensors, inactive servers and low rates. Sibling tools add [QoS][qoslint] and [TF][tfaudit] checks, and an [MCP server][n2mcp] wraps them. Its [benchmark][n2bench] includes healthy runs and repeated seeds, but uses synthetic streams and calls itself only a regression check.

## Published diagnosis evidence

| Work | What was compared | Healthy runs? | Relevance |
|---|---|---|---|
| [ROS LLM Ops][ops-eval], Jazzy | Playbook 55/65, `qwen3.5:9b` 54/65, `qwen3.5:4b` 50/65 missions ended correctly | Yes, 3 scenarios | Rules vs LLM, but shared checks and gate; scores recovery, not diagnosis |
| [Robot Debug Lab][rdl], Lyrical | On one unseen TF fault: rules 0/2, LLM without tools 1/2, LLM with tools 2/2 | Not in this test | Closest three-way comparison; only six runs |
| [Porto dissertation][porto], Humble | 4 LLMs, 16 scenarios, 256 runs | Yes | No rules-only variant; LLM judge; code is private |
| [UDM-Bench][udm], Humble simulator | Ways of giving an LLM recorded telemetry; 47 missions | Yes, 24 clean | Offline; sensor and navigation faults; fault injectors not released |
| [ROS Help Desk][helpdesk] | Its detector vs ROSA | None reported | Sensor, message and crash faults; true cause scored 18% |
| [RoboDx][robodx] | LLM repair, and diagnosis with code hidden | None found | Best model named both faults on 10 of 50 two-fault tasks |

The results do not agree on whether an LLM helps. The one small test that favours it used a fault the rules did not cover; the larger recovery test found no gain.

## Gaps

These are gaps in what we found, not proof that nothing exists. No tool or benchmark we examined provides:

1. **All five base faults on Humble with a named root cause.** ROS Graph Debugger and the `nav2_doctor` family come closest on detection.
2. **A rules-only, LLM-only and hybrid comparison on these faults**, using the same live system and evidence.
3. **A QoS mismatch in an LLM diagnosis benchmark.** The nearest is DDS AutoDiag's RViz task, where the LLM repairs display settings.
4. **Linking a remap when the names are not near misses and no manifest exists.** RobotOps needs its manifest; medkit needs similar names.
5. **Reproducible live-graph scoring of both root cause and false alarms.** RobotOps lacks healthy runs in its benchmark, the Porto code is private, and the `nav2_doctor` benchmark is synthetic.
6. **Combinations of the base faults.** ROS LLM Ops tests one double fault and RoboDx tests code faults; neither tests combinations of these five.

## Not verified

- Detection accuracy, false-alarm rate and Humble behaviour of every tool, because none was run.
- Whether an LLM client would correctly diagnose from data marked "LLM".
- Private or commercial tools, and repositories our searches missed.
- Licences and maintenance beyond the dates given.
- When medkit's stale-TF detector or ROSBench-Fault will ship.

[doc-setup]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2doctor/setup.py
[doc-qos]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2doctor/ros2doctor/api/qos_compatibility.py
[doc-topic]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2doctor/ros2doctor/api/topic.py
[doc-rolling]: https://github.com/ros2/ros2cli/blob/1706baa64913514cf0f928ac08a8685b157edada/ros2doctor/setup.py
[doc-commit]: https://github.com/ros2/ros2cli/commit/0466d476bec79d98c4c7425b30517289f630ae20
[rosa-tools]: https://github.com/nasa-jpl/rosa/blob/ec777da5905aa1d6f78dda92cdc0b8172a328445/src/rosa/tools/ros2.py
[rosa-ci]: https://github.com/nasa-jpl/rosa/blob/ec777da5905aa1d6f78dda92cdc0b8172a328445/.github/workflows/ci.yml
[rosa-rel]: https://github.com/nasa-jpl/rosa/releases/tag/v1.0.11
[helpdesk]: https://arxiv.org/abs/2507.07846
[rai-docs]: https://github.com/RobotecAI/rai/blob/0b19ba94a1c6420113b4767396b588e02f53656f/docs/demos/debugging_assistant.md
[rai-cli]: https://github.com/RobotecAI/rai/blob/0b19ba94a1c6420113b4767396b588e02f53656f/src/rai_core/rai/tools/ros2/cli.py
[rai-example]: https://github.com/RobotecAI/rai/blob/0b19ba94a1c6420113b4767396b588e02f53656f/examples/debugging_assistant.py
[rai-bench]: https://github.com/RobotecAI/rai/tree/0b19ba94a1c6420113b4767396b588e02f53656f/src/rai_bench/rai_bench/tool_calling_agent/tasks
[rai-commit]: https://github.com/RobotecAI/rai/commit/0b19ba94a1c6420113b4767396b588e02f53656f
[rai-install]: https://github.com/RobotecAI/rai/blob/0b19ba94a1c6420113b4767396b588e02f53656f/docs/setup/install.md
[rmcp]: https://github.com/robotmcp/ros-mcp-server/blob/476591ac058f58cae810cc775e50b51f8d3d757c/README.md
[rmcp-topics]: https://github.com/robotmcp/ros-mcp-server/blob/476591ac058f58cae810cc775e50b51f8d3d757c/ros_mcp/tools/topics.py
[rmcp-rel]: https://github.com/robotmcp/ros-mcp-server/releases/tag/v3.1.2
[wv]: https://github.com/wise-vision/ros2_mcp/blob/4f287b046977a86a3862d9840359cd91dca4a1c6/README.md
[wv-tools]: https://github.com/wise-vision/ros2_mcp/blob/4f287b046977a86a3862d9840359cd91dca4a1c6/docs/generated/tools.md
[mk-570]: https://github.com/selfpatch/ros2_medkit/issues/570
[mk-readme]: https://github.com/selfpatch/ros2_medkit/blob/0b0401fed0088799aa11702f9cdb555c096d5e98/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md
[mk-change]: https://github.com/selfpatch/ros2_medkit/blob/0b0401fed0088799aa11702f9cdb555c096d5e98/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/CHANGELOG.rst
[mk-rel]: https://github.com/selfpatch/ros2_medkit/releases/tag/0.8.0
[mk-mcp]: https://github.com/selfpatch/ros2_medkit_mcp
[rgd-analysis]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py
[rgd-eval]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/docs/evidence-collection.md
[ro-readme]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md
[ro-manifest]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/demo_robot/manifest.json
[ro-diag]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/agent/diagnosis.py
[ro-results]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/benchmarks/results_20260920_052452.md
[ro-bench]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/benchmarks/run_benchmark.py
[ro-topics]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/topics.py
[det-prompt]: https://github.com/Prer1n1/ros2-detective/blob/0597350657bf813a83bc8f3a4515d183e78e3e67/src/ros2_detective/prompt.py
[det-readme]: https://github.com/Prer1n1/ros2-detective/blob/0597350657bf813a83bc8f3a4515d183e78e3e67/README.md
[det-bench]: https://github.com/Prer1n1/ros2-detective/blob/0597350657bf813a83bc8f3a4515d183e78e3e67/benchmark/README.md
[det-pypi]: https://pypi.org/project/ros2-detective/
[dds-rules]: https://github.com/Animesh2507/dds-autodiag/blob/f36b89f86bca16530989a25b32563dc2f3f643ba/docs/reference/rules.md
[dds-readme]: https://github.com/Animesh2507/dds-autodiag/blob/f36b89f86bca16530989a25b32563dc2f3f643ba/README.md
[dds-bench]: https://github.com/Animesh2507/dds-autodiag/blob/f36b89f86bca16530989a25b32563dc2f3f643ba/docs/reference/ai-benchmark.md
[n2d]: https://github.com/darshmenon/nav2_doctor/blob/a06c7553c1a0ce1b88a50071f2122bcb160c670a/README.md
[qoslint]: https://github.com/darshmenon/qos_lint
[tfaudit]: https://github.com/darshmenon/tf_audit
[n2mcp]: https://github.com/darshmenon/ros2_doctor_mcp/blob/247df0a8a0f87d17ada9eac6e2c3e3acd3f796cd/README.md
[n2bench]: https://github.com/darshmenon/ros2-doctor-bench/blob/2ff384681a87fde91fed6408405ea42033d5aee9/README.md
[ops-eval]: https://github.com/ApurvK032/ros-llm-ops/blob/afabc62c59e4176afb65d843858f5c743125f45a/docs/evaluation.md
[rdl]: https://github.com/SeeWhy-star/robot-debug-lab/blob/7d52ed559ab77bb61776fa17dc6fe8e87314cbe2/docs/experiments/unseen-transform-ablation.md
[porto]: https://repositorio-aberto.up.pt/handle/10216/176096
[udm]: https://github.com/Phyware-Labs/udm-bench/blob/fd5d7ddfc34325232a56dc3d4db424c58566136f/README.md
[robodx]: https://arxiv.org/abs/2611.23816
