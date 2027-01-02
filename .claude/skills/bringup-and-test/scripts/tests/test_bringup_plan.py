"""bringup_plan.py on a hand-made netlist: rails, power tree, probe points, MCU, checklist, errors."""
import csv
import json

from conftest import netlist, run, run_json


def test_power_tree_and_files(tmp_path):
    n = netlist(tmp_path / 'net.xml')
    code, res = run_json('bringup_plan.py', n, '--out', tmp_path / 'b')
    assert code == 0 and res['status'] == 'ok'
    p = json.loads((tmp_path / 'b' / 'bringup_plan.json').read_text())
    order = [name for _, name in p['order']]
    assert order[:4] == ['+12V_IN', '+12V_F', '+12V', '+3V3']               # fuse, diode, buck through L1
    depth = dict((name, d) for d, name in p['order'])
    assert depth['+3V3'] == 3 and p['inputs'][0] == '+12V_IN'
    assert p['regulators'] == [{'ref': 'U1', 'value': 'LMR51430', 'vin': '+12V', 'vout': '+3V3'}]
    r33 = next(r for r in p['rails'] if r['name'] == '+3V3')
    assert r33['probe'][0] == 'TP1' and r33['min'] == 3.135 and r33['max'] == 3.465
    assert p['mcus'][0]['chip'] == 'esp32s3' and 'esptool' in p['mcus'][0]['steps']
    assert p['i2c']['I2C_SDA']['devices'] == ['U3 (SHT40)'] and p['i2c']['I2C_SDA']['pullup_on_board']
    assert p['resets'] == ['ESP_EN'] and p['crystals'][0]['ref'] == 'Y1'
    rows = list(csv.DictReader(open(tmp_path / 'b' / 'bringup_checklist.csv')))
    assert any(r['scpi'] == 'PSU:SET 12 0.1' for r in rows)
    assert any(r['check'] == 'Rail +3V3' and r['scpi'] == 'DMM:MEAS:VOLT:DC?' for r in rows)
    md = (tmp_path / 'b' / 'bringup_plan.md').read_text()
    assert '# Bring-up plan: Test board' in md and 'U1 LMR51430: +12V → +3V3' in md


def test_rail_override_and_ilimit(tmp_path):
    n = netlist(tmp_path / 'net.xml')
    r = run('bringup_plan.py', n, '--out', tmp_path / 'b', '--rail', '+12V=10:14', '--ilimit', '0.25')
    assert r.returncode == 0, r.stderr
    p = json.loads((tmp_path / 'b' / 'bringup_plan.json').read_text())
    r12 = next(x for x in p['rails'] if x['name'] == '+12V')
    assert (r12['min'], r12['max']) == (10.0, 14.0) and p['ilimit'] == 0.25


def test_errors(tmp_path):
    code, res = run_json('bringup_plan.py', tmp_path / 'missing.xml')
    assert code == 2 and res['error']['code'] == 'NOT_FOUND'
    bad = tmp_path / 'bad.xml'
    bad.write_text('<export/>')
    code, res = run_json('bringup_plan.py', bad)
    assert code == 2 and res['error']['code'] == 'BAD_INPUT'
    code, res = run_json('bringup_plan.py', netlist(tmp_path / 'n.xml'), '--rail', 'X=1')
    assert code == 2 and res['error']['code'] == 'BAD_ARGUMENT'
