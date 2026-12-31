"""
Measures what it costs to probe every topic of the MoveIt demo. Needs both images; see README.md.

It compares no recorder, one that listens only to the manifest's topics and the normal one. Each
gets its own demo, and records it several times. CPU is in percent of one core.
"""
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
MODES = ('none', 'manifest', 'all')
RUNS = 3
WINDOW_S = 10
STARTUP_S = 15

# Runs beside ROS, in the tool's container.
RECORDER = '''
import json, resource, sys, time
from fault_diagnosis import probe, recorder
from fault_diagnosis.files import read_input
from fault_diagnosis.manifest import parse_manifest
from pathlib import Path
mode, window = sys.argv[1], float(sys.argv[2])
if mode == "manifest":
    wanted = {*parse_manifest(read_input(Path("/work/manifest.yaml")))["topics"],
              "/tf", "/tf_static", "/rosout"}
    subscribe = probe.Probe._subscribe
    def only_wanted(self, topic, *rest):
        if topic in wanted:
            subscribe(self, topic, *rest)
    probe.Probe._subscribe = only_wanted
start = time.monotonic()
recording = recorder.record(window, {}, lambda: None)
wall = time.monotonic() - start
used = resource.getrusage(resource.RUSAGE_SELF)
heard = {t: v["messages"] for t, v in recording["topics"].items() if not v["problem"]}
publishers = [e["topic"] for e in recording["endpoints"] if e["kind"] == "publisher"]
missed = 0
for topic, messages in heard.items():
    numbers = [m[2] for m in messages if m[2] is not None]
    if publishers.count(topic) == 1 and numbers:
        missed += numbers[-1] - numbers[0] + 1 - len(numbers)
print(json.dumps({
    "topics": len(heard),
    "unheard": sorted(t for t, v in recording["topics"].items() if v["problem"]),
    "messages_per_s": sum(map(len, heard.values())) / (window + 2),
    "missed": missed,
    "stopped": recording["probe_stopped"],
    "joint_states_hz": len(heard["/joint_states"]) / (window + 2),
    "recorder_cpu": 100 * (used.ru_utime + used.ru_stime) / wall,
    "recorder_mb": used.ru_maxrss / 1024,
    "recording_mb": len(json.dumps(recording)) / 1e6,
}))
'''

CPU_TICKS = "cat /proc/[0-9]*/stat | awk '{s += $14 + $15} END {print s}'"


def main():
    names = {mode: f'moveit-probe-{mode}' for mode in MODES}
    try:
        for name in names.values():
            _docker('run', '-d', '--init', '--name', name, '--cpus', '2', '--memory', '2g',
                    '--network', 'none', '--ipc', 'shareable', 'moveit-demo')
        time.sleep(STARTUP_S)
        with ThreadPoolExecutor() as pool:
            results = dict(zip(MODES, pool.map(_measure, MODES, names.values())))
    finally:
        for name in names.values():
            subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    json.dump(results, sys.stdout, indent=2)
    print()
    for mode, runs in results.items():
        numbers = {key: round(mean(run[key] for run in runs), 2)
                   for key, value in runs[0].items() if isinstance(value, (int, float))}
        print(mode, numbers, file=sys.stderr)


def _measure(mode, target):
    return [_run(mode, target) for _ in range(RUNS)]


def _run(mode, target):
    before, start = _ticks(target), time.monotonic()
    measured = {}
    if mode == 'none':
        time.sleep(WINDOW_S)
    else:
        measured = json.loads(_docker(
            'run', '--rm', '-i', '--init', '--network', f'container:{target}',
            '--ipc', f'container:{target}', '--entrypoint', '/ros_entrypoint.sh',
            '-v', f'{HERE / "manifest.yaml"}:/work/manifest.yaml:ro',
            'fault-diagnosis-moveit', 'python3', '-', mode, str(WINDOW_S), stdin=RECORDER))
    # 100 ticks are one second, so ticks per second are percent of one core.
    demo_cpu = (_ticks(target) - before) / (time.monotonic() - start)
    return {'demo_cpu': demo_cpu, **measured}


def _ticks(target):
    return int(_docker('exec', target, 'bash', '-c', CPU_TICKS))


def _docker(*arguments, stdin=None):
    return subprocess.run(['docker', *arguments], input=stdin, stdout=subprocess.PIPE,
                          check=True, text=True).stdout


if __name__ == '__main__':
    main()
