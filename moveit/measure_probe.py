"""
Measures what it costs to probe every topic of the MoveIt demo. Needs both images; see README.md.

It compares no recorder, one that listens only to the manifest's topics and the normal one. CPU is
in percent of one core, and only counted during the window, when a recorder is listening.
"""
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

MANIFEST = Path(__file__).resolve().parent / 'manifest.yaml'
SETUPS = ('none', 'manifest', 'all')
WINDOW_S = 10
STARTUP_S = 15

# Runs beside ROS, in the tool's container. It says when the window opens, then prints its results.
RECORDER = '''
import json, resource, sys, threading, time
from pathlib import Path
from fault_diagnosis import dataflow, probe, recorder
from fault_diagnosis.files import read_input
from fault_diagnosis.manifest import parse_manifest

setup, window_s = sys.argv[1], float(sys.argv[2])
if setup == "manifest":
    # The tool has no such option, so patch it here to see what one would save.
    wanted = {*parse_manifest(read_input(Path("/work/manifest.yaml")))["topics"],
              *dataflow.TF_TOPICS, dataflow.LOG_TOPIC}
    subscribe = probe.Probe._subscribe
    def subscribe_if_wanted(self, topic, *rest):
        if topic in wanted:
            subscribe(self, topic, *rest)
    probe.Probe._subscribe = subscribe_if_wanted

cpu_s = []
def on_window_open():
    print("open", flush=True)
    cpu_s.append(time.process_time())
    threading.Timer(window_s, lambda: cpu_s.append(time.process_time())).start()

recording = recorder.record(window_s, {}, on_window_open)
heard = {topic: probed["messages"] for topic, probed in recording["topics"].items()
         if not probed["problem"]}
publishers = [e["topic"] for e in recording["endpoints"] if e["kind"] == "publisher"]
missed = 0
for topic, messages in heard.items():
    numbers = [sequence_number for _, _, sequence_number, _ in messages
               if sequence_number is not None]
    # Only a single publisher numbers its messages without gaps.
    if publishers.count(topic) == 1 and numbers:
        missed += numbers[-1] - numbers[0] + 1 - len(numbers)
listened_s = window_s + 2 * recorder.MARGIN_S
print(json.dumps({
    "topics": len(heard),
    "topics_with_messages": sum(map(bool, heard.values())),
    "not_heard": sorted(set(recording["topics"]) - set(heard)),
    "messages_per_s": sum(map(len, heard.values())) / listened_s,
    "missed": missed,
    "stopped": recording["probe_stopped"],
    "joint_states_hz": len(heard["/joint_states"]) / listened_s,
    "recorder_cpu": 100 * (cpu_s[1] - cpu_s[0]) / window_s,
    "recorder_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    "recording_mb": len(json.dumps(recording)) / 1e6,
}))
'''

CPU_TICKS = "cat /proc/[0-9]*/stat | awk '{s += $14 + $15} END {print s}'"


def main():
    # Every demo gets every setup, each in another order, so that neither decides the result.
    orders = {f'moveit-probe-{i}': SETUPS[i:] + SETUPS[:i] for i in range(len(SETUPS))}
    try:
        for demo in orders:
            _docker('run', '-d', '--init', '--name', demo, '--cpus', '2', '--memory', '2g',
                    '--network', 'none', '--ipc', 'shareable', 'moveit-demo')
        time.sleep(STARTUP_S)
        with ThreadPoolExecutor() as pool:
            by_demo = list(pool.map(
                lambda demo: {setup: _measure(setup, demo) for setup in orders[demo]}, orders))
    finally:
        for demo in orders:
            subprocess.run(['docker', 'rm', '-f', demo], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    results = {setup: [runs[setup] for runs in by_demo] for setup in SETUPS}
    json.dump(results, sys.stdout, indent=2)
    print()
    for setup, runs in results.items():
        means = {key: round(mean(run[key] for run in runs), 2)
                 for key, value in runs[0].items() if isinstance(value, (int, float))}
        print(setup, means, file=sys.stderr)


def _measure(setup, demo):
    if setup == 'none':
        return {'demo_cpu': _demo_cpu(demo)}
    command = ['docker', 'run', '--rm', '-i', '--init', '--network', f'container:{demo}',
               '--ipc', f'container:{demo}', '--entrypoint', '/ros_entrypoint.sh',
               '-v', f'{MANIFEST}:/work/manifest.yaml:ro',
               'fault-diagnosis-moveit', 'python3', '-', setup, str(WINDOW_S)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as recorder:
        recorder.stdin.write(RECORDER)
        recorder.stdin.close()
        if recorder.stdout.readline() != 'open\n':
            raise RuntimeError(f'the recorder failed on {demo}')
        demo_cpu = _demo_cpu(demo)
        return {'demo_cpu': demo_cpu, **json.loads(recorder.stdout.read())}


def _demo_cpu(demo):
    before, start = _ticks(demo), time.monotonic()
    time.sleep(WINDOW_S)
    # 100 ticks are one second, so ticks per second are percent of one core.
    return (_ticks(demo) - before) / (time.monotonic() - start)


def _ticks(demo):
    return int(_docker('exec', demo, 'bash', '-c', CPU_TICKS))


def _docker(*arguments):
    return subprocess.run(['docker', *arguments], stdout=subprocess.PIPE,
                          check=True, text=True).stdout


if __name__ == '__main__':
    main()
