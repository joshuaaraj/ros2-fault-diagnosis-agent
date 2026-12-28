"""Hand-made recordings and manifests for the diagnosis core. No ROS is needed."""
import json
from types import SimpleNamespace

import pytest

from fault_diagnosis.cli import main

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
frames:
  - {parent: base, child: tool, publisher: /talker, max_age_s: 0.5}
"""


def endpoint(kind, node, topic='/chatter', *, type='std_msgs/msg/String',
             reliability='reliable', durability='volatile'):
    return {
        'kind': kind, 'node': node, 'topic': topic, 'type': type,
        'gid': f'{kind}{node}{topic}'.encode().hex(),
        'qos': {'reliability': reliability, 'durability': durability},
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


def recording(nodes=('/listener', '/talker'), endpoints=(PUBLISHER, SUBSCRIBER), qos_pairs=()):
    return {
        'schema_version': 2,
        'started_at': '2026-01-02T03:04:05Z',
        'window_s': 15.0,
        'discovery': {'duration_s': 3.0, 'settled': True},
        'nodes': list(nodes),
        'endpoints': list(endpoints),
        'qos_pairs': list(qos_pairs),
        'changes': [],
    }


def causes(result):
    return [(c['fault_type'], c['location'], c['topic'], c['label'])
            for c in result.report['answer']['root_causes']]


@pytest.fixture
def run(tmp_path, capsys):
    """Run the `diagnose` command and return its exit code, output and saved report."""
    def run(recording, manifest=MANIFEST):
        recording_path = tmp_path / 'recording.json'
        recording_path.write_text(
            recording if isinstance(recording, str) else json.dumps(recording))
        manifest_path = tmp_path / 'manifest.yaml'
        manifest_path.write_text(manifest)
        out = tmp_path / 'runs'
        before = set(out.glob('diagnoses/*'))
        code = main(['diagnose', str(recording_path),
                     '--manifest', str(manifest_path), '--out', str(out)])
        printed = capsys.readouterr()
        folders = set(out.glob('diagnoses/*')) - before
        report = None
        if folders:
            (folder,) = folders
            report = json.loads((folder / 'report.json').read_text())
        return SimpleNamespace(
            code=code, out=printed.out, err=printed.err, report=report,
            recording_path=recording_path, manifest_path=manifest_path)
    return run
