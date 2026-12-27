#!/usr/bin/env python3
"""THROWAWAY smoke test for issue 11. Not the benchmark. Stdlib only.

  smoke.py loop MODEL [--think on|off] [--seeds 1 2 3] [--ctx 16384]
  smoke.py ctx  MODEL        # which context sizes stay fully on the GPU
  smoke.py fill MODEL CTX    # speed with the context about 85% full
  smoke.py schema MODEL      # tools history + JSON-schema final answer
Results are appended to results.jsonl; transcripts go in transcripts/.
"""
import argparse, json, os, subprocess, threading, time, urllib.request, urllib.error

URL = "http://localhost:11434/api/"
HERE = os.path.dirname(os.path.abspath(__file__))
MAX_TURNS, MAX_PREDICT = 12, 4096
EXTRA = {}  # sampling overrides from --opt

def post(path, body, timeout=900):
    req = urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

def ps(model):
    with urllib.request.urlopen(URL + "ps") as r:
        for m in json.load(r)["models"]:
            if m["name"] == model:
                return m
    return {}

def unload(model):
    post("generate", {"model": model, "keep_alive": 0})
    for _ in range(40):
        if not ps(model): break
        time.sleep(0.5)
    time.sleep(2)

class Vram(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True); self.peak = 0; self.stop = False
    def run(self):
        while not self.stop:
            o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True).stdout.strip()
            self.peak = max(self.peak, int(o or 0)); time.sleep(0.5)

MANIFEST = """nodes: [/camera_driver, /object_detector, /grasp_planner, /arm_controller, /robot_state_publisher]
topics:
  /camera/image: {type: sensor_msgs/msg/Image, publishers: [/camera_driver], subscribers: [/object_detector], min_rate_hz: 25, reliability: best_effort, durability: volatile}
  /detections: {type: vision_msgs/msg/Detection2DArray, publishers: [/object_detector], subscribers: [/grasp_planner], min_rate_hz: 20, reliability: reliable, durability: volatile}
  /grasp_pose: {type: geometry_msgs/msg/PoseStamped, publishers: [/grasp_planner], subscribers: [/arm_controller], min_rate_hz: 20, reliability: reliable, durability: volatile}
  /joint_states: {type: sensor_msgs/msg/JointState, publishers: [/arm_controller], subscribers: [/robot_state_publisher], min_rate_hz: 40}
  /tf: {type: tf2_msgs/msg/TFMessage, publishers: [/object_detector, /robot_state_publisher], subscribers: [/grasp_planner]}
frames:
  - {parent: panda_link0, child: camera_optical_frame, static: true, publisher: /robot_state_publisher}
  - {parent: camera_optical_frame, child: object, publisher: /object_detector, max_age_s: 0.5}
  - {parent: panda_link0, child: panda_link1, publisher: /robot_state_publisher, max_age_s: 0.5}
"""
NODES = ["/camera_driver", "/object_detector", "/grasp_planner", "/arm_controller", "/robot_state_publisher"]
TOPICS = ["/camera/image", "/detections", "/grasp_pose", "/joint_states", "/tf"]
FAULTS = ["qos_mismatch", "wrong_remap", "dead_node", "slow_publisher", "stale_tf"]

def case(rates, obj_age, qos="all pairs compatible", stamps=None, logs=None, params=None, truth=None):
    return dict(rates=dict(zip(TOPICS[:4], rates)), obj_age=obj_age, qos=qos, stamps=stamps or {},
                logs=logs or {}, params=params or {}, truth=truth)

STALE_LOG = "[WARN] camera_optical_frame -> object transform is 2.0 s old; no target published"
CASES = {
    "B1_qos": case([30.0, 0.0, 0.0, 50.0], None,
        qos="/camera/image: /camera_driver offers best_effort, /object_detector requests reliable: INCOMPATIBLE. All other pairs compatible.",
        logs={"/object_detector": "[WARN] New publisher discovered on topic '/camera/image', offering incompatible QoS. No messages will be received from it. Last incompatible policy: RELIABILITY",
              "/grasp_planner": "[WARN] camera_optical_frame -> object transform does not exist"},
        truth=("qos_mismatch", "/object_detector")),
    "B7_slow": case([10.0, 10.0, 10.0, 50.0], 0.13, params={"/camera_driver": {"frame_rate": 10.0}},
        truth=("slow_publisher", "/camera_driver")),
    "B9_stale": case([30.0, 30.0, 0.0, 50.0], 2.04, stamps={"/detections": 0.03},
        logs={"/grasp_planner": STALE_LOG}, truth=("stale_tf", "/object_detector")),
    "N1_healthy": case([29.9, 29.9, 29.8, 50.0], 0.05, truth=None),
}

def measurements(c):
    f = lambda a: "never received" if a is None else f"median {a:.2f} s"
    over = "100%" if (c["obj_age"] or 0) > 0.5 else "0%"
    return ("Nodes: all five expected nodes present; no unlisted nodes.\n"
        "Endpoints: every expected publisher and subscriber present under its expected topic name.\n"
        f"QoS: {c['qos']}\nSending rate over 15 s (probe loss 0%): " +
        ", ".join(f"{t} {r} Hz" for t, r in c["rates"].items()) +
        f"\nFrame age: camera_optical_frame -> object {f(c['obj_age'])}" +
        (f", over its limit {over} of the window" if c["obj_age"] is not None else "") +
        "; panda_link0 -> panda_link1 median 0.02 s, over its limit 0% of the window; "
        "panda_link0 -> camera_optical_frame static, received.")

def tool(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}
S = {"type": "string"}
ANSWER = {
    "root_causes": {"type": "array", "description": "Empty if no fault was found", "items": {"type": "object", "properties": {
        "fault_type": {"type": "string", "enum": FAULTS},
        "location": {"type": "string", "description": "Fully qualified name of the node at fault"},
        "explains": {"type": "array", "items": S, "description": "Violations this root cause explains"},
        "evidence": {"type": "string"}}, "required": ["fault_type", "location", "explains", "evidence"]}},
    "unexplained": {"type": "array", "items": S, "description": "Violations no root cause explains"}}
TOOLS = [
    tool("get_topic_endpoints", "Publishers and subscribers of a topic, with their QoS", {"topic": S}, ["topic"]),
    tool("get_header_stamp_age", "Age of the header stamps on a topic when received", {"topic": S}, ["topic"]),
    tool("get_node_parameters", "Parameters of a node", {"node": S}, ["node"]),
    tool("get_node_logs", "Messages a node logged to /rosout during the recording", {"node": S,
         "min_level": {"type": "string", "enum": ["DEBUG", "INFO", "WARN", "ERROR"]}}, ["node"]),
    tool("submit_diagnosis", "Submit the final diagnosis. Call exactly once, when finished.", ANSWER, ["root_causes", "unexplained"])]
SPEC = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}

SYSTEM = """You diagnose faults in a ROS 2 system from a saved recording. Find the root cause of the failure, if there is one.

Fault types:
- qos_mismatch: a publisher and subscriber on one topic have incompatible QoS. Locate it at the side that departs from the manifest.
- wrong_remap: a node or topic runs under a name other than the intended one.
- dead_node: an intended node is not running or not responding.
- slow_publisher: a node publishes below the minimum rate for a reason of its own, not because its input is slow.
- stale_tf: a moving frame's transform is older than its maximum age.

A violation is a measurement outside a manifest limit. A violation caused by another fault is a symptom, not a root cause.
If there are no violations, there is no fault: submit empty lists.
The measurements are reliable. Use the read-only tools if you need more evidence. Finish by calling submit_diagnosis."""

def check(v, s, path="args"):
    """Tiny JSON-schema check: type, required, enum, unknown keys."""
    t = s.get("type")
    if t == "object":
        if not isinstance(v, dict): return [f"{path}: not an object"]
        e = [f"{path}: missing {k}" for k in s.get("required", []) if k not in v]
        for k, x in v.items():
            e += check(x, s["properties"][k], f"{path}.{k}") if k in s["properties"] else [f"{path}: unknown key {k}"]
        return e
    if t == "array":
        if not isinstance(v, list): return [f"{path}: not an array"]
        return [m for i, x in enumerate(v) for m in check(x, s["items"], f"{path}[{i}]")]
    if not isinstance(v, str): return [f"{path}: not a string"]
    if "enum" in s and v not in s["enum"]: return [f"{path}: {v!r} not allowed"]
    return []

def run_tool(c, name, a):
    if "topic" in a:
        t = a["topic"]
        if t not in TOPICS: return f"error: unknown topic {t}", True
        if name == "get_topic_endpoints":
            line = next(l for l in MANIFEST.splitlines() if l.startswith(f"  {t}:"))
            pubs = line.split("publishers: [")[1].split("]")[0]; subs = line.split("subscribers: [")[1].split("]")[0]
            sub_rel = pub_rel = "best_effort" if t == "/camera/image" else "reliable"
            if t == "/joint_states": sub_rel = "best_effort"
            if t == "/camera/image" and "INCOMPATIBLE" in c["qos"]: sub_rel = "reliable"
            return json.dumps({"publishers": pubs, "publisher_qos": f"{pub_rel}, volatile", "subscribers": subs, "subscriber_qos": f"{sub_rel}, volatile"}), False
        if t == "/tf": return "error: /tf has no single header stamp; see the frame ages", False
        if c["rates"][t] == 0: return "no messages received during the window", False
        return f"median {c['stamps'].get(t, 0.02):.2f} s, max {c['stamps'].get(t, 0.02) + 0.03:.2f} s", False
    n = a["node"]
    if n not in NODES: return f"error: unknown node {n}", True
    if name == "get_node_logs": return c["logs"].get(n, "no messages"), False
    return json.dumps({"use_sim_time": False, **c["params"].get(n, {"frame_rate": 30.0} if n == "/camera_driver" else {})}), False

def loop(model, cname, seed, think, ctx):
    c = CASES[cname]
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content":
        f"The operator reports: \"the arm is not behaving as expected\".\n\nManifest:\n{MANIFEST}\nMeasurements:\n{measurements(c)}"}]
    r = dict(kind="loop", model=model, case=cname, seed=seed, think=think, ctx=ctx, turns=0, calls=0, invalid=[], bad_name=0,
             repeats=0, empty=0, truncated=0, http=[], end="turn_cap", answer=None, correct=False, out_tokens=0, max_prompt=0)
    seen, ev_ns, t0, nudged = set(), 0, time.time(), False
    for _ in range(MAX_TURNS):
        r["turns"] += 1
        try:
            d = post("chat", dict(model=model, messages=msgs, tools=TOOLS, stream=False, think=think, keep_alive="10m",
                                  options=dict(num_ctx=ctx, seed=seed + r["turns"] * 100, num_predict=MAX_PREDICT, **EXTRA)))
        except urllib.error.HTTPError as e:
            r["http"].append(f"{e.code} {e.read().decode()[:200]}"); r["end"] = "http_error"; break
        except Exception as e:
            r["http"].append(repr(e)); r["end"] = "http_error"; break
        r["out_tokens"] += d.get("eval_count", 0); ev_ns += d.get("eval_duration", 0)
        r["max_prompt"] = max(r["max_prompt"], d.get("prompt_eval_count", 0))
        r["truncated"] += d.get("done_reason") == "length"
        m = d["message"]; msgs.append(m); calls = m.get("tool_calls") or []
        if not calls:
            r["empty"] += not m.get("content", "").strip()
            if nudged: r["end"] = "no_submit"; break
            nudged = True; r["nudged"] = True
            msgs.append({"role": "user", "content": "Call submit_diagnosis to finish, or another tool if you need more evidence."}); continue
        for tc in calls:
            f = tc["function"]; name, a = f["name"], f["arguments"]; r["calls"] += 1
            errs = check(a, SPEC[name]) if name in SPEC else [f"unknown tool {name}"]
            if errs: r["invalid"].append({"call": f, "errors": errs}); out = "error: " + "; ".join(errs)
            elif name == "submit_diagnosis":
                r["answer"], r["end"] = a, "submitted"; out = "ok"
            else:
                key = json.dumps([name, a], sort_keys=True); r["repeats"] += key in seen; seen.add(key)
                out, bad = run_tool(c, name, a); r["bad_name"] += bad
            msgs.append({"role": "tool", "tool_name": name, "content": out})
        if r["answer"] is not None: break
    if r["answer"] is not None:
        got = {(x["fault_type"], x["location"]) for x in r["answer"]["root_causes"]}
        r["correct"] = got == ({c["truth"]} if c["truth"] else set())
    r["secs"] = round(time.time() - t0, 1); r["tok_s"] = round(r["out_tokens"] / (ev_ns / 1e9), 1) if ev_ns else None
    os.makedirs(f"{HERE}/transcripts", exist_ok=True)
    with open(f"{HERE}/transcripts/{model.replace(':', '_')}-{cname}-s{seed}-{'think' if think else 'nothink'}{'-opt' if EXTRA else ''}.json", "w") as fh:
        json.dump(msgs, fh, indent=1)
    return r

def save(r):
    r["ollama"] = "0.30.11"
    if EXTRA: r["opt"] = EXTRA
    with open(f"{HERE}/results.jsonl", "a") as f: f.write(json.dumps(r) + "\n")
    print(json.dumps({k: v for k, v in r.items() if k not in ("answer", "invalid")}), flush=True)

def split(model):
    p = ps(model); return dict(size=p.get("size"), vram=p.get("size_vram"), ctx_loaded=p.get("context_length"),
                               gpu_pct=round(100 * p["size_vram"] / p["size"], 1) if p.get("size") else None)

def main():
    p = argparse.ArgumentParser(); p.add_argument("mode"); p.add_argument("model"); p.add_argument("arg", nargs="?", type=int)
    p.add_argument("--think", default="on"); p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    p.add_argument("--ctx", type=int, default=16384); p.add_argument("--opt", default="{}"); a = p.parse_args(); think = a.think == "on"; EXTRA.update(json.loads(a.opt))
    if a.mode == "loop":
        unload(a.model); v = Vram(); v.start()
        for s in a.seeds:
            for c in CASES: save(loop(a.model, c, s, think, a.ctx))
        v.stop = True; save(dict(kind="vram", model=a.model, ctx=a.ctx, think=think, peak_mib=v.peak, **split(a.model))); unload(a.model)
    elif a.mode == "ctx":
        for n in [8192, 16384, 24576, 32768, 40960, 49152, 65536, 98304, 131072, 262144]:
            unload(a.model); v = Vram(); v.start()
            try:
                d = post("generate", dict(model=a.model, prompt="Count from 1 to 60.", stream=False, think=False, options=dict(num_ctx=n, num_predict=200)))
                s = split(a.model); v.stop = True
                save(dict(kind="ctx", model=a.model, ctx=n, peak_mib=v.peak, tok_s=round(d["eval_count"] / (d["eval_duration"] / 1e9), 1), **s))
                if s["gpu_pct"] and s["gpu_pct"] < 85: break
            except Exception as e:
                v.stop = True; save(dict(kind="ctx", model=a.model, ctx=n, error=(e.read().decode()[:200] if hasattr(e, "read") else repr(e)))); break
        unload(a.model)
    elif a.mode == "fill":
        unload(a.model); v = Vram(); v.start(); n = a.arg
        text = "".join(f"{i}: /joint_states stamp age 0.02 s\n" for i in range(int(n * 0.85 / 16)))
        d = post("chat", dict(model=a.model, messages=[{"role": "user", "content": text + "\nCount from 1 to 60."}], stream=False, think=False, options=dict(num_ctx=n, num_predict=200)))
        v.stop = True; save(dict(kind="fill", model=a.model, ctx=n, prompt=d["prompt_eval_count"], prompt_tok_s=round(d["prompt_eval_count"] / (d["prompt_eval_duration"] / 1e9)),
                                 tok_s=round(d["eval_count"] / (d["eval_duration"] / 1e9), 1), peak_mib=v.peak, **split(a.model))); unload(a.model)
    elif a.mode == "schema":
        c = CASES["B1_qos"]; schema = {"type": "object", "properties": ANSWER, "required": ["root_causes", "unexplained"]}
        for with_tools in (False, True):
            b = dict(model=a.model, stream=False, think=think, format=schema, options=dict(num_ctx=a.ctx, seed=1, num_predict=MAX_PREDICT, **EXTRA), messages=[
                {"role": "system", "content": SYSTEM.replace("Finish by calling submit_diagnosis.", "Reply with the final diagnosis as JSON.")},
                {"role": "user", "content": f"Manifest:\n{MANIFEST}\nMeasurements:\n{measurements(c)}"}])
            if with_tools: b["tools"] = TOOLS[:-1]
            r = dict(kind="schema", model=a.model, think=think, with_tools=with_tools)
            try:
                d = post("chat", b); m = d["message"]; r["done"] = d.get("done_reason"); r["out_tokens"] = d.get("eval_count"); r["thinking"] = (m.get("thinking") or "")[-400:]; r["tool_calls"] = len(m.get("tool_calls") or []); r["content"] = m["content"][:600]
                try: r["errors"] = check(json.loads(m["content"]), schema)
                except ValueError as e: r["errors"] = [str(e)]
            except urllib.error.HTTPError as e: r["errors"] = [e.read().decode()[:200]]
            save(r)
        unload(a.model)
main()
