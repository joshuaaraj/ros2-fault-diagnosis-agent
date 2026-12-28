"""PROTOTYPE, throwaway. Invented reports in the proposed JSON shape. All numbers are made up.

CONTAINS BENCHMARK ANSWERS: no diagnoser may read this file.
"""
import copy

ARM = ["panda_link%d" % i for i in range(1, 8)] + ["panda_leftfinger", "panda_rightfinger"]
ARM_IDS = ["M%d" % i for i in range(16, 25)]
RSP, CAM, DET, PLAN, CTRL = ("/robot_state_publisher", "/camera_driver", "/object_detector",
                             "/grasp_planner", "/arm_controller")


def rate(hz, minimum, node, topic, received=None):
    sent = round(hz * 15)
    return dict(check="rate", topic=topic, node=node, status="pass" if hz >= minimum else "violation",
                measured=dict(rate_hz=hz, sent=sent, received=sent if received is None else received),
                limit=dict(min_rate_hz=minimum), manifest_entry="topics.%s.min_rate_hz" % topic)


def frame(child, parent, node, worst, share, limit=0.5):
    return dict(check="frame_age", frame=child, parent=parent, node=node,
                status="violation" if share > .10 else "pass",
                measured=dict(worst_age_s=worst, share_over_limit=share),
                limit=dict(max_age_s=limit, max_share=.10), manifest_entry="frames.%s.max_age_s" % child)


def healthy():
    ms = [dict(check="node", node=n, status="pass", measured=dict(present=True, wrong_names=[]),
               manifest_entry="nodes") for n in (CAM, DET, PLAN, CTRL, RSP)]
    for t, p, s in [("/camera/image", CAM, DET), ("/detections", DET, PLAN), ("/grasp_pose", PLAN, CTRL),
                    ("/joint_states", CTRL, RSP), ("/tf", RSP, PLAN)]:
        ms.append(dict(check="qos", topic=t, node=p, subscriber=s, status="pass",
                       measured=dict(compatible=True), manifest_entry=None))
    ms += [rate(30.0, 25, CAM, "/camera/image", 449), rate(30.0, 20, DET, "/detections"),
           rate(29.9, 20, PLAN, "/grasp_pose"), rate(50.0, 40, CTRL, "/joint_states")]
    ms.append(frame("object", "camera_optical_frame", DET, .09, 0))
    ms += [frame(f, "panda_link%d" % i if i < 7 else "panda_hand", RSP, .08, 0) for i, f in enumerate(ARM)]
    ms.append(dict(check="frame_exists", frame="camera_optical_frame", parent="panda_link0", node=RSP,
                   status="pass", measured=dict(arrived=True), manifest_entry="frames.camera_optical_frame"))
    return [dict(id="M%d" % (i + 1), **m) for i, m in enumerate(ms)]


def put(ms, mid, new):
    ms[int(mid[1:]) - 1] = dict(id=mid, **new)


def cause(fault, node, status, explains, evidence, reason, **where):
    return dict(fault_type=fault, node=node, topic=where.get("topic"), frame=where.get("frame"),
                status=status, confirmed_by=where.get("confirmed_by", []), explains=explains,
                evidence=evidence, reason=reason, would_confirm=where.get("would_confirm"))


def answer(causes=(), unexplained=(), dismissed=(), note=None, why=None):
    c, u = bool(causes), bool(unexplained)
    return dict(outcome={(0, 0): "no_fault_found", (1, 0): "diagnosed", (1, 1): "partly_diagnosed",
                         (0, 1): "i_dont_know"}[(c, u)],
                root_causes=[dict(id="R%d" % (i + 1), **x) for i, x in enumerate(causes)],
                unexplained=list(unexplained), unexplained_reason=why, dismissed=list(dismissed), note=note)


def dis(ids, because, reason):
    return dict(explains=ids, because_of=because, reason=reason)


def llm(turns, calls, wall, stop="submitted", tin=9120, tout=640):
    return dict(model="qwen3.5:9b", build="sha256:6488c96fa5fa", seed=1041,
                settings=dict(temperature="shipped", presence_penalty=0, thinking=False, context=32768),
                turns=turns, tool_calls=calls, tokens=dict(input=tin, output=tout), wall_s=wall,
                stop_reason=stop, transcript="transcript.jsonl")


def ev(i, tool, arg, result):
    return dict(id="E%d" % i, tool=tool, args=arg, result=result)


def topic(hz, gap, stamp, pubs, subs):
    return dict(rate_hz=hz, longest_gap_s=gap, header_stamp_age_s=stamp, publishers=pubs, subscribers=subs)


def report(rid, ms, rules, final=None, model=None, evidence=(), obs=(), manifest=True, fallback=None):
    final = copy.deepcopy(final if final is not None else rules)
    final["dismissed"] = final["dismissed"] if final is rules or not model or fallback else []
    return dict(
        schema_version=1, id=rid, variant="hybrid",
        recording=dict(id="rec-" + rid[5:], path="recordings/rec-%s" % rid[5:], sha256="9f2c…", window_s=15.0,
                       ros_distro="jazzy", rmw="rmw_fastrtps_cpp"),
        manifest=dict(path="pipeline.yaml", sha256="41ab…") if manifest else None,
        outcome=final["outcome"], checks_incomplete=any(m["status"] == "not_run" for m in ms),
        answer=dict(source="rules" if fallback or not model else "llm", fallback=fallback, **final),
        rules_answer=rules, measurements=ms, evidence=list(evidence), observations=list(obs), llm=model)


CASES = []


def case(key, title, watch, rep):
    CASES.append(dict(key=key, title=title, watch=watch, report=rep))


# 1. easy: slow camera ---------------------------------------------------------------------------------
ms = healthy()
put(ms, "M11", rate(10.0, 25, CAM, "/camera/image", 148))
put(ms, "M12", rate(10.0, 20, DET, "/detections"))
put(ms, "M13", rate(9.9, 20, PLAN, "/grasp_pose"))
r = answer([cause("slow_publisher", CAM, "confirmed", ["M11", "M12", "M13"], ["M11"],
                  "Furthest upstream violation.", topic="/camera/image", confirmed_by=["M11"])],
           dismissed=[dis(["M12"], "M11", "downstream of /camera/image"),
                      dis(["M13"], "M11", "downstream of /camera/image")])
f = answer([cause("slow_publisher", CAM, "confirmed", ["M11", "M12", "M13"], ["M11", "E1", "E2"],
                  "The camera's frame_rate parameter is 10, and the two topics after it run at the same rate.",
                  topic="/camera/image", confirmed_by=["M11"])])
case("easy", "Easy: slow camera", "Rules and LLM agree. Three violations, one cause.",
     report("diag-20270114-101502", ms, r, f, llm(3, 2, 14.2), [
         ev(1, "get_topic", dict(topic="/camera/image"), topic(10.0, .11, .01, [CAM], [DET])),
         ev(2, "get_parameters", dict(node=CAM), dict(frame_rate=10.0, width=320, height=240, use_sim_time=False)),
     ]))

# 2. hard: joint states stamped late --------------------------------------------------------------------
ms = healthy()
put(ms, "M13", rate(0.0, 20, PLAN, "/grasp_pose"))
for i, fr in zip(ARM_IDS, ARM):
    put(ms, i, frame(fr, ms[int(i[1:]) - 1]["parent"], RSP, 2.07, 1.0))
r = answer([cause("stale_tf", RSP, "confirmed", ARM_IDS + ["M13"], ARM_IDS,
                  "Its input /joint_states meets its minimum rate, so the delay starts here.",
                  frame="panda_link1", confirmed_by=ARM_IDS)],
           dismissed=[dis(["M13"], "M16", "/grasp_planner reads /tf")])
f = answer([cause("stale_tf", CTRL, "suspected", ARM_IDS + ["M13"], ["M14", "E1", "E2"],
                  "/joint_states arrives on time but its stamps are already 2 s old, and "
                  "/robot_state_publisher copies those stamps into /tf.", topic="/joint_states")])
case("hard", "Hard: LLM overrules the rules",
     "The rules' wrong answer is 'confirmed' and the LLM's right one is only 'suspected'. Does the wording survive that?",
     report("diag-20270114-104410", ms, r, f, llm(5, 4, 31.8, tin=16240, tout=1105), [
         ev(1, "get_frame", dict(child="panda_link1"),
            dict(parent="panda_link0", publisher=RSP, age_s=2.03, update_interval_s=.06)),
         ev(2, "get_topic", dict(topic="/joint_states"), topic(50.0, .03, 2.02, [CTRL], [RSP])),
         ev(3, "get_logs", dict(node=PLAN), dict(entries=[dict(level="WARN", count=15, text="transform is 2.0 s old")])),
         ev(4, "get_node", dict(node=RSP), dict(publishes=["/tf", "/tf_static", "/robot_description"],
                                                subscribes=["/joint_states"], answered_parameter_calls=True)),
     ]))

# 3. healthy ---------------------------------------------------------------------------------------------
case("healthy", "Healthy run", "The LLM was never called. How much should a clean report say?",
     report("diag-20270114-110233", healthy(), answer(),
            obs=["Node /image_viewer is running but isn't in the manifest.",
                 "Topic /debug/overlay is live but isn't in the manifest."]))

# 4. I don't know ----------------------------------------------------------------------------------------
ms = healthy()
put(ms, "M13", rate(14.8, 20, PLAN, "/grasp_pose"))
put(ms, "M14", rate(1.0, 40, CTRL, "/joint_states"))
for i, fr in zip(ARM_IDS, ARM):
    put(ms, i, frame(fr, ms[int(i[1:]) - 1]["parent"], RSP, 1.06, .53))
loop = ["M13", "M14"] + ARM_IDS
note = ("These violations form a closed loop (/joint_states → /tf → /grasp_pose → /joint_states) and nothing "
        "upstream of it is failing, so the rules can't tell where it starts.")
case("idk", "I don't know",
     "The Final layout uses the new unexplained_reason field; A to C were drawn before it existed.",
     report("diag-20270114-113157", ms, answer(unexplained=loop, note=note),
            answer(unexplained=loop, why="Everything in the loop is slow or stale, and I found nothing that shows "
                                         "whether /arm_controller is slow by itself or because of its input."),
            llm(6, 4, 38.5, tin=18310, tout=870), [
         ev(1, "get_topic", dict(topic="/joint_states"), topic(1.0, 1.01, .01, [CTRL], [RSP])),
         ev(2, "get_topic", dict(topic="/grasp_pose"), topic(14.8, .55, .02, [PLAN], [CTRL])),
         ev(3, "get_frame", dict(child="panda_link1"),
            dict(parent="panda_link0", publisher=RSP, age_s=.54, update_interval_s=1.0)),
         ev(4, "get_node", dict(node=CTRL), dict(publishes=["/joint_states", "/cycle_count"],
                                                 subscribes=["/grasp_pose"], answered_parameter_calls=True)),
     ]))

# 5. fallback --------------------------------------------------------------------------------------------
ms = healthy()
put(ms, "M11", rate(15.0, 25, CAM, "/camera/image", 224))
put(ms, "M12", rate(5.0, 20, DET, "/detections"))
put(ms, "M13", rate(5.0, 20, PLAN, "/grasp_pose"))
r = answer([cause("slow_publisher", CAM, "confirmed", ["M11", "M12", "M13"], ["M11"],
                  "Furthest upstream violation.", topic="/camera/image", confirmed_by=["M11"])],
           dismissed=[dis(["M12"], "M11", "downstream of /camera/image"),
                      dis(["M13"], "M11", "downstream of /camera/image")])
case("fallback", "LLM failed, rules' answer used",
     "The rules miss a second fault here. Is it obvious that no LLM reviewed this answer?",
     report("diag-20270114-120518", ms, r, None, llm(12, 17, 92.4, "turn_limit", 24800, 3010), [
         ev(1, "get_topic", dict(topic="/detections"), topic(5.0, .22, .07, [DET], [PLAN]))],
            fallback="turn_limit"))

# 6. nothing received ------------------------------------------------------------------------------------
ms = healthy()
for m in ms:
    if m["check"] != "qos":
        m.update(status="not_run", measured=None, not_run_reason="no_node_names" if m["check"] == "node" else "nothing_received")
case("noipc", "Tool received nothing",
     "The settled outcome is 'no fault found, but checks incomplete'. Does any layout make that sound like good news?",
     report("diag-20270114-121140", ms, answer(),
            obs=["Publishers are listed, but no message arrived on any topic. Check that this container shares "
                 "IPC with the target (docker run --ipc=...)."]))

# 7. no manifest -----------------------------------------------------------------------------------------
base = healthy()
ms = [m for m in base if m["id"] in ("M7", "M8", "M9", "M10")] + base[15:24]
for m in ms:
    if m["check"] == "frame_age":
        m.update(limit=dict(max_age_s=1.0, max_share=.10, default=True), manifest_entry=None)
ms.append(dict(check="orphan_pair", node=DET, topic="/camera/image_raw", status="suspected",
               measured=dict(publisher_only="/camera/image", subscriber_only="/camera/image_raw",
                             type="sensor_msgs/msg/Image"), manifest_entry=None))
ms = [dict(m, id="M%d" % (i + 1)) for i, m in enumerate(ms)]
o = ms[-1]["id"]
settle = "topics./camera/image.subscribers"
r = answer([cause("wrong_remap", DET, "suspected", [o], [o], "An unmatched publisher and subscriber share a type.",
                  topic="/camera/image_raw", would_confirm=settle)])
f = answer([cause("wrong_remap", DET, "suspected", [o], [o, "E1"],
                  "The detector waits on /camera/image_raw, which nobody publishes, while /camera/image has no subscriber.",
                  topic="/camera/image_raw", would_confirm=settle)])
case("nomanifest", "No manifest", "Everything is a suspicion. Is the way to settle it clear?",
     report("diag-20270114-123306", ms, r, f, llm(3, 1, 12.9, tin=6200, tout=410), [
         ev(1, "get_node", dict(node=DET), dict(publishes=["/detections", "/tf"], subscribes=["/camera/image_raw"],
                                                answered_parameter_calls=True))],
            obs=["No manifest was given, so topic rates and expected nodes were not checked."], manifest=False))
