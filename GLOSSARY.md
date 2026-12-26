# ROS 2 Fault Diagnosis

A tool that inspects a running ROS 2 system, names the root cause of a failure, and shows its evidence.

## Language

**Fault**:
A departure of the running system from its intended behaviour, and the root cause a diagnosis must name.
_Avoid_: Symptom, error, bug

**Symptom**:
An observable effect of a fault, such as "my node isn't receiving data". Several faults can share one symptom.
_Avoid_: Fault, root cause

**Manifest**:
An optional description of the intended system: its expected nodes, topics, rates and frames.
_Avoid_: Config, baseline

**Read-only**:
Observing without changing the target system's behaviour. Subscribing is allowed; publishing, setting parameters, calling state-changing services and killing processes are not.
_Avoid_: Passive

**Demo Pipeline**:
The small pick-and-place-style system, written for this project, on which the whole benchmark runs.
_Avoid_: Simulation, MoveIt demo

## Benchmark

**Scenario**:
A repeatable benchmark case with a known answer: one fault, several faults, or none.
_Avoid_: Test, example

**Healthy Run**:
A scenario with no fault, used to measure false alarms.
_Avoid_: Baseline, control

**Variant**:
One of the compared diagnosers: rules-only, LLM-only or hybrid.
_Avoid_: Mode, baseline

**Reference Model**:
The stronger hosted model run once on the final benchmark, to separate "LLMs don't help" from "small local models are too weak".
_Avoid_: Judge, oracle
