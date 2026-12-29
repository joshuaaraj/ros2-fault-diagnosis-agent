# ROS 2 Fault Diagnosis

A tool that inspects a running ROS 2 system, names the root cause of a failure, and shows its evidence.

## Language

**Fault**:
A departure of the running system from its intended behaviour, and the root cause a diagnosis must name.
_Avoid_: Symptom, error, bug

**Symptom**:
An observable effect of a fault, such as "my node isn't receiving data". Several faults can share one symptom.
_Avoid_: Fault, root cause

**Root Cause**:
A fault that is not itself the effect of another fault. Fixing it makes its symptoms recover; if a different fault remains, that is a second root cause.
_Avoid_: Source, trigger

**Manifest**:
An optional, hand-written description of the intended system: its expected nodes, topics, rates, QoS and frames. It is trusted as the statement of intent, and anything it leaves out is not checked.
_Avoid_: Config, baseline

**Violation**:
A failed check: a measured departure from the manifest, or an incompatibility the graph proves by itself. Without a manifest, it can also be a departure from what the system seems to intend, and is then only suspected. It can be explained as a root cause or a symptom, but the measurement stands either way.
_Avoid_: Alert, anomaly, fault

**Observation**:
A confirmed fact about a system without a manifest, such as a topic's rate or a node that left. Nothing says whether it is intended, so it is not a violation and names no cause.
_Avoid_: Finding, note, violation

**Orphan**:
A publisher on a topic that nobody subscribes to, or a subscriber on one that nobody publishes. The tool's own nodes don't count.
_Avoid_: Unconnected, dangling

**Confirmed**:
Said of a finding that the evidence proves. It covers only what is visible, such as "the expected node is absent", not the hidden reason behind it. A confirmed fault can still be a symptom of another fault.
_Avoid_: Certain, high confidence

**Suspected**:
Said of a finding that fits the evidence but cannot be proven, usually because the intended value is unknown.
_Avoid_: Possible, low confidence

**Read-only**:
Observing without changing what the target system does or holding it back. Subscribing is allowed if it can't block a publisher, and so are parameter calls that only read. Publishing to the target's topics, setting parameters, calling any other service, and inspecting or signalling its processes are not.
_Avoid_: Passive

**Recording**:
Everything the tool observed in one window, saved once. Every diagnosis is made from a recording, never from the live system.
_Avoid_: Bag, snapshot, log

**Demo Pipeline**:
The small pick-and-place-style system, written for this project, on which the whole benchmark runs.
_Avoid_: Simulation, MoveIt demo

## Faults

**QoS Mismatch**:
A publisher and subscriber on the same topic whose QoS settings are incompatible, so no data passes between them. A difference that is still compatible is not a fault.
_Avoid_: QoS error

**Wrong Remap**:
A node or topic running under a name other than the intended one.
_Avoid_: Typo, misnaming

**Dead Node**:
An intended node that is not running, or is running but no longer responding: it neither publishes nor answers a read-only parameter call. A node running under another name is a wrong remap.
_Avoid_: Crashed node, missing node

**Slow Publisher**:
A node that has not hung, but publishes a topic below its minimum rate for a reason of its own, not because its input is slow. Several topics that one node still sends, but too slowly, are one fault, together with any frames that it sends too rarely.
_Avoid_: Rate drop, lag

**Stale TF**:
A moving frame whose newest transform is older than its maximum age, or that never arrives. Its root cause can be a node upstream of the one publishing the transform.
_Avoid_: TF delay, old transform

## Benchmark

**Scenario**:
A repeatable benchmark case with a known answer: one fault, several faults, or none.
_Avoid_: Test, example

**Trial**:
One launch of a scenario, giving one recording that every variant diagnoses.
_Avoid_: Run, repeat

**Healthy Run**:
A scenario with no fault, used to measure false alarms.
_Avoid_: Baseline, control

**False Alarm**:
A root cause named on a healthy run. Naming a wrong or extra root cause when a fault is present is a wrong diagnosis instead.
_Avoid_: False positive

**Variant**:
One of the compared diagnosers: rules-only, LLM-only or hybrid.
_Avoid_: Mode, baseline

**Fallback**:
The rules' answer, returned by the hybrid because its LLM failed. An LLM that answers "I don't know" has not failed.
_Avoid_: Default, backup

**Reference Model**:
The stronger hosted model run once on the final benchmark, to separate "LLMs don't help" from "small local models are too weak".
_Avoid_: Judge, oracle

**Leak**:
Information that reveals a scenario's answer and exists only because of the benchmark. Evidence that a real system would also show is not a leak.
_Avoid_: Hint
