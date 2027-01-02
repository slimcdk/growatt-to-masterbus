"""factory_test.py: sequence checks, a passing and a failing board with the simulated instruments, logs."""
import csv
import json

from conftest import run, run_json

SIM = {'SCPI_SIM': json.dumps({'MEAS:VOLT:DC?': 3.3, 'MEAS:CURR:DC?': 0.05})}


def seq(tmp_path, steps):
    p = tmp_path / 'seq.json'
    p.write_text(json.dumps({'product': 'Test', 'steps': steps}))
    return p


STEPS = [{'id': 'power', 'psu': {'volt': 12, 'curr': 0.3, 'on': True}},
         {'id': 'idle', 'measure': 'psu.curr', 'min': 0.01, 'max': 0.08, 'record': 'idle'},
         {'id': 'rail', 'measure': 'dmm.volt', 'min': 3.2, 'max': 3.4},
         {'id': 'id', 'run': 'echo "chip id 0xABCD"', 'capture': 'id (0x[0-9A-F]+)', 'record': 'chip'},
         {'id': 'use', 'run': 'test {chip} = 0xABCD'}]


def test_check_only(tmp_path):
    code, res = run_json('factory_test.py', seq(tmp_path, STEPS), '--check')
    assert code == 0 and res['details']['steps'] == ['power', 'idle', 'rail', 'id', 'use']
    code, res = run_json('factory_test.py', seq(tmp_path, [{'id': 'a', 'wait': 1, 'run': 'true'}]), '--check')
    assert code == 2 and res['error']['code'] == 'BAD_SEQUENCE'


def test_pass_and_log(tmp_path):
    log = tmp_path / 'logs'
    code, res = run_json('factory_test.py', seq(tmp_path, STEPS), '--serial', 'SN1', '--psu', 'sim://', '--dmm',
                         'sim://', '--yes', '--no-prompt', '--log', log, env=SIM)
    assert code == 0 and res['details']['result'] == 'pass'
    assert res['details']['records']['chip'] == '0xABCD' and res['details']['records']['idle'] == 0.05
    unit = json.loads((log / 'SN1.json').read_text())
    assert [s['id'] for s in unit['steps']] == ['power', 'idle', 'rail', 'id', 'use']
    rows = list(csv.DictReader(open(log / 'results.csv')))
    assert rows[0]['serial'] == 'SN1' and rows[0]['result'] == 'pass' and rows[0]['id'] == '0xABCD'


def test_fail_stops_and_counter(tmp_path):
    steps = STEPS[:2] + [{'id': 'rail', 'measure': 'dmm.volt', 'min': 4.9, 'max': 5.1}] + STEPS[3:]
    counter = tmp_path / 'counter.txt'
    counter.write_text('7\n')
    code, res = run_json('factory_test.py', seq(tmp_path, steps), '--serial-file', counter, '--prefix', 'BH-',
                         '--psu', 'sim://', '--dmm', 'sim://', '--yes', '--no-prompt', '--log', tmp_path / 'l', env=SIM)
    assert code == 1 and res['details']['serial'] == 'BH-0007'
    assert [s['id'] for s in res['details']['steps']] == ['power', 'idle', 'rail']     # stopped at the failure
    assert counter.read_text().strip() == '8'


def test_supply_needs_yes_and_missing_variable(tmp_path):
    code, res = run_json('factory_test.py', seq(tmp_path, STEPS), '--serial', 'S', '--psu', 'sim://', '--no-prompt',
                         '--log', tmp_path / 'l', env=SIM)
    assert code == 2 and res['error']['code'] == 'NEEDS_YES'
    code, res = run_json('factory_test.py', seq(tmp_path, [{'id': 'x', 'run': 'echo {firmware}'}]), '--serial', 'S',
                         '--log', tmp_path / 'l')
    assert code == 2 and res['error']['code'] == 'MISSING_VARIABLE'
