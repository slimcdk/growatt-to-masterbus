"""Tests for crystal_caps.py (no hardware, no network)."""

import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import crystal_caps as cc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "crystal_caps.py")
P = 1e-12


def run(*args, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=env)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "crystal_caps"
    return proc.returncode, data


# ----------------------------------------------------------------- AN2867 formulas


def test_load_formula_an2867_example():
    # AN2867 3.3: CL 15 pF, Cs 5 pF -> CL1 = CL2 = 20 pF
    assert cc.equal_cap(15 * P, 5 * P) == pytest.approx(20 * P)
    assert cc.series_load(20 * P, 20 * P, 5 * P) == pytest.approx(15 * P)


def test_gm_crit_an2867_example():
    # AN2867 3.4: 8 MHz, ESR 80 Ohm, C0 7 pF, CL 10 pF -> 0.23 mA/V; gm 25 mA/V -> ~107
    g = cc.gm_crit(80, 8e6, 7 * P, 10 * P)
    assert g == pytest.approx(0.2337e-3, rel=1e-3)
    assert 25e-3 / g == pytest.approx(107, rel=0.01)


def test_rext_an2867_example():
    # AN2867 3.5.3: 8 MHz, CL2 15 pF -> about 1326 Ohm
    assert cc.rext_start(8e6, 15 * P) == pytest.approx(1326, rel=1e-3)


def test_rext_adds_to_esr():
    assert cc.gm_crit(80, 8e6, 7 * P, 10 * P, rext=80) == pytest.approx(
        2 * cc.gm_crit(80, 8e6, 7 * P, 10 * P))


def test_drive_level_formula():
    d = cc.drive_level(50.0, 8e6, 1.0, 20 * P, 5 * P, 1 * P)
    ctot = 20 * P + 2.5 * P + 1 * P
    assert d["ctot"] == pytest.approx(ctot)
    assert d["dl"] == pytest.approx(50.0 * (math.pi * 8e6 * ctot * 1.0) ** 2 / 2)


def test_pulling_table2_crystal():
    # AN2867 Table 2: Cm 0.027 pF, C0 5.57 pF; at CL 10 pF Fp is 867 ppm above Fs
    # (7 995 695 Hz vs 7 988 768 Hz)
    cm, c0 = 0.027 * P, 5.57 * P
    assert (1 + cm / (2 * (c0 + 10 * P)) - 1) * 1e6 == pytest.approx(
        (7995695 / 7988768 - 1) * 1e6, rel=1e-3)
    s = cc.pullability_ppm_per_pf(cm, c0, 10 * P)
    assert s == pytest.approx(0.027 / (2 * 15.57 ** 2) * 1e6)
    # small load errors: the Fp shift matches -pullability x dCL
    assert cc.shift_ppm(cm, c0, 10 * P, 10.1 * P) == pytest.approx(-s * 0.1, rel=0.02)


def test_pick_caps_32k_example():
    # computed: CL 12.5 pF, stray 3 pF -> 19 pF ideal, E12 18 pF gives 12 pF
    p = cc.pick_caps(12.5 * P, 3 * P, "E12")
    assert p["ideal"] == pytest.approx(19 * P)
    assert p["equal"]["c1"] == pytest.approx(18 * P)
    assert p["equal"]["cl"] == pytest.approx(12 * P)
    assert abs(p["pairs"][0]["error_pf"]) <= abs(p["equal"]["error_pf"])


def test_pick_caps_impossible():
    assert cc.pick_caps(6 * P, 7 * P, "E12")["equal"] is None


# ----------------------------------------------------------------- CLI


def test_cli_design_with_stray():
    code, data = run_json("--cl", "15p", "--cstray", "5p", "--c-series", "E24")
    assert code == 0 and data["status"] == "ok"
    assert data["details"]["picks"]["given"]["equal"]["c1"] == pytest.approx(20 * P)


def test_cli_stray_range_warns():
    code, data = run_json("--cl", "10p")
    assert code == 0 and data["status"] == "warn"
    assert set(data["details"]["picks"]) == {"low", "mid", "high"}


def test_cli_gain_margin_ok_and_fail():
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80",
                          "--c0", "7p", "--gm", "25m")
    assert code == 0 and data["details"]["gain_margin"] == pytest.approx(107, rel=0.01)
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80",
                          "--c0", "7p", "--gm", "1m")
    assert code == 1 and data["status"] == "fail"


def test_cli_gm_crit_max():
    # AN2867: STM32G0 HSE Gm_crit_max 1.5 mA/V accepts the 8 MHz example crystal
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80",
                          "--c0", "7p", "--gm-crit-max", "1.5m")
    assert code == 0
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80",
                          "--c0", "7p", "--gm-crit-max", "0.1m")
    assert code == 1


def test_cli_drive_level_fail_suggests_rext():
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80",
                          "--c0", "7p", "--gm", "25m", "--vpp", "3", "--cprobe", "1p",
                          "--dl-max", "10u")
    assert code == 1
    d = data["details"]["drive"]
    assert d["rext_suggested"] == pytest.approx(1 / (2 * math.pi * 8e6 * 10 * P), rel=1e-6)


def test_cli_check_user_pair():
    code, data = run_json("--cl", "10p", "--c1", "15p", "--c2", "15p", "--cstray", "3p")
    assert code == 0
    assert data["details"]["chosen"]["cl_effective"]["given"] == pytest.approx(10.5 * P)


def test_cli_usage_errors():
    assert run_json()[0] == 2                                   # no --cl
    assert run_json("--cl", "18")[0] == 2                       # bare number: 18 F
    assert run_json("--cl", "10p", "--freq", "8M")[0] == 2      # incomplete model
    assert run_json("--cl", "10p", "--cstray", "5p", "--freq", "8M", "--esr", "80", "--c0", "7p",
                    "--vpp", "2")[0] == 2                       # no probe capacitance
    assert run_json("--cl", "10p", "--c1", "15p")[0] == 2       # one capacitor only
    assert run_json("--cl", "10p", "--gm", "25m")[0] == 2       # gm without the crystal data


def test_cli_pulling_needs_only_c0_and_cm():
    # AN2867 Table 2 crystal: Cm 0.027 pF, C0 5.57 pF; at CL 10 pF about 55.7 ppm/pF
    code, data = run_json("--cl", "10p", "--cstray", "5p", "--c0", "5.57p", "--cm", "0.027p")
    assert code == 0
    assert data["details"]["pulling"]["ppm_per_pf"] == pytest.approx(55.69, rel=1e-3)


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text('[crystal_caps]\nc_series = "E24"\ncstray = "5p"\n')
    code, data = run_json("--cl", "15p", cwd=str(tmp_path))
    assert code == 0 and data["details"]["series"] == "E24"
    assert data["details"]["picks"]["given"]["equal"]["c1"] == pytest.approx(20 * P)
    code, data = run_json("--cl", "15p", "--c-series", "E12", cwd=str(tmp_path))
    assert data["details"]["series"] == "E12"


def test_help():
    assert run("--help").returncode == 0
