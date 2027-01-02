"""Tests for mosfet_calc.py. Run from the plugin root:
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider skills/engineering-calculators/scripts/tests
"""

import json
import os
import subprocess
import sys

import pytest

sys.dont_write_bytecode = True  # keep the plugin free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import mosfet_calc as mc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "mosfet_calc.py")


def run_json(argv, capsys):
    code = mc.main(list(argv) + ["--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_formulas():
    # ROHM: 0.5 x Vin x Io x (tr + tf) x fsw; Qg x Vgs x f
    assert mc.switching_loss(24, 6, 15e-9, 10e-9, 300e3) == pytest.approx(0.54)
    assert mc.gate_drive_loss(22e-9, 10, 300e3) == pytest.approx(0.066)


def test_gate_times_from_charge():
    gt = mc.gate_times(qgd=6e-9, qgs2=2e-9, vdrive=10, vplateau=3.2, r_on=7.9, r_off=6.9)
    assert gt["ig_on_plateau_a"] == pytest.approx(6.8 / 7.9)
    assert gt["t_r_s"] == pytest.approx(8e-9 / (6.8 / 7.9))
    assert gt["t_f_s"] == pytest.approx(8e-9 / (3.2 / 6.9))
    # with V_th the Q_gs2 part uses the mean of V_th and the plateau (SLUA618A)
    gt2 = mc.gate_times(6e-9, 2e-9, 10, 3.2, 7.9, 6.9, vth=2.0)
    assert gt2["t_r_s"] == pytest.approx(2e-9 / ((10 - 2.6) / 7.9) + 6e-9 / (6.8 / 7.9))
    with pytest.raises(mc.UsageError):
        mc.gate_times(6e-9, 2e-9, 3.0, 3.2, 7.9, 6.9)


def test_conduction_only_with_factor(capsys):
    code, r = run_json(["--id", "4", "--rdson", "12m", "--rdson-factor", "1.5", "--ta", "50",
                        "--theta-ja", "40"], capsys)
    res = r["details"]["results"]
    assert res["losses_w"]["conduction_w"] == pytest.approx(0.288)
    assert res["tj_c"] == pytest.approx(50 + 0.288 * 40)
    assert code == 0


def test_requires_rdson_temperature_info(capsys):
    code, r = run_json(["--id", "4", "--rdson", "12m"], capsys)
    assert code == 2 and r["error"]["code"] == "MISSING_PARAMETER"


def test_tc_iteration_matches_closed_form(capsys):
    code, r = run_json(["--id", "6", "--duty", "0.42", "--rdson", "8m", "--rdson-tc", "0.6",
                        "--vds", "24", "--fsw", "300k", "--tr", "15n", "--tf", "10n",
                        "--ta", "60", "--theta-ja", "35", "--tj-max", "150"], capsys)
    a = 36 * 0.008 * 0.42
    tcoef, th, pf = 0.006, 35.0, 0.54
    tj = (60 + th * (pf + a * (1 - 25 * tcoef))) / (1 - th * a * tcoef)
    assert r["details"]["results"]["tj_c"] == pytest.approx(tj, abs=1e-3)
    assert code == 0


def test_thermal_runaway(capsys):
    code, r = run_json(["--id", "30", "--rdson", "20m", "--rdson-tc", "1", "--ta", "60",
                        "--theta-ja", "80"], capsys)
    assert code == 1 and r["status"] == "fail"


def test_gate_charge_switching_and_internal_share(capsys):
    code, r = run_json(["--id", "6", "--duty", "0.42", "--rdson", "8m", "--rdson-factor", "1.6",
                        "--vds", "24", "--fsw", "300k", "--qgd", "6n", "--qgs2", "2n",
                        "--vplateau", "3.2", "--vdrive", "10", "--rdrv-on", "2", "--rdrv-off", "1",
                        "--rg", "4.7", "--rg-int", "1.2", "--qg", "22n"], capsys)
    res = r["details"]["results"]
    t_r, t_f = 8e-9 / (6.8 / 7.9), 8e-9 / (3.2 / 6.9)
    assert res["losses_w"]["switching_w"] == pytest.approx(0.5 * 24 * 6 * (t_r + t_f) * 300e3)
    share = 0.5 * (1.2 / 7.9 + 1.2 / 6.9)
    assert res["gate_power_in_mosfet_w"] == pytest.approx(0.066 * share)
    assert res["gate_drive_power_w"] == pytest.approx(0.066)
    assert res["dominant_loss"] == "switching_w"


def test_gate_current_for_target_time(capsys):
    code, r = run_json(["--qgd", "6n", "--qgs2", "2n", "--t-switch", "20n"], capsys)
    assert r["details"]["results"]["gate_current_for_t_switch_a"] == pytest.approx(0.4)
    assert code == 0


def test_dead_time_loss(capsys):
    code, r = run_json(["--id", "5", "--rdson", "5m", "--rdson-factor", "1.4", "--fsw", "500k",
                        "--dead-time", "40n", "--vsd", "0.8"], capsys)
    assert r["details"]["results"]["losses_w"]["dead_time_w"] == pytest.approx(0.8 * 5 * 40e-9 * 500e3)


def test_factor_temperature_warning(capsys):
    code, r = run_json(["--id", "10", "--rdson", "10m", "--rdson-factor", "1.2", "--factor-temp",
                        "75", "--ta", "60", "--theta-ja", "40"], capsys)
    # P = 100 x 0.012 = 1.2 W -> Tj 108 C, above the 75 C where the factor was read
    assert r["status"] == "warn" and code == 0


def test_switching_needs_vds_and_fsw(capsys):
    code, r = run_json(["--id", "5", "--rdson", "5m", "--rdson-factor", "1", "--tr", "10n",
                        "--tf", "10n"], capsys)
    assert code == 2


def test_tj_limit_fail(capsys):
    code, r = run_json(["--id", "10", "--rdson", "10m", "--rdson-factor", "1.5", "--ta", "85",
                        "--theta-ja", "60", "--tj-max", "150"], capsys)
    assert code == 1


def test_cli_json_and_help(tmp_path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    out = subprocess.run([sys.executable, SCRIPT, "--id", "2", "--rdson", "10m", "--rdson-factor",
                          "1.3", "--json"], capture_output=True, text=True, cwd=tmp_path, env=env)
    obj = json.loads(out.stdout)
    assert out.returncode == 0 and obj["action"] == "mosfet_calc"
    assert set(obj) == {"status", "action", "summary", "details", "error"}
    hlp = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True,
                         cwd=tmp_path, env=env)
    assert hlp.returncode == 0 and "SLUA618A" in hlp.stdout


def test_boulder_toml(tmp_path, monkeypatch, capsys):
    (tmp_path / "boulder.toml").write_text("[mosfet_calc]\nrdson = \"12m\"\nrdson_factor = 1.5\n")
    monkeypatch.chdir(tmp_path)
    code, r = run_json(["--id", "4"], capsys)
    assert r["details"]["results"]["total_w"] == pytest.approx(0.288)
