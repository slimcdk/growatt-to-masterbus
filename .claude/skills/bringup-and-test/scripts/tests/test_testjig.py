"""testjig.py on a hand-made board: probes, alignment holes, warnings, drawings, extra pads, errors."""
import csv

from conftest import pcb, run_json


def test_points_and_drawings(tmp_path):
    b = pcb(tmp_path / 'b.kicad_pcb')
    code, res = run_json('testjig.py', b, '--out', tmp_path / 'jig')
    assert code == 0 and res['status'] == 'warn'
    probes = {p['name']: p for p in res['details']['probes']}
    assert set(probes) == {'TP1', 'TP2'} and probes['TP1']['net'] == '+3V3'
    assert any('2.00 mm from TP1' in w for w in probes['TP2']['warn'])          # closer than 2.54 mm
    assert len(res['details']['holes']) == 2
    rows = list(csv.DictReader(open(tmp_path / 'jig' / 'jig_points.csv')))
    tp1 = next(r for r in rows if r['name'] == 'TP1')
    assert (tp1['jig_x'], tp1['jig_y']) == ('20.0', '20.0')                   # y up from the lower left corner
    assert 'CIRCLE' in (tmp_path / 'jig' / 'jig.dxf').read_text()
    assert 'probes = [[20, 20], [22, 20]];' in (tmp_path / 'jig' / 'jig_plate.scad').read_text()
    assert '<svg' in (tmp_path / 'jig' / 'jig.svg').read_text()


def test_extra_pads_and_side(tmp_path):
    b = pcb(tmp_path / 'b.kicad_pcb', testpoints=False)
    code, res = run_json('testjig.py', b, '--out', tmp_path / 'jig', '--pad', 'J1.2', '--pad', 'R9.1')
    assert code == 0
    probes = {p['name']: p for p in res['details']['probes']}
    assert probes['J1.2']['side'] == 'both' and abs(probes['J1.2']['y'] - 27.46) < 0.01   # rotated 90 deg
    assert any('pad 0.60 mm' in w for w in probes['R9.1']['warn'])
    assert any('top side' in w for w in probes['R9.1']['warn'])


def test_errors(tmp_path):
    b = pcb(tmp_path / 'b.kicad_pcb', testpoints=False)
    code, res = run_json('testjig.py', b, '--out', tmp_path / 'jig')
    assert code == 1 and res['status'] == 'fail'
    code, res = run_json('testjig.py', b, '--pad', 'J9.1')
    assert code == 2 and res['error']['code'] == 'NO_PAD'
    bad = tmp_path / 'x.kicad_pcb'
    bad.write_text('(kicad_sch)')
    code, res = run_json('testjig.py', bad)
    assert code == 2 and res['error']['code'] == 'BAD_INPUT'
