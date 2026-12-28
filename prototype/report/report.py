#!/usr/bin/env python3
"""PROTOTYPE, throwaway (issue #13): what should the diagnosis report look like?

DECIDED: the Final layout. It is A (verdict first) with the changes agreed on 2026-12-28. A, B and C are the
three originals, kept for the record:  A verdict first,  B measured/explained split,  C cause tree + diff.

  python3 report.py                 flip through in the terminal (arrow keys, j = JSON, q = quit)
  python3 report.py hard Final      print one report
  python3 report.py hard json       print the JSON it was rendered from
  python3 report.py --html          write report.html, the same thing in a browser
"""
import html
import json
import re
import sys
import textwrap

from cases import CASES

W = 92
RED, GRN, YEL, CYN, DIM, B = "31", "32", "33", "36", "2", "1"
FAULT = dict(slow_publisher="Slow publisher", stale_tf="Stale TF", dead_node="Dead node",
             wrong_remap="Wrong remap", qos_mismatch="QoS mismatch")
NOT_RUN = dict(nothing_received="no message arrived on any topic", no_node_names="node names aren't visible")
STOP = dict(turn_limit="hit its 12-turn limit")


def s(t, *codes):
    return "\033[%sm%s\033[0m" % (";".join(codes), t) if codes else t


def para(text, ind=0, *codes, first=None):
    pad = " " * ind
    lines = textwrap.wrap(text, W, initial_indent=first if first is not None else pad, subsequent_indent=pad,
                          break_long_words=False, break_on_hyphens=False)
    return [s(x, *codes) for x in lines]


# ---- turning JSON into words ----------------------------------------------------------------------------
def ids(xs):
    n = [int(x[1:]) for x in xs]
    if len(n) > 2 and n == list(range(n[0], n[-1] + 1)):
        return "%s–%s" % (xs[0], xs[-1])
    return ", ".join(xs)


def groups(rep, wanted):
    """Frames from one publisher that fail the same way become one line."""
    out = []
    for m in rep["measurements"]:
        if m["id"] not in wanted:
            continue
        key = (m["check"], m["node"], json.dumps(m["measured"])) if m["check"] == "frame_age" else m["id"]
        if out and out[-1][0] == key:
            out[-1][1].append(m)
        else:
            out.append((key, [m]))
    return [g for _, g in out]


def subject(g):
    m = g[0]
    if len(g) > 1:
        return "%d frames, %s to %s" % (len(g), m["frame"], g[-1]["frame"])
    if m["check"] == "orphan_pair":
        return "/camera/image, /camera/image_raw"
    return m.get("frame") or m.get("topic") or m["node"]


def value(m):
    v = m["measured"]
    if m["check"] == "rate":
        return "%.1f Hz" % v["rate_hz"] if v["rate_hz"] else "silent (0 Hz)"
    if m["check"] == "frame_age":
        return "up to %.1f s old" % v["worst_age_s"]
    return "one has no subscriber, the other no publisher"


def limit(m):
    if m["check"] == "rate":
        return "min %g Hz" % m["limit"]["min_rate_hz"]
    if m["check"] == "frame_age":
        return "max %g s" % m["limit"]["max_age_s"]
    return "same type"


def detail(m):
    v = m["measured"]
    if m["check"] == "rate" and v["received"] != v["sent"]:
        n = v["sent"] - v["received"]
        return "corrected for %d message%s our probe missed" % (n, "" if n == 1 else "s")
    if m["check"] == "frame_age":
        return "over the limit for %d%% of the window" % round(v["share_over_limit"] * 100)
    return ""


def evidence(rep, i):
    if i[0] == "M":
        m = next(m for m in rep["measurements"] if m["id"] == i)
        return "%s: %s (%s)" % (subject([m]), value(m), ", ".join(filter(None, [limit(m), detail(m)])))
    e = next(e for e in rep["evidence"] if e["id"] == i)
    r, arg = e["result"], next(iter(e["args"].values()))
    if e["tool"] == "get_topic":
        return "%s: %.1f Hz, longest gap %.2f s, header stamps %.2f s old" % (
            arg, r["rate_hz"], r["longest_gap_s"], r["header_stamp_age_s"])
    if e["tool"] == "get_frame":
        return "frame %s: from %s, %.2f s old, updated every %.2f s" % (
            arg, r["publisher"], r["age_s"], r["update_interval_s"])
    if e["tool"] == "get_parameters":
        return "%s parameters: %s" % (arg, ", ".join("%s=%s" % x for x in r.items()))
    if e["tool"] == "get_logs":
        return "%s log: %s" % (arg, "; ".join('"%s" ×%d' % (x["text"], x["count"]) for x in r["entries"]))
    return "%s: publishes %s; subscribes to %s; %s" % (
        arg, ", ".join(r["publishes"]), ", ".join(r["subscribes"]),
        "responds to calls" if r["answered_parameter_calls"] else "does NOT respond to calls")


def where(c):
    return c["node"] + (" on " + c["topic"] if c["topic"] else "")


def cause_name(c):
    return "%s: %s" % (FAULT[c["fault_type"]], where(c))


def bad(rep):
    return [m["id"] for m in rep["measurements"] if m["status"] in ("violation", "suspected")]


def counts(rep):
    st = [m["status"] for m in rep["measurements"]]
    out = []
    for k, w in (("violation", "failed"), ("suspected", "suspicious"), ("pass", "passed"), ("not_run", "not run")):
        if st.count(k):
            out.append("%d %s" % (st.count(k), w))
    return ", ".join(out)


def same(a, b):
    k = lambda x: [(c["fault_type"], c["node"], c["topic"]) for c in x["root_causes"]]
    return k(a) == k(b)


def relation(rep):
    """Who produced the answer, and how it relates to the rules' own."""
    a, r = rep["answer"], rep["rules_answer"]
    if a["fallback"]:
        return "fallback"
    if not rep["llm"]:
        return "not_called"
    return "agrees" if same(a, r) else "overruled"


def headline(rep):
    n = len(rep["answer"]["root_causes"])
    if rep["checks_incomplete"] and rep["outcome"] == "no_fault_found":
        st = [m["status"] for m in rep["measurements"]]
        return "No fault found, but checks incomplete: %d of %d didn't run" % (st.count("not_run"), len(st)), YEL
    return dict(no_fault_found=("No fault found", GRN), i_dont_know=("I don't know the root cause", YEL),
                diagnosed=("%d root cause%s found" % (n, "" if n == 1 else "s"), RED),
                partly_diagnosed=("Partly diagnosed", YEL))[rep["outcome"]]


def not_run(rep):
    out = {}
    for m in rep["measurements"]:
        if m["status"] == "not_run":
            out.setdefault(m["not_run_reason"], []).append(m)
    names = dict(node="node", rate="rate", frame_age="frame", frame_exists="frame")
    for why, g in out.items():
        kinds = {}
        for m in g:
            kinds[names[m["check"]]] = kinds.get(names[m["check"]], 0) + 1
        yield "%s checks: %s" % (" and ".join("%d %s" % (n, k) for k, n in kinds.items()), NOT_RUN[why]), g


def saved(rep):
    return "diagnoses/%s/report.json" % rep["id"]


# ---- A: verdict first ------------------------------------------------------------------------------------
def variant_a(rep):
    """Verdict first. Reads top-down as prose; evidence sits under the claim it supports."""
    a, rel, o = rep["answer"], relation(rep), []
    h, col = headline(rep)
    if a["root_causes"]:
        for c in a["root_causes"]:
            o += [s("ROOT CAUSE  ", B, col) + s(cause_name(c), B)]
            who = {"fallback": "the rules (the LLM %s)" % STOP.get(a["fallback"], ""), "agrees": "the LLM and the rules agree",
                   "overruled": "the LLM, overruling the rules"}[rel]
            o += ["  Blamed by   " + s(who, YEL if rel != "agrees" else GRN)]
            fault = ("confirmed: measured here, which doesn't prove it is the root cause"
                     if c["status"] == "confirmed" else "suspected: fits the evidence, but no check proves this fault here")
            o += ["  Fault       " + s(fault, GRN if c["status"] == "confirmed" else YEL)]
            if c["would_confirm"]:
                o += ["  To settle   add %s to a manifest" % c["would_confirm"]]
            o += ["", "  Because"]
            for i in c["evidence"]:
                if i in c["confirmed_by"][1:]:
                    continue
                o += para(evidence(rep, i) + "  [%s]" % i, 6, first="    • ")
            if a["source"] == "llm":
                o += [""] + para("LLM's reasoning, not checked: “%s”" % c["reason"], 4, CYN)
            sym = [i for i in c["explains"] if i not in c["confirmed_by"]]
            if sym and rep["manifest"]:
                o += ["", "  Should recover once this is fixed"]
                for g in groups(rep, sym):
                    m = g[0]
                    o += para(", ".join(filter(None, ["%s: %s, %s" % (subject(g), value(m), limit(m)), detail(m)]))
                              + "  [%s]" % ids([x["id"] for x in g]), 6, first="    • ")
            o += [""]
    else:
        o += [s(h.upper() if len(h) < 30 else h, B, col)]
        if rep["outcome"] == "no_fault_found" and not rep["checks_incomplete"]:
            o += ["  All %d checks passed over a %g s window." % (len(rep["measurements"]), rep["recording"]["window_s"])]
        o += [""]
    if rel == "overruled":
        c = rep["rules_answer"]["root_causes"][0]
        o += [s("The rules' answer, rejected by the LLM", B)] + para("%s. “%s”" % (cause_name(c), c["reason"]), 2) + [""]
    if a["unexplained"]:
        o += [s("What is wrong, but unexplained", B)]
        for g in groups(rep, a["unexplained"]):
            m = g[0]
            o += para(", ".join(filter(None, ["%s: %s, %s" % (subject(g), value(m), limit(m)), detail(m)]))
                      + "  [%s]" % ids([x["id"] for x in g]), 4, first="  • ")
        if rep["rules_answer"]["note"]:
            o += ["", s("Why the rules gave no cause", B)] + para(rep["rules_answer"]["note"], 2)
        if rel != "fallback" and rep["evidence"]:
            o += ["", s("What the LLM looked at before giving up", B)]
            for e in rep["evidence"]:
                o += para(evidence(rep, e["id"]) + "  [%s]" % e["id"], 4, first="  • ")
        o += [""]
    if rep["checks_incomplete"]:
        o += [s("Not run", B)] + ["  • " + t for t, _ in not_run(rep)] + [""]
    if rep["observations"]:
        o += [s("Notes, not faults" if rep["outcome"] == "no_fault_found" and not rep["checks_incomplete"] else "Notes", B)]
        for n in rep["observations"]:
            o += para(n, 4, first="  • ")
        o += [""]
    o += [s("Checks: %s.  Full report: %s" % (counts(rep), saved(rep)), DIM)]
    return o


# ---- B: measured / explained ----------------------------------------------------------------------------
def rule(t, note):
    return s("── %s " % t, B) + s("%s " % note, DIM) + s("─" * max(2, W - len(t) - len(note) - 5), DIM)


def variant_b(rep):
    """Two zones. MEASURED is a table of facts; EXPLANATION is a judgement that cites row IDs."""
    a, rel, o = rep["answer"], relation(rep), []
    h, col = headline(rep)
    o += [s(h, B, col) + s("   %s · %g s window · %s" % (rep["id"], rep["recording"]["window_s"],
                                                       "manifest " + rep["manifest"]["path"] if rep["manifest"] else "no manifest"), DIM), ""]
    o += [rule("MEASURED", "by the tool; the LLM can't change these")]
    rows = groups(rep, bad(rep))
    by = {}
    for c in a["root_causes"]:
        for i in c["explains"]:
            by[i] = c["id"]
    if rows:
        o += [s("  %-8s %-40s %-18s %-11s %s" % ("ID", "WHAT", "MEASURED", "LIMIT", "CAUSE"), DIM)]
        for g in rows:
            m = g[0]
            v = "unmatched" if m["check"] == "orphan_pair" else value(m)
            o += ["  %-8s %-40s " % (ids([x["id"] for x in g]), subject(g)) + s("%-18s" % v, RED) + " %-11s " % limit(m)
                  + (by.get(m["id"]) or s("?", YEL))]
            if detail(m):
                o += [s("  %-8s %s" % ("", detail(m)), DIM)]
    for t, g in not_run(rep):
        o += ["  %-8s " % ids([x["id"] for x in g][:1]) + s("not run  ", YEL) + t]
    ok = sum(m["status"] == "pass" for m in rep["measurements"])
    o += ["  " + s("%d other checks passed" % ok if rows or rep["checks_incomplete"] else "All %d checks passed" % ok, GRN)]
    for n in rep["observations"]:
        o += para(n, 9, DIM, first="  note   ")
    cited = [i for c in a["root_causes"] for i in c["evidence"] if i[0] == "E"]
    shown = cited or ([e["id"] for e in rep["evidence"]] if a["unexplained"] else [])
    if shown and a["source"] == "llm":
        o += ["", s("  Looked up by the LLM in the same recording", DIM)]
        for i in dict.fromkeys(shown):
            o += para(evidence(rep, i), 11, first="  %-8s " % i)
    o += [""]
    if rel == "not_called":
        o += [rule("EXPLANATION", "none needed; the LLM is only called when a check fails")]
        return o + ["", s("Saved to " + saved(rep), DIM)]
    o += [rule("EXPLANATION", {"fallback": "by the RULES ONLY; the LLM %s" % STOP.get(a["fallback"]),
                               "agrees": "by the LLM; the rules reached the same answer",
                               "overruled": "by the LLM; it OVERRULED the rules"}[rel] + "; may be wrong")]
    for c in a["root_causes"]:
        o += ["  %s  " % c["id"] + s(cause_name(c), B) + "  " +
              (s("fault confirmed by " + ids(c["confirmed_by"]), GRN) if c["status"] == "confirmed" else s("fault suspected", YEL))]
        o += para("“%s”" % c["reason"], 6) + ["      cites %s · explains %s" % (
            ", ".join(c["evidence"]) if len(c["evidence"]) < 5 else ids(c["evidence"]),
            ", ".join(ids([x["id"] for x in g]) for g in groups(rep, c["explains"])))]
        if c["would_confirm"]:
            o += ["      to settle it, add %s to a manifest" % c["would_confirm"]]
    if a["unexplained"]:
        o += ["  ?   " + s("No root cause named.", B) + " Unexplained: " +
              ", ".join(ids([x["id"] for x in g]) for g in groups(rep, a["unexplained"]))]
        if rep["rules_answer"]["note"]:
            o += para("Rules: “%s”" % rep["rules_answer"]["note"], 6)
    if rel == "overruled":
        c = rep["rules_answer"]["root_causes"][0]
        o += ["", "  Rules said  " + cause_name(c) + s("  fault confirmed by " + ids(c["confirmed_by"]), GRN)] + para("“%s”" % c["reason"], 14)
    o += ["", s("“Confirmed” means the fault was measured there. It doesn't prove it is the root cause.", DIM)] if a["root_causes"] else [""]
    return o + [s("Saved to " + saved(rep), DIM)]


# ---- C: cause tree and diff -----------------------------------------------------------------------------
def tree(rep, ans, mark, col):
    o = []
    for c in ans["root_causes"]:
        o += [s("%s %s  [%s]" % (mark, cause_name(c), c["status"]), *([B, col] if col else [B]))]
        gs = groups(rep, c["explains"])
        gs.sort(key=lambda g: g[0]["id"] not in c["confirmed_by"])
        for n, g in enumerate(gs):
            m = g[0]
            own = m["id"] in c["confirmed_by"] or m["status"] == "suspected"
            o += ["%s %s %s  " % (mark, "└─" if n == len(gs) - 1 else "├─", "✗ this fault" if own else "↳ symptom   ")
                  + "%s: %s, %s" % (subject(g), value(m), limit(m))]
    return o


def variant_c(rep):
    """Tree of effects under each cause, then the LLM's change to the rules' answer as a diff."""
    a, r, rel, o = rep["answer"], rep["rules_answer"], relation(rep), []
    h, col = headline(rep)
    o += [s(h, B, col), ""]
    if rel == "overruled":
        o += [s("The LLM changed the rules' answer", B), ""]
        o += [s(x, RED) for x in tree(rep, r, "-", None)[:1]] + para("rules: " + r["root_causes"][0]["reason"], 4, DIM) + [""]
        o += tree(rep, a, "+", GRN)
    else:
        o += tree(rep, a, " ", None)
        if a["unexplained"]:
            o += [s("  ? unknown cause", B, YEL)]
            gs = groups(rep, a["unexplained"])
            for n, g in enumerate(gs):
                o += ["  %s ✗ %s: %s, %s" % ("└─" if n == len(gs) - 1 else "├─", subject(g), value(g[0]), limit(g[0]))]
            if r["note"]:
                o += [""] + para("rules: " + r["note"], 2, DIM)
    if a["source"] == "llm":
        o += [""]
        for c in a["root_causes"]:
            o += para("LLM: " + c["reason"], 4, CYN, first="  ")
            for i in c["evidence"]:
                if i[0] == "E":
                    o += para(evidence(rep, i), 9, DIM, first="    %-4s " % i)
        if not a["root_causes"]:
            o += [s("  LLM: no root cause offered after %d look-ups" % rep["llm"]["tool_calls"], CYN)]
    if rep["checks_incomplete"]:
        o += [s("  ○ not run  ", YEL) + t for t, _ in not_run(rep)]
    for n in rep["observations"]:
        o += para(n, 4, DIM, first="  · ")
    o += ["", s({"agrees": "= rules and LLM agree", "overruled": "± LLM overruled the rules", "not_called": "LLM not called",
                 "fallback": "! LLM %s; this is the rules' answer, unreviewed" % STOP.get(a["fallback"])}[rel],
                YEL if rel in ("fallback", "overruled") else DIM) + s("  ·  %s  ·  %s" % (counts(rep), saved(rep)), DIM)]
    return o


# ---- Final: A, as decided --------------------------------------------------------------------------------
def fact(rep, g):
    """One line per group of like measurements. Confirmed/suspected is said of the measurement, not the cause."""
    m = g[0]
    tag = {"violation": ", confirmed", "suspected": ", suspected"}.get(m["status"], "")
    return para(", ".join(filter(None, ["%s: %s, %s" % (subject(g), value(m), limit(m)), detail(m)]))
                + "  [%s%s]" % (ids([x["id"] for x in g]), tag), 6, first="    • ")


def looked_up(rep, wanted):
    o = ["", "  Looked up by the LLM in the same recording"]
    for i in wanted:
        o += para("%s  [%s]" % (evidence(rep, i), i), 6, first="    • ")
    return o


def variant_final(rep):
    """Verdict first; the cause says who blamed it, and only measurements are called confirmed."""
    a, rel, o = rep["answer"], relation(rep), []
    h, col = headline(rep)
    if any(m.get("not_run_reason") == "nothing_received" for m in rep["measurements"]):
        h = "Couldn't check the system: no messages received"
    llm_said = a["source"] == "llm"
    for c in a["root_causes"]:
        o += [s("ROOT CAUSE  ", B, col) + s(cause_name(c), B)]
        who = {"fallback": "the rules only; the LLM %s" % STOP.get(a["fallback"], ""), "agrees": "the rules and the LLM",
               "overruled": "the LLM, overruling the rules"}[rel]
        o += ["  Blamed by   " + s(who, *([] if rel == "agrees" else [YEL]))]
        if c["would_confirm"]:
            o += ["  To settle   add %s to a manifest" % c["would_confirm"]]
        own = [i for i in c["evidence"] if i[0] == "M"]
        if own:
            o += ["", "  Measured"]
            for g in groups(rep, own):
                o += fact(rep, g)
        if llm_said:
            o += looked_up(rep, [i for i in c["evidence"] if i[0] == "E"])
        o += [""] + para("%s reasoning, not checked: “%s”" % ("LLM's" if llm_said else "Rules'", c["reason"]), 2, CYN)
        sym = [i for i in c["explains"] if i not in own]
        if sym:
            o += ["", "  Should recover once this is fixed"]
            for g in groups(rep, sym):
                o += fact(rep, g)
        o += [""]
    if not a["root_causes"]:
        o += [s(h, B, col)]
        if rep["outcome"] == "no_fault_found" and not rep["checks_incomplete"]:
            o += ["  All %d checks passed over a %g s window." % (len(rep["measurements"]), rep["recording"]["window_s"])]
        o += [""]
    if rel == "overruled":
        c = rep["rules_answer"]["root_causes"][0]
        o += [s("The rules' answer, rejected by the LLM", B)] + para("%s. “%s”" % (cause_name(c), c["reason"]), 2) + [""]
    if a["unexplained"]:
        o += [s("Wrong, but unexplained", B)]
        for g in groups(rep, a["unexplained"]):
            o += fact(rep, g)
        if llm_said:
            o += [""] + para("LLM's reasoning, not checked: “%s”" % a["unexplained_reason"], 2, CYN)
        if rep["rules_answer"]["note"]:
            o += [""] + para("Rules' reasoning: “%s”" % rep["rules_answer"]["note"], 2)
        if llm_said:
            o += looked_up(rep, [e["id"] for e in rep["evidence"]])
        o += [""]
    if rep["observations"]:
        o += [s("Notes", B)]
        for n in rep["observations"]:
            o += para(n, 6, first="    • ")
        o += [""]
    if rep["checks_incomplete"]:
        o += [s("Not run", B)] + ["    • " + t for t, _ in not_run(rep)] + [""]
    return o + [s("Checks: %s.  Full report: %s" % (counts(rep), saved(rep)), DIM)]


VARIANTS = [("Final", "As decided", variant_final), ("A", "Verdict first", variant_a), ("B", "Measured / explained", variant_b), ("C", "Cause tree + diff", variant_c)]


def text(rep, v):
    return "\n".join(["$ ros2-diagnose" + (" --manifest pipeline.yaml" if rep["manifest"] else ""), ""] + dict((k, f) for k, _, f in VARIANTS)[v](rep))


def as_json(rep):
    return json.dumps(rep, indent=2, ensure_ascii=False)


# ---- switchers -------------------------------------------------------------------------------------------
def tui():
    import termios
    import tty
    c = v = 0
    js = False
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        while True:
            rep = CASES[c]["report"]
            print("\033[2J\033[H" + s(" PROTOTYPE #13, invented data ", "7") + "  %d/%d %s" % (c + 1, len(CASES), CASES[c]["title"]))
            print(s("Watch for: " + CASES[c]["watch"], DIM) + "\n")
            print(as_json(rep) if js else text(rep, VARIANTS[v][0]))
            print("\n" + s("  ←  %s (%s)  →   ↑↓ case   j JSON   q quit  " % VARIANTS[v][:2], "7"))
            tty.setcbreak(fd)
            k = sys.stdin.read(1)
            if k == "\033":
                k += sys.stdin.read(2)
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            if k == "q":
                return
            js = not js if k == "j" else js
            v = (v + {"\033[C": 1, "\033[D": -1}.get(k, 0)) % len(VARIANTS)
            c = (c + {"\033[B": 1, "\033[A": -1}.get(k, 0)) % len(CASES)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def to_html(t):
    t = html.escape(t)
    return re.sub("\033\\[([\\d;]+)m(.*?)\033\\[0m", lambda m: '<span class="%s">%s</span>' % (
        " ".join("c" + x for x in m[1].split(";")), m[2]), t, flags=re.S)


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Diagnosis report prototype</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#16181d;color:#d7dae0;font:15px/1.5 system-ui,sans-serif;padding:20px 16px 96px}
main{max-width:900px;margin:auto}h1{font-size:18px;margin:0 0 2px}p{margin:0 0 14px;color:#a3a9b5}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px}button{font:inherit;color:inherit;background:#262a33;border:1px solid #3a404d;border-radius:6px;padding:5px 11px;cursor:pointer}
button[aria-pressed=true]{background:#d7dae0;color:#16181d}button:focus-visible{outline:2px solid #6cb6ff;outline-offset:2px}
#watch{color:#e5c07b}pre{margin:0;background:#0d0f12;border:1px solid #2b303a;border-radius:8px;padding:16px;overflow-x:auto;font:13px/1.5 ui-monospace,"DejaVu Sans Mono",Menlo,monospace}
.c31{color:#ff7b72}.c32{color:#7ee787}.c33{color:#e5c07b}.c36{color:#76d5e5}.c2{color:#8f96a3}.c1{font-weight:700}
#bar{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:8px;background:#f0c000;color:#16181d;border-radius:999px;padding:6px 8px;box-shadow:0 4px 18px #000a;white-space:nowrap}
#bar button{background:#16181d;color:#fff;border:0;border-radius:999px}#bar b{min-width:13em;text-align:center}
</style><main><h1>Diagnosis report prototype (issue #13)</h1><p>The decided layout, then the three originals it came from. All data is invented. Arrow keys: ← → layout, ↑ ↓ case.</p>
<nav id="cases"></nav><p id="watch"></p><pre id="out" tabindex="0"></pre></main>
<div id="bar"><button id="prev" aria-label="Previous layout">←</button><b id="name"></b><button id="next" aria-label="Next layout">→</button><button id="js">JSON</button></div>
<script>const D=__DATA__,V=__VARS__,$=i=>document.getElementById(i);const q=new URLSearchParams(location.search);
let v=Math.max(0,V.findIndex(x=>x[0]===q.get('variant'))),c=Math.max(0,D.findIndex(x=>x.key===q.get('case'))),j=false;
D.forEach((d,i)=>{const b=document.createElement('button');b.textContent=d.title;b.onclick=()=>{c=i;show()};$('cases').append(b)});
function show(){[...$('cases').children].forEach((b,i)=>b.setAttribute('aria-pressed',i===c));$('watch').textContent='Watch for: '+D[c].watch;
$('out').innerHTML=j?D[c].json:D[c].views[v];$('name').textContent=j?'JSON behind it':V[v][0]+' ('+V[v][1]+')';$('js').textContent=j?'Report':'JSON';
try{history.replaceState(null,'','?variant='+V[v][0]+'&case='+D[c].key)}catch(e){}}
const mv=n=>{j=false;v=(v+n+V.length)%V.length;show()},mc=n=>{c=(c+n+D.length)%D.length;show()};
$('prev').onclick=()=>mv(-1);$('next').onclick=()=>mv(1);$('js').onclick=()=>{j=!j;show()};
addEventListener('keydown',e=>{const f={ArrowLeft:()=>mv(-1),ArrowRight:()=>mv(1),ArrowUp:()=>mc(-1),ArrowDown:()=>mc(1)}[e.key];if(f){e.preventDefault();f()}});show()</script></html>"""


def write_html():
    data = [dict(key=c["key"], title=c["title"], watch=c["watch"], json=html.escape(as_json(c["report"])),
                 views=[to_html(text(c["report"], k)) for k, _, _ in VARIANTS]) for c in CASES]
    js = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")
    with open(__file__.rsplit("report.py", 1)[0] + "report.html", "w", encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__", js(data)).replace("__VARS__", js([x[:2] for x in VARIANTS])))
    print("wrote report.html")


if __name__ == "__main__":
    if sys.argv[1:] == ["--html"]:
        write_html()
    elif len(sys.argv) == 3:
        rep = next(c["report"] for c in CASES if c["key"] == sys.argv[1])
        out = as_json(rep) if sys.argv[2] == "json" else text(rep, sys.argv[2])
        print(out if sys.stdout.isatty() else re.sub("\033\\[[\\d;]*m", "", out))
    else:
        tui()
