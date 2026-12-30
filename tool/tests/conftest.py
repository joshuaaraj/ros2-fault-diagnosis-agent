"""Hand-made recordings and manifests for the diagnosis core. No ROS is needed."""
import json
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from fault_diagnosis import investigation
from fault_diagnosis.cli import main
from fault_diagnosis.ollama import PINNED_BUILDS

MANIFEST = """\
nodes: [/talker, /listener]
topics:
  /chatter:
    type: std_msgs/msg/String
    publishers: [/talker]
    subscribers: [/listener]
    min_rate_hz: 5
    reliability: reliable
    durability: volatile
"""


# What the recorder stores for an endpoint without a deadline.
NO_DEADLINE = 2**63 - 1


def endpoint(kind, node, topic='/chatter', *, type='std_msgs/msg/String',
             reliability='reliable', durability='volatile', deadline_ns=NO_DEADLINE):
    return {
        'kind': kind, 'node': node, 'topic': topic, 'type': type,
        'gid': f'{kind}{node}{topic}'.encode().hex(),
        'qos': {'reliability': reliability, 'durability': durability, 'deadline_ns': deadline_ns},
    }


PUBLISHER = endpoint('publisher', '/talker')
SUBSCRIBER = endpoint('subscriber', '/listener')

# What ROS 2 Jazzy's qos_check_compatible() says about an incompatible pair.
RELIABILITY = 'ERROR: Best effort publisher and reliable subscription;'
DURABILITY = 'ERROR: Volatile publisher and transient local subscription;'
DEADLINE = 'ERROR: Subscription has a deadline, but publisher does not;'


def pair(publisher, subscriber, reason='', compatibility=None):
    return {
        'topic': publisher['topic'], 'publisher': publisher['gid'],
        'subscriber': subscriber['gid'],
        'compatibility': compatibility or ('error' if reason else 'ok'), 'reason': reason,
    }


WINDOW_START_NS = 1_767_323_045_000_000_000
WINDOW_S = 15.0


def heard(hz, *, lost=lambda t_s: False, clock_error_s=0.0, first=100, start_s=-1.0,
          end_s=WINDOW_S + 0.5):
    """
    A probed topic whose publisher sends at `hz`, by default from before the window to after it.

    `lost` says which messages the probe missed, by the time they were sent.
    """
    rows = []
    for i in range(round((end_s - start_s) * hz)):
        t_s = start_s + (i + 0.5) / hz
        if not lost(t_s):
            arrived_ns = WINDOW_START_NS + round((t_s + 0.001) * 1e9)
            sent_ns = WINDOW_START_NS + round((t_s + clock_error_s) * 1e9)
            rows.append([arrived_ns, sent_ns, first + i, None])
    return {'type': 'std_msgs/msg/String', 'problem': None, 'messages': rows}


# The parent that the manifests give each frame, if it isn't world.
PARENTS = {'object': 'camera', 'table': 'camera', 'link2': 'link1'}


def transforms(hz, *children, stamp_age_s=0.0, parent=None, **options):
    """
    A probed TF topic, whose every message holds all of these frames.

    Each has its intended parent, unless `parent` names another one for all of them.
    """
    probed = heard(hz, **options)
    probed['type'] = 'tf2_msgs/msg/TFMessage'
    probed['transforms'] = [
        [[PARENTS.get(child, 'world') if parent is None else parent,
          child, sent_ns - round(stamp_age_s * 1e9), [0, 0, 1], [0, 0, 0, 1]]
         for child in children]
        for _, sent_ns, *_ in probed['messages']]
    return probed


def together(*probed):
    """One TF topic with the messages of several publishers."""
    rows = sorted((row for p in probed for row in zip(p['messages'], p['transforms'])),
                  key=lambda row: row[0][0])
    return {**probed[0], 'messages': [message for message, _ in rows],
            'transforms': [held for _, held in rows]}


def recording(nodes=('/listener', '/talker'), endpoints=(PUBLISHER, SUBSCRIBER), qos_pairs=(),
              topics=None, changes=(), responding=None, rosout=True, probe_stopped=None):
    """
    By default, every topic with a publisher is published at 10 Hz, and every node answers.

    The nodes' log is heard too, unless `rosout` is false, so a silent topic is not all silence.
    """
    if topics is None:
        topics = {e['topic']: heard(10) for e in endpoints if e['kind'] == 'publisher'}
    return {
        'schema_version': 5,
        'started_at': '2026-01-02T03:04:05Z',
        'window_start_ns': WINDOW_START_NS,
        'window_s': WINDOW_S,
        'discovery': {'duration_s': 3.0, 'settled': True},
        'nodes': list(nodes),
        'responding': {**{node: True for node in nodes}, **(responding or {})},
        'endpoints': list(endpoints),
        'qos_pairs': list(qos_pairs),
        'topics': {**({'/rosout': heard(1)} if rosout else {}), **topics},
        'probe_stopped': probe_stopped,
        'changes': list(changes),
    }


def causes(result):
    return [(c['fault_type'], c['location'], c['topic'], c['label'])
            for c in result.report['answer']['root_causes']]


def errors(result):
    """What the LLM was told about the calls that failed."""
    return [c['result']['error'] for c in result.report['llm']['other_calls']
            if 'error' in c['result']]


@pytest.fixture
def run(tmp_path, capsys):
    """
    Run the `diagnose` command and return its exit code, output and saved report.

    It gets no manifest if that is None.
    """
    def run(recording, manifest=MANIFEST, *options):
        recording_path = tmp_path / 'recording.json'
        recording_path.write_text(
            recording if isinstance(recording, str) else json.dumps(recording))
        manifest_path = tmp_path / 'manifest.yaml'
        if manifest is not None:
            manifest_path.write_text(manifest)
        out = tmp_path / 'runs'
        before = set(out.glob('diagnoses/*'))
        code = main(['diagnose', str(recording_path), '--out', str(out),
                     *(['--manifest', str(manifest_path)] if manifest is not None else []),
                     *options])
        printed = capsys.readouterr()
        folders = set(out.glob('diagnoses/*')) - before
        report = transcript = None
        if folders:
            (folder,) = folders
            report = json.loads((folder / 'report.json').read_text())
            if (folder / 'transcript.jsonl').exists():
                transcript = [json.loads(line)
                              for line in (folder / 'transcript.jsonl').read_text().splitlines()]
        return SimpleNamespace(
            code=code, out=printed.out, err=printed.err, report=report, transcript=transcript,
            recording_path=recording_path, manifest_path=manifest_path)
    return run


def call(name, **arguments):
    """A tool call, as Ollama returns it."""
    return {'function': {'name': name, 'arguments': arguments}}


def cause(fault_type, node, *, explains, evidence=None, reason='It fits.', **where):
    return {'fault_type': fault_type, 'node': node, 'explains': explains,
            'evidence': evidence or explains, 'reason': reason, **where}


def submit(*causes, unexplained=(), **rest):
    return call('submit_diagnosis', root_causes=list(causes), unexplained=list(unexplained), **rest)


class ScriptedOllama:
    """Speaks Ollama's native API, but takes its replies from a script instead of a model."""

    def __init__(self):
        self.script = []
        self.requests = []
        self.build = PINNED_BUILDS['qwen3.5:9b']
        self.capabilities = ['completion', 'tools', 'thinking']
        self.delay_s = 0
        # How many requests fail before the server says what models it has.
        self.setup_errors = 0
        self.setup_delay_s = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(fake.setup_delay_s)
                if fake.setup_errors:
                    fake.setup_errors -= 1
                    self.answer({'error': 'starting'}, status=503)
                    return
                self.answer({
                    '/api/version': {'version': '0.0.0-fake'},
                    '/api/tags': {'models': [
                        {'name': name, 'digest': fake.build}
                        for name in ('qwen3.5:9b', 'other:latest')]},
                }[self.path])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path == '/api/show':
                    self.answer({'parameters': 'temperature    1\npresence_penalty    1.5\n',
                                 'capabilities': fake.capabilities})
                    return
                assert self.path == '/api/chat'
                fake.requests.append(body)
                time.sleep(fake.delay_s)
                # The last reply repeats for ever.
                reply = fake.script[min(len(fake.requests), len(fake.script)) - 1]
                if reply.get('hang_up'):
                    return
                if reply.get('cut_error'):
                    self.send_response(500)
                    self.send_header('Content-Length', '100')
                    self.end_headers()
                    self.wfile.write(b'{"error": "the run')
                    return
                if reply.get('trickle'):
                    self.trickle()
                    return
                if 'body' in reply:
                    self.answer(reply['body'])
                    return
                if 'error' in reply:
                    self.answer({'error': reply['error']}, reply.get('status', 500))
                    return
                self.answer({
                    'message': {'role': 'assistant', 'content': '', **reply}, 'done': True,
                    'done_reason': reply.get('done_reason', 'stop'),
                    'prompt_eval_count': 100, 'eval_count': reply.get('eval_count', 10)})

            def trickle(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(60):
                        self.wfile.write(b' ')
                        time.sleep(0.05)
                except OSError:
                    pass  # The tool stopped waiting.

            def answer(self, value, status=200):
                try:
                    self.send_response(status)
                    self.end_headers()
                    self.wfile.write(json.dumps(value).encode())
                except OSError:
                    pass  # The tool stopped waiting.

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def results(self):
        """What the tools returned, as the model saw it in its last request."""
        return [json.loads(m['content']) for m in self.requests[-1]['messages']
                if m['role'] == 'tool']


@pytest.fixture
def ollama():
    fake = ScriptedOllama()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def ask(run, ollama, monkeypatch):
    """Diagnose with a scripted LLM. Each turn is a list of tool calls, or a whole reply."""
    monkeypatch.setattr(investigation, 'RETRY_WAITS_S', (0, 0))

    def ask(recording, *turns, manifest=MANIFEST, options=(), variant='LLM-only'):
        ollama.requests.clear()
        ollama.script = [{'tool_calls': turn} if isinstance(turn, list) else turn
                         for turn in turns]
        return run(recording, manifest, '--variant', variant, '--ollama-url', ollama.url,
                   *options)
    return ask


@pytest.fixture
def review(ask):
    """Let the rules diagnose, and a scripted LLM review their answer."""
    return partial(ask, variant='hybrid')
