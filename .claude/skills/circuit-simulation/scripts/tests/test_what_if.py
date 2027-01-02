"""Tests for what_if.py: corners, sensitivity, Monte Carlo, sweeps, caps and specs."""
import json
import math

import pytest

import what_if
from conftest import EXAMPLES, needs_ngspice

DIV = str(EXAMPLES / "divider_adc_corners.cir")
TOLS = ["--tol", "R1V=39k:1%", "--tol", "R2V=10k:1%", "--tol", "VREF=3.3:1%"]


def run(capsys, argv):
    rc = what_if.main(argv + ["--json"])
    data = json.loads(capsys.readouterr().out)
    return rc, data


def divider_code(r1, r2, vref, vin=12.0):
    return vin * r2 / (r1 + r2) / vref * 4096


def test_parse_tol_forms():
    t = what_if.parse_tol("R1=10k:1%")
    assert t["nominal"] == 1e4 and math.isclose(t["abs_tol"], 100.0)
    t = what_if.parse_tol("VOS=0:2m")
    assert t["nominal"] == 0 and math.isclose(t["abs_tol"], 2e-3) and t["rel_tol"] is None
    t = what_if.parse_tol("C1=100n:50ppm")
    assert math.isclose(t["abs_tol"], 100e-9 * 50e-6)
    with pytest.raises(what_if.SpiceError):
        what_if.parse_tol("R1=10k")


def test_parse_sweep_forms():
    name, vals = what_if.parse_sweep("R2=8k:12k:E24", None)
    assert name == "R2" and vals == [8200.0, 9100.0, 10000.0, 11000.0, 12000.0]
    _, vals = what_if.parse_sweep("R2=1k:10k:log:3", None)
    assert [round(v) for v in vals] == [1000, 3162, 10000]
    _, vals = what_if.parse_sweep("R2=10.1k,10.3k", "E96")
    assert vals == [10200.0]


@needs_ngspice
def test_corners_match_hand_worst_case(capsys):
    rc, d = run(capsys, [DIV, "--mode", "corners"] + TOLS)
    assert rc == 0 and d["status"] == "ok"
    det = d["details"]
    assert det["runs"] == 1 + 2 ** 3
    code = det["measures"]["code"]
    lo = divider_code(39e3 * 1.01, 10e3 * 0.99, 3.3 * 1.01)
    hi = divider_code(39e3 * 0.99, 10e3 * 1.01, 3.3 * 0.99)
    assert math.isclose(code["min"], lo, rel_tol=1e-4)
    assert math.isclose(code["max"], hi, rel_tol=1e-4)
    assert code["max_run"]["label"] == "R1V- R2V+ VREF-"
    assert code["min_run"]["label"] == "R1V+ R2V- VREF+"


@needs_ngspice
def test_sensitivity_worst_case_equals_corners(capsys):
    _, d = run(capsys, [DIV, "--mode", "sensitivity"] + TOLS)
    det = d["details"]
    assert det["runs"] == 1 + 2 * 3 + 2 * 4  # nominal, one-at-a-time, 2 per measure
    hi = divider_code(39e3 * 0.99, 10e3 * 1.01, 3.3 * 0.99)
    assert math.isclose(det["measures"]["code"]["max"], hi, rel_tol=1e-4)
    est = det["estimates"]["code"]
    assert math.isclose(est["linear_max"], hi, rel_tol=2e-3)
    assert est["rss_half_span"] < (hi - divider_code(39e3, 10e3, 3.3))
    sens = det["sensitivity"]["code"]
    assert sens["VREF"]["plus"] < 0 < sens["R2V"]["plus"]


@needs_ngspice
def test_montecarlo_reproducible_and_inside_corners(capsys):
    args = [DIV, "--mode", "montecarlo", "--runs", "40", "--seed", "7"] + TOLS
    _, d1 = run(capsys, args)
    _, d2 = run(capsys, args)
    m1, m2 = d1["details"]["measures"]["code"], d2["details"]["measures"]["code"]
    assert m1["min"] == m2["min"] and m1["max"] == m2["max"] and m1["mean"] == m2["mean"]
    lo = divider_code(39e3 * 1.01, 10e3 * 0.99, 3.3 * 1.01)
    hi = divider_code(39e3 * 0.99, 10e3 * 1.01, 3.3 * 0.99)
    assert lo <= m1["min"] and m1["max"] <= hi
    assert abs(m1["mean"] - divider_code(39e3, 10e3, 3.3)) < 3 * m1["std"]


@needs_ngspice
def test_sweep_e24_target(capsys):
    _, d = run(capsys, [DIV, "--mode", "sweep", "--sweep", "R2V=8k:12k:E24", "--target", "code=3300"])
    best = d["details"]["best_for_target"]["code"]
    # code(R2) for the E24 values; the closest to 3300 must be chosen
    cands = {r2: divider_code(39e3, r2, 3.3) for r2 in (8.2e3, 9.1e3, 10e3, 11e3, 12e3)}
    want = min(cands, key=lambda r2: abs(cands[r2] - 3300))
    assert math.isclose(best["values"]["R2V"], want)


@needs_ngspice
def test_snap_and_spec(capsys):
    rc, d = run(capsys, [DIV, "--tol", "R1V=38.9k:1%", "--tol", "R2V=10.1k:1%", "--snap", "E96",
                         "--spec", "vadc=2.3:2.6"])
    assert rc == 0
    snapped = {s["name"]: s["to"] for s in d["details"]["snapped"]}
    assert snapped == {"R1V": 39200.0, "R2V": 10200.0}
    rc, d = run(capsys, [DIV] + TOLS + ["--spec", "code=3000:3100"])
    assert rc == 1 and d["status"] == "fail"


@needs_ngspice
def test_corner_cap_uses_sensitivity(tmp_path, capsys):
    # 12 series resistors; the output divider makes R11 and R12 dominant
    lines = ["ladder", "V1 n0 0 DC 10"]
    for i in range(1, 11):
        lines.append(f"R{i} n{i - 1} n{i} 10")
    lines += ["R11 n10 out 10k", "R12 out 0 10k", ".dc V1 0 10 5",
              ".meas dc vout find v(out) at=10", ".end"]
    net = tmp_path / "ladder.cir"
    net.write_text("\n".join(lines) + "\n")
    tols = []
    for i in range(1, 13):
        tols += ["--tol", f"R{i}={'10k' if i > 10 else '10'}:1%"]
    rc, d = run(capsys, [str(net), "--mode", "corners"] + tols)
    det = d["details"]
    assert d["status"] == "warn"
    assert len(det["corner_params"]) == 10
    assert {"R11", "R12"} <= set(det["corner_params"])
    assert det["runs"] == 1 + 2 * 12 + 2 ** 10
    vmax = 10 * 10.1e3 / (10.1e3 + 9.9e3 + 0)  # R12 +1 %, R11 -1 %, small R at minimum
    assert det["measures"]["vout"]["max"] < vmax


def test_usage_errors(capsys):
    rc, d = run(capsys, [DIV, "--mode", "corners"])
    assert rc == 2 and d["error"]["code"] == "USAGE"
    rc, d = run(capsys, [DIV, "--mode", "sweep"])
    assert rc == 2
