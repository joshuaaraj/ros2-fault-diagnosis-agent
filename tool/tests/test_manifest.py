"""A bad manifest stops the run with an error that says what is wrong."""
import pytest

from conftest import heard, recording, transforms
from fault_diagnosis.cli import main

TOPIC = 'topics: {/chatter: {%s}}'
FRAME = 'frames: [{%s}]'

BAD = {
    'broken YAML': ('nodes: [/talker', 'YAML'),
    'an empty file': ('', 'empty'),
    'a list': ('- /talker', 'mapping'),
    'an unknown field': ('node: [/talker]', 'node'),
    'an unknown topic field': (TOPIC % 'min_rate: 5', 'min_rate'),
    'an unknown frame field': (FRAME % 'parent: a, child: b, age: 1', 'age'),
    'a repeated key': ('nodes: [/talker]\nnodes: [/listener]', 'nodes'),
    'an unhashable key': ('{[a]: 1}', 'YAML'),
    'nodes that are not a list': ('nodes: /talker', 'nodes'),
    'a relative name': ('nodes: [talker]', 'talker'),
    'a wildcard': ('nodes: [/arm/*]', '/arm/*'),
    'a relative topic': ('topics: {chatter: {}}', 'chatter'),
    'a repeated node': ('nodes: [/talker, /talker]', '/talker'),
    'a bad type': (TOPIC % 'type: String', 'String'),
    'a bad reliability': (TOPIC % 'reliability: always', 'always'),
    'a bad durability': (TOPIC % 'durability: [volatile]', 'durability'),
    'a rate that is text': (TOPIC % 'min_rate_hz: fast', 'fast'),
    'a rate of zero': (TOPIC % 'min_rate_hz: 0', 'min_rate_hz'),
    'an infinite rate': (TOPIC % 'min_rate_hz: .inf', 'min_rate_hz'),
    'a yes/no rate': (TOPIC % 'min_rate_hz: true', 'min_rate_hz'),
    'a static that is text': (FRAME % 'parent: a, child: b, static: "no"', 'static'),
    'a publisher missing from nodes':
        ('nodes: [/listener]\n' + TOPIC % 'publishers: [/talker]', '/talker'),
    'a frame publisher missing from nodes':
        ('nodes: [/listener]\n' + FRAME % 'parent: a, child: b, publisher: /talker', '/talker'),
    'a rate without publishers': (TOPIC % 'publishers: [], min_rate_hz: 5', 'min_rate_hz'),
    'a maximum age for a static frame':
        (FRAME % 'parent: a, child: b, static: true, max_age_s: 1', 'max_age_s'),
    'a frame inside itself': (FRAME % 'parent: a, child: a', "'a'"),
    'frames in a circle':
        ('frames: [{parent: a, child: b}, {parent: b, child: c}, {parent: c, child: a}]', 'circle'),
    'an impossible date': ('nodes: [2024-99-99]', 'YAML'),
    'an enormous rate': (TOPIC % ('min_rate_hz: 1' + '0' * 400), 'min_rate_hz'),
    'two parents for a frame': ('frames: [{parent: a, child: c}, {parent: b, child: c}]', "'c'"),
}


@pytest.mark.parametrize('text, mentioned', BAD.values(), ids=BAD.keys())
def test_bad_manifest_gives_a_clear_error_and_no_diagnosis(run, text, mentioned):
    result = run(recording(), manifest=text)

    assert result.code == 2
    assert result.err.startswith('error: ') and 'manifest.yaml' in result.err
    assert mentioned in result.err.replace(str(result.manifest_path), '')
    assert result.report is None and result.out == ''


@pytest.mark.parametrize('text', [
    '{}', 'nodes:', 'topics: {/chatter: }', 'topics: {/chatter: {publishers: [/talker]}}',
    FRAME % 'child: b', FRAME % 'parent: a, child: b, static: true'])
def test_every_field_is_optional(run, text):
    system = recording(topics={'/chatter': heard(10), '/tf': transforms(10, 'b', parent='a')})
    assert run(system, manifest=text).report['answer']['outcome'] == 'no fault found'


def test_missing_files_give_a_clear_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(['diagnose', 'none.json', '--manifest', 'manifest.yaml']) == 2
    assert capsys.readouterr().err == 'error: cannot read none.json: No such file or directory\n'
