"""scpi.py with the simulated instrument: queries, supply changes behind --yes, checklist run and limits."""
import csv
import json

from conftest import netlist, run, run_json

SIM = {'SCPI_SIM': json.dumps({'MEAS:VOLT:DC?': 3.3, 'MEAS:CURR:DC?': 0.05, 'MEAS:RES?': 2500})}


def test_idn_query_dmm():
    code, res = run_json('scpi.py', 'idn', 'sim://', env=SIM)
    assert code == 0 and res['details']['idn'].startswith('Boulder,SIM')
    code, res = run_json('scpi.py', 'dmm', 'sim://', 'res', env=SIM)
    assert code == 0 and res['details']['value'] == 2500


def test_psu_change_needs_yes():
    code, res = run_json('scpi.py', 'psu', 'sim://', '--volt', '5', '--on', env=SIM)
    assert code == 2 and res['error']['code'] == 'NEEDS_YES'
    code, res = run_json('scpi.py', 'psu', 'sim://', '--volt', '5', '--curr', '0.1', '--on', '--measure', '--yes',
                         env=SIM)
    assert code == 0 and res['details'] == {'volt': 3.3, 'curr': 0.05}


def test_profile_and_bad_connection(tmp_path):
    prof = tmp_path / 'p.json'
    prof.write_text(json.dumps({'meas_volt': 'MEAS:VOLT:DC?'}))
    code, res = run_json('scpi.py', '--profile', prof, 'psu', 'sim://', env=SIM)
    assert code == 0
    code, res = run_json('scpi.py', 'idn', 'gpib://3')
    assert code == 2 and res['error']['code'] == 'BAD_CONNECTION'


def test_run_checklist(tmp_path):
    n = netlist(tmp_path / 'net.xml')
    assert run('bringup_plan.py', n, '--out', tmp_path / 'b').returncode == 0
    cl = tmp_path / 'b' / 'bringup_checklist.csv'
    code, res = run_json('scpi.py', 'run', cl, '--psu', 'sim://', '--dmm', 'sim://', '--yes', '--no-prompt',
                         '--settle', '0', env=SIM)
    # the simulated meter reads 3.3 V everywhere: +3V3 passes, the 12 V rails fail
    assert code == 1 and res['status'] == 'fail'
    rows = {r['check']: r for r in csv.DictReader(open(res['details']['out']))}
    assert rows['Rail +3V3']['pass'] == 'yes' and rows['Rail +12V']['pass'] == 'no'
    assert rows['Input current with no firmware (record it; it is the board\'s idle baseline)']['measured'] == '0.05'


def test_run_supply_needs_yes(tmp_path):
    n = netlist(tmp_path / 'net.xml')
    run('bringup_plan.py', n, '--out', tmp_path / 'b')
    code, res = run_json('scpi.py', 'run', tmp_path / 'b' / 'bringup_checklist.csv', '--psu', 'sim://', '--no-prompt',
                         env=SIM)
    assert code == 2 and res['error']['code'] == 'NEEDS_YES'
