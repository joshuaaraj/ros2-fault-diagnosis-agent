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


def endpoint(kind, node, topic='/chatter'):
    return {
        'kind': kind, 'node': node, 'topic': topic, 'type': 'std_msgs/msg/String',
        'gid': f'{kind}{node}{topic}'.encode().hex(),
        'qos': {'reliability': 'reliable', 'durability': 'volatile'},
    }


PUBLISHER = endpoint('publisher', '/talker')
SUBSCRIBER = endpoint('subscriber', '/listener')


def recording(nodes=('/listener', '/talker'), endpoints=(PUBLISHER, SUBSCRIBER)):
    return {
        'schema_version': 1,
        'started_at': '2026-01-02T03:04:05Z',
        'window_s': 15.0,
        'discovery': {'duration_s': 3.0, 'settled': True},
        'nodes': list(nodes),
        'endpoints': list(endpoints),
        'changes': [],
    }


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
