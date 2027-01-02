"""Tests for rc_timing.py (no hardware, no network)."""

import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import rc_timing as rt  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "rc_timing.py")

# TI SN74LVC1G17 at VCC = 3 V: VT+ 1.48-1.92 V, VT- 0.89-1.20 V
LVC17 = ["--vdd", "3.0", "--vt-plus-min", "1.48", "--vt-plus-max", "1.92",
         "--vt-minus-min", "0.89", "--vt-minus-max", "1.20"]


def run(*args, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=env)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "rc_timing"
    return proc.returncode, data


# ----------------------------------------------------------------- RC formulas


def test_charge_to_70_percent():
    # t = RC ln(1/0.3) = 1.204 RC: 10k / 100 nF -> 1.2 ms
    assert rt.t_cross(1e-3, 0.0, 3.3, 0.7 * 3.3) == pytest.approx(1e-3 * math.log(1 / 0.3))


def test_discharge_and_voltage():
    assert rt.t_cross(1.0, 12.0, 0.0, 1.0) == pytest.approx(math.log(12))
    assert rt.v_at(1.0, 0.0, 5.0, 1.0) == pytest.approx(5 * (1 - math.exp(-1)))


def test_threshold_never_reached():
    with pytest.raises(rt.UsageError):
        rt.t_cross(1.0, 0.0, 3.3, 3.3)
    with pytest.raises(rt.UsageError):
        rt.t_cross(1.0, 0.0, 3.3, 4.0)


def test_ramp_tends_to_step_and_lags():
    tau = 10e-3
    step = tau * math.log(3.0 / (3.0 - 1.48))
    assert rt.ramp_cross(10e3, 1e-6, 3.0, 1e-9, 1.48) == pytest.approx(step, rel=1e-4)
    # a slow ramp: the node trails the rail, crossing happens during the ramp
    t = rt.ramp_cross(10e3, 1e-6, 3.0, 20e-3, 1.48)
    k = 3.0 / 20e-3
    assert k * (t - tau * (1 - math.exp(-t / tau))) == pytest.approx(1.48, rel=1e-6)
    assert t < 20e-3


# ----------------------------------------------------------------- CLI: charge / discharge


def test_cli_charge_time_with_tolerance():
    code, data = run_json("charge", "--r", "10k", "--c", "100n", "--vs", "3.3", "--vth", "2.31",
                          "--tol-r", "1", "--tol-c", "10")
    d = data["details"]
    assert code == 0 and d["t"] == pytest.approx(1e-3 * math.log(3.3 / 0.99), rel=1e-6)
    assert d["t_min"] == pytest.approx(d["t"] * 0.99 * 0.9)


def test_cli_solve_r():
    code, data = run_json("charge", "--c", "100n", "--vs", "3.3", "--vth", "1.65", "--t", "1m")
    d = data["details"]
    assert d["ideal"] == pytest.approx(1e-3 / (100e-9 * math.log(2)))
    assert d["r"] == pytest.approx(15e3)                 # nearest E24 to 14.43k


def test_cli_voltage_after_time():
    code, data = run_json("discharge", "--r", "100k", "--c", "10u", "--v0", "12", "--t", "1")
    assert data["details"]["v"] == pytest.approx(12 * math.exp(-1))


# ----------------------------------------------------------------- reset


def test_cli_reset_window_and_tolerance():
    code, data = run_json("reset", "--vdd", "3.0", "--vth-min", "1.48", "--vth-max", "1.92",
                          "--r", "10k", "--c", "1u", "--tol-r", "1", "--tol-c", "10",
                          "--t-min", "50u")
    d = data["details"]
    assert code == 0 and data["status"] == "ok"
    assert d["delay_min"] == pytest.approx(9.9e3 * 0.9e-6 * math.log(3 / 1.52))
    assert d["delay_max"] == pytest.approx(10.1e3 * 1.1e-6 * math.log(3 / 1.08))


def test_cli_reset_too_short_and_slow_ramp():
    code, data = run_json("reset", "--vdd", "3.3", "--vth", "2.3", "--r", "1k", "--c", "10n",
                          "--t-min", "1m")
    assert code == 1
    code, data = run_json("reset", "--vdd", "3.0", "--vth", "1.48", "--r", "10k", "--c", "1u",
                          "--ramp", "20m")
    assert code == 1 and data["details"]["checks"][0]["name"] == "ramp"


def test_cli_reset_size_r():
    code, data = run_json("reset", "--vdd", "3.0", "--vth-min", "1.48", "--vth-max", "1.92",
                          "--c", "1u", "--tol-c", "10", "--tol-r", "1", "--t-min", "5m")
    d = data["details"]
    assert code == 0 and d["delay_min"] >= 5e-3


# ----------------------------------------------------------------- debounce


def test_cli_debounce_design_meets_bounce():
    code, data = run_json("debounce", *LVC17, "--bounce", "5m", "--c", "100n", "--tol-r", "1",
                          "--tol-c", "10")
    d = data["details"]
    assert code == 0 and data["status"] == "ok"
    assert d["release_min"] >= 5e-3 and d["press_min"] >= 5e-3
    # hand check of the release criterion with VT+ min and -tolerance
    assert d["release_min"] == pytest.approx((d["r1"] + d["r2"]) * 0.99 * 100e-9 * 0.9 *
                                             math.log(3.0 / (3.0 - 1.48)))


def test_cli_debounce_check_fails_and_r2_zero_warns():
    code, data = run_json("debounce", *LVC17, "--bounce", "5m", "--c", "100n",
                          "--r-pullup", "10k", "--r-series", "0")
    names = {c["name"]: c["status"] for c in data["details"]["checks"]}
    assert code == 1 and names == {"release": "fail", "press": "warn"}


def test_cli_debounce_needs_thresholds():
    code, data = run_json("debounce", "--vdd", "3", "--bounce", "5m", "--c", "100n")
    assert code == 2


# ----------------------------------------------------------------- NE555


def test_cli_astable_ti_figure_values():
    # component values of TI SLFS022K Figure 6-6: RA 5k, RB 3k, C 0.15 uF
    code, data = run_json("astable", "--ra", "5k", "--rb", "3k", "--c", "150n", "--vcc", "5")
    d = data["details"]
    assert code == 0
    assert d["t_high"] == pytest.approx(0.693 * 8e3 * 150e-9)
    assert d["t_low"] == pytest.approx(0.693 * 3e3 * 150e-9)
    assert d["frequency"] == pytest.approx(1.44 / (11e3 * 150e-9))
    assert d["duty_high"] == pytest.approx(8 / 11)


def test_cli_astable_design_and_duty_limit():
    code, data = run_json("astable", "--f", "1k", "--duty", "0.6", "--c", "100n", "--vcc", "12")
    d = data["details"]
    assert code == 0
    assert d["frequency"] == pytest.approx(1e3, rel=0.03)
    assert d["duty_high"] == pytest.approx(0.6, abs=0.02)
    assert run_json("astable", "--f", "1k", "--duty", "0.4", "--c", "100n")[0] == 2


def test_cli_555_limits():
    assert run_json("astable", "--ra", "1k", "--rb", "10k", "--c", "10n", "--vcc", "3.3")[0] == 1
    assert run_json("astable", "--ra", "2M", "--rb", "2M", "--c", "1u", "--vcc", "5")[0] == 1
    code, data = run_json("astable", "--ra", "2M", "--rb", "2M", "--c", "1u", "--vcc", "9")
    assert code == 0 and data["status"] == "warn"
    code, data = run_json("astable", "--ra", "1k", "--rb", "1k", "--c", "1n", "--vcc", "5")
    assert data["status"] == "warn"                       # above 100 kHz


def test_cli_mono():
    code, data = run_json("mono", "--ra", "100k", "--c", "10u", "--vcc", "5", "--tol-c", "10")
    d = data["details"]
    assert code == 0 and d["tw"] == pytest.approx(1.1 * 100e3 * 10e-6)
    assert d["tw_max"] == pytest.approx(d["tw"] * 1.1)
    code, data = run_json("mono", "--tw", "1", "--c", "10u", "--vcc", "5")
    assert data["details"]["ra"] == pytest.approx(91e3)


def test_cli_usage_errors():
    assert run_json("charge", "--r", "10k")[0] == 2
    assert run_json("charge", "--r", "x", "--c", "1u", "--vs", "3", "--vth", "1")[0] == 2
    assert run_json("reset", "--vdd", "3", "--r", "10k", "--c", "1u")[0] == 2   # no threshold


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text('[rc_timing]\nseries = "E12"\ntol_c = 10\n')
    code, data = run_json("charge", "--c", "100n", "--vs", "3.3", "--vth", "1.65", "--t", "1m",
                          cwd=str(tmp_path))
    assert data["details"]["series"] == "E12" and data["details"]["r"] == pytest.approx(15e3)
    code, data = run_json("charge", "--c", "100n", "--vs", "3.3", "--vth", "1.65", "--t", "1m",
                          "--series", "E96", cwd=str(tmp_path))
    assert data["details"]["series"] == "E96" and data["details"]["r"] == pytest.approx(14.3e3)


def test_help():
    assert run("--help").returncode == 0
    for mode in ("charge", "reset", "debounce", "astable", "mono"):
        assert run(mode, "--help").returncode == 0
