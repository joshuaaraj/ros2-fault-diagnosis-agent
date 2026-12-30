"""LLM-only: what the LLM reads of the nodes' parameters and logs."""
import json
from types import SimpleNamespace

import pytest

from conftest import MANIFEST, SUBSCRIBER, call, endpoint, errors, heard, recording, submit
from fault_diagnosis.recording import log_entry


def look_up(ask, recorded, tool, **arguments):
    result = ask(recorded, [call(tool, **arguments)], [submit()])
    assert errors(result) == []
    (found,) = result.report['evidence']
    return found


# Parameters.

def with_parameters(parameters, **options):
    return {**recording(**options), 'parameters': {'/listener': {}, '/talker': parameters and {
        name: {'value': value, 'description': 'Not shown.'}
        for name, value in parameters.items()}}}


def test_get_parameters(ask):
    system = with_parameters({'rate': 10.0, 'use_sim_time': False, 'joints': ['a', 'b'],
                              'unset': None})

    assert look_up(ask, system, 'get_parameters', node='talker') == {
        'id': 'E1', 'tool': 'get_parameters', 'arguments': {'node': 'talker'},
        'result': {
            'node': '/talker', 'answered_parameter_call': True,
            'parameters': [{'name': 'rate', 'value': 10.0},
                           {'name': 'use_sim_time', 'value': False},
                           {'name': 'joints', 'value': ['a', 'b']},
                           {'name': 'unset', 'value': None}]},
        'summary': '/talker: parameters: 4'}


def test_a_node_without_parameters_is_not_one_that_gave_none(ask):
    found = look_up(ask, with_parameters({}), 'get_parameters', node='/talker')

    assert found['result']['parameters'] == []
    assert 'unknown_because' not in found['result']


@pytest.mark.parametrize('value, start', [
    ('x' * 200, None),
    ('x' * 201, 'x' * 200),
    ([1000] * 50, '[' + '1000, ' * 33 + '1'),
])
def test_long_parameter_values_are_cut_and_say_so(ask, value, start):
    found = look_up(ask, with_parameters({'long': value}), 'get_parameters', node='/talker')

    (parameter,) = found['result']['parameters']
    size = 201 if isinstance(value, str) else 300
    assert parameter['value'] == (
        value if start is None else f'{start}... (cut from {size} characters)')


def test_many_parameters_are_trimmed_and_say_what_was_left_out(ask):
    system = with_parameters({f'joint_{i:03}': 'x' * 50 for i in range(100)})
    found = look_up(ask, system, 'get_parameters', node='/talker')

    kept = len(found['result']['parameters'])
    assert 0 < kept < 100
    assert found['result']['left_out'] == {'parameters': f'{100 - kept} of 100'}
    assert len(json.dumps(found['result'])) <= 3000
    assert found['summary'] == '/talker: parameters: 100'


@pytest.mark.parametrize('answered, because', [
    (False, 'it did not answer a parameter call'),
    (None, 'it could not be asked'),
    (True, 'it answered, but did not give them in time'),
])
def test_a_node_that_gave_no_parameters_says_why(ask, answered, because):
    system = with_parameters(None, responding={'/talker': answered})

    found = look_up(ask, system, 'get_parameters', node='/talker')
    assert found['result'] == {
        'node': '/talker', 'answered_parameter_call': answered, 'parameters': None,
        'unknown_because': because}
    assert found['summary'] == '/talker: parameters: unknown'


def test_parameters_that_nobody_recorded_are_unknown(ask):
    absent = {**recording(nodes=['/listener'], endpoints=[SUBSCRIBER]),
              'parameters': {'/listener': {}}}
    found = look_up(ask, absent, 'get_parameters', node='/talker')
    assert found['result']['unknown_because'] == 'it was not in the graph when nodes were asked'

    found = look_up(ask, recording(), 'get_parameters', node='/talker')
    assert found['result']['unknown_because'] == 'this recording holds no parameters'


def test_values_that_a_node_kept_back_are_not_shown_as_unset(ask):
    # A node gives no values at all if it can't give one of them.
    found = look_up(ask, with_parameters({'a': None, 'b': None}), 'get_parameters', node='/talker')

    assert found['result']['parameters'] == [{'name': 'a', 'value': None},
                                             {'name': 'b', 'value': None}]
    assert found['result']['values_unknown_because'] == 'it gave the names, but no values'


# Logs.

def test_a_recorded_log_entry_has_no_source_location():
    message = SimpleNamespace(
        stamp=None, level=WARN, name='talker.child', msg='Late', file='/src/secret/talker.cpp',
        function='on_timer', line=4321)

    assert log_entry(message) == ['talker.child', WARN, 'Late']


def with_logs(*entries, nodes=('/listener', '/talker'), **options):
    """Each entry is a logger, a level and a text, and optionally when it was sent."""
    log = heard(1)
    start_ns = recording()['window_start_ns']
    times = [entry[3] if len(entry) > 3 else 1.0 for entry in entries]
    log['messages'] = [
        [start_ns + round((t_s + 0.001) * 1e9), start_ns + round(t_s * 1e9), i, None]
        for i, t_s in enumerate(times)]
    log['logs'] = [list(entry[:3]) for entry in entries]
    system = recording(nodes=nodes, **options)
    system['topics']['/rosout'] = log
    return system


INFO, WARN, ERROR = 20, 30, 40


def test_get_logs_merges_repeats_and_puts_the_most_severe_first(ask):
    system = with_logs(
        ('talker', INFO, 'Started', -0.5), ('listener', WARN, 'Late', 1),
        ('talker', INFO, 'Tick', 2), ('listener', WARN, 'Late', 3), ('talker', ERROR, 'Lost', 4),
        ('talker', WARN, 'Late', 5), ('listener', WARN, 'Late', 6.5))

    assert look_up(ask, system, 'get_logs') == {
        'id': 'E1', 'tool': 'get_logs', 'arguments': {},
        'result': {'entries': [
            {'level': 'error', 'logger': 'talker', 'text': 'Lost', 'count': 1,
             'first_at_s': 4.0, 'last_at_s': 4.0},
            {'level': 'warn', 'logger': 'listener', 'text': 'Late', 'count': 3,
             'first_at_s': 1.0, 'last_at_s': 6.5},
            {'level': 'warn', 'logger': 'talker', 'text': 'Late', 'count': 1,
             'first_at_s': 5.0, 'last_at_s': 5.0},
            {'level': 'info', 'logger': 'talker', 'text': 'Started', 'count': 1,
             'first_at_s': -0.5, 'last_at_s': -0.5},
            {'level': 'info', 'logger': 'talker', 'text': 'Tick', 'count': 1,
             'first_at_s': 2.0, 'last_at_s': 2.0}]},
        'summary': 'log entries: 7, different: 5, most severe: error'}


def texts(found):
    return [entry['text'] for entry in found['result']['entries']]


def test_logs_of_a_node_include_its_child_loggers_but_not_other_nodes(ask):
    system = with_logs(
        ('arm', INFO, 'own'), ('arm.driver', INFO, 'child'), ('arm.gripper', INFO, 'nested'),
        ('arm.gripper.pid', INFO, 'nested child'), ('armature', INFO, 'other'),
        nodes=['/arm', '/arm/gripper', '/armature'], endpoints=[])

    found = look_up(ask, system, 'get_logs', node='arm')
    assert found['result']['node'] == '/arm' and texts(found) == ['own', 'child']
    assert found['summary'] == '/arm: log entries: 2, different: 2, most severe: info'
    assert texts(look_up(ask, system, 'get_logs', node='/arm/gripper')) == [
        'nested', 'nested child']


def test_logs_from_a_level_up(ask):
    system = with_logs(('talker', 10, 'a'), ('talker', INFO, 'b'), ('talker', WARN, 'c'),
                       ('talker', ERROR, 'd'), ('talker', 50, 'e'))

    assert texts(look_up(ask, system, 'get_logs', min_level='WARN')) == ['e', 'd', 'c']
    # Some models give null for what they leave out.
    assert texts(look_up(ask, system, 'get_logs', node=None, min_level='fatal')) == ['e']


def test_at_most_20_log_entries_are_given_and_the_rest_counted(ask):
    system = with_logs(*[('talker', INFO, f'n{i}') for i in range(24)], ('talker', ERROR, 'Lost'))
    found = look_up(ask, system, 'get_logs')

    assert texts(found) == ['Lost', *(f'n{i}' for i in range(19))]
    assert found['result']['left_out'] == {'entries': '5 of 25'}


def test_long_log_texts_are_cut_and_what_is_left_out_is_counted(ask):
    system = with_logs(*[('talker', INFO, f'{i:02}' + 'x' * 998) for i in range(25)])
    found = look_up(ask, system, 'get_logs')

    kept = texts(found)
    assert 0 < len(kept) < 20
    assert kept[0] == '00' + 'x' * 198 + '... (cut from 1000 characters)'
    assert found['result']['left_out'] == {'entries': f'{25 - len(kept)} of 25'}
    assert len(json.dumps(found['result'])) <= 3000


def test_silent_logs_say_when_the_tool_may_be_the_reason(ask):
    quiet = look_up(ask, with_logs(), 'get_logs')
    assert quiet['result'] == {'entries': []}
    assert quiet['summary'] == 'log entries: 0'

    stopped = with_logs(probe_stopped={'t_s': 3.0, 'reason': 'KeyError: x'})
    assert look_up(ask, stopped, 'get_logs')['result'] == {
        'entries': [],
        'may_have_been_missed_because': 'this tool stopped listening early: KeyError: x'}


def test_missed_log_entries_are_counted(ask):
    system = with_logs(*[('talker', INFO, 'Tick', i / 10) for i in range(1, 100)],
                       endpoints=[endpoint('publisher', '/talker', '/rosout')])
    del system['topics']['/rosout']['messages'][40:43], system['topics']['/rosout']['logs'][40:43]
    found = look_up(ask, system, 'get_logs')

    assert found['result']['entries'][0]['count'] == 96
    assert found['result']['messages_missed_by_this_tool'] == 3


def test_logs_that_could_not_be_heard_say_why(ask):
    system = recording()
    system['topics']['/rosout']['problem'] = 'its type is not installed'

    found = look_up(ask, system, 'get_logs')
    assert found['result'] == {'entries': None, 'unknown_because': 'its type is not installed'}


def test_a_recording_made_before_logs_were_kept_says_so(ask):
    found = look_up(ask, recording(), 'get_logs', node='/talker')

    assert found['result'] == {
        'node': '/talker', 'entries': None, 'unknown_because': 'this recording holds no logs'}
    assert found['summary'] == '/talker: log entries: unknown'


def test_wrong_arguments_are_errors_that_say_what_is_right(ask):
    result = ask(with_logs(), [
        call('get_logs', node='/talkr'), call('get_logs', min_level='loud'),
        call('get_logs', min_level=30), call('get_logs', level='warn'), call('get_parameters')],
        [submit()])

    name, level, number, argument, missing = errors(result)
    assert "no node '/talkr'" in name
    for error in (level, number):
        assert 'min_level must be one of debug, info, warn, error, fatal' in error
    assert argument == 'get_logs takes only the arguments node and min_level, both optional'
    assert missing == 'get_parameters takes exactly one argument, node'


@pytest.mark.parametrize('change', [
    lambda log: log['logs'].pop(),
    lambda log: log['logs'][0].pop(),
    lambda log: log['logs'][0].__setitem__(1, 'warn'),
    lambda log: log.__setitem__('logs', None),
])
def test_malformed_logs_give_a_clear_error(run, change):
    system = with_logs(('talker', WARN, 'Late'))
    change(system['topics']['/rosout'])
    result = run(system)

    assert result.code == 2 and 'recording.json' in result.err


def test_logs_do_not_change_what_the_rules_say(run):
    entries = [('talker', ERROR, 'Lost'), ('listener', WARN, 'Late')]
    with_them, without = with_logs(*entries), with_logs(*entries)
    del without['topics']['/rosout']['logs']

    for manifest in (MANIFEST, None):
        assert run(with_them, manifest).out == run(without, manifest).out
