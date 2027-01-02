"""Tests for led_calc.py (no hardware, no network)."""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import led_calc as lc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "led_calc.py")


def run(*args, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=env)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "led_calc"
    return proc.returncode, data


def calc(**kw):
    o = dict(lc.DEFAULTS)
    o.update(kw)
    return lc.calculate(o)


def test_red_led_3v3_hand_values():
    # Kingbright APT2012SURCK: Vf 1.95 V typ, 2.5 V max at 20 mA; 3.3 V, 5 mA target
    status, _, d, _ = calc(vsupply=3.3, vf=1.95, vf_max=2.5, current=5e-3, tol=0)
    assert d["r_ideal"] == pytest.approx(270.0)
    assert d["r"] == pytest.approx(270.0)
    assert d["current_typ"] == pytest.approx(5e-3)
    assert d["current_min"] == pytest.approx(0.8 / 270)          # 2.96 mA at Vf max
    assert status == "ok"


def test_pick_modes():
    assert lc.pick_resistor(340, "E24", "up") == pytest.approx(360)
    assert lc.pick_resistor(340, "E24", "down") == pytest.approx(330)
    assert lc.pick_resistor(340, "E24", "nearest") == pytest.approx(330)


def test_series_string_and_drive_drop():
    # three LEDs in series from 12 V with 0.2 V lost in the driver
    _, _, d, _ = calc(vsupply=12, vf=1.95, current=10e-3, count=3, v_drive=0.2, tol=0)
    assert d["r_ideal"] == pytest.approx((12 - 0.2 - 3 * 1.95) / 10e-3)


def test_corners_with_supply_and_resistor_tolerance():
    _, _, d, _ = calc(vsupply=5, vsupply_tol=5, vf=3.3, vf_min=3.0, vf_max=4.1,
                      current=5e-3, series="E24", tol=5)
    r = d["r"]
    assert d["current_max"] == pytest.approx((5.25 - 3.0) / (r * 0.95))
    assert d["current_min"] == pytest.approx((4.75 - 4.1) / (r * 1.05))
    assert d["p_resistor_max"] == pytest.approx((5.25 - 3.0) ** 2 / (r * 0.95))


def test_no_headroom_fails():
    status, _, _, _ = calc(vsupply=3.3, vf=3.3, current=5e-3)
    assert status == "fail"


def test_may_not_light_warns():
    status, _, d, _ = calc(vsupply=3.3, vf=3.0, vf_max=3.5, current=2e-3)
    assert d["current_min"] == 0.0 and status == "warn"


def test_cli_pin_limit_fail_and_ok():
    code, data = run_json("--vsupply", "5", "--vf", "1.95", "--current", "20m", "--pin-limit", "8m")
    assert code == 1 and data["status"] == "fail"
    code, data = run_json("--vsupply", "5", "--vf", "1.95", "--current", "5m", "--pin-limit", "8m")
    assert code == 0 and data["status"] == "ok"


def test_cli_total_limit_and_led_max():
    code, data = run_json("--vsupply", "5", "--vf", "1.95", "--current", "10m", "--pins", "8",
                          "--total-limit", "50m")
    assert code == 1
    code, data = run_json("--vsupply", "5", "--vf", "1.95", "--current", "29m", "--if-max", "30m",
                          "--tol", "5", "--pick", "down")
    assert code == 1


def test_cli_resistor_power():
    code, data = run_json("--vsupply", "12", "--vf", "1.95", "--current", "20m", "--p-rating", "0.1")
    assert code == 1
    code, data = run_json("--vsupply", "12", "--vf", "1.95", "--current", "10m", "--p-rating", "0.25")
    assert code == 0


def test_cli_usage_errors():
    assert run_json("--vsupply", "3.3", "--vf", "2")[0] == 2           # no current
    assert run_json("--vsupply", "x", "--vf", "2", "--current", "5m")[0] == 2
    assert run_json("--vsupply", "5", "--vf", "2", "--vf-max", "1.5", "--current", "5m")[0] == 2
    assert run_json("--vsupply", "5", "--vf", "2", "--current", "5m", "--count", "0")[0] == 2


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text('[led_calc]\nseries = "E12"\nvsupply = 3.3\n')
    # (3.3 - 1.95) / 4 mA = 337.5 Ohm: next value up is 390 in E12, 360 in E24
    code, data = run_json("--vf", "1.95", "--current", "4m", cwd=str(tmp_path))
    assert code == 0 and data["details"]["series"] == "E12"
    assert data["details"]["r"] == pytest.approx(390)
    code, data = run_json("--vf", "1.95", "--current", "4m", "--series", "E24", cwd=str(tmp_path))
    assert data["details"]["series"] == "E24" and data["details"]["r"] == pytest.approx(360)


def test_help():
    assert run("--help").returncode == 0
