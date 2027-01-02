"""Tests for trace_calc.py. Run from the plugin root:
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider skills/engineering-calculators/scripts/tests
"""

import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import trace_calc as tc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "trace_calc.py")
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


# ------------------------------------------------------------------ IPC-2221 formula


def test_hand_calculation_1a_external():
    # A = (1 / (0.048 * 10^0.44))^(1/0.725) mil^2, W = A / 1.378 mil
    area = (1.0 / (0.048 * 10 ** 0.44)) ** (1 / 0.725)
    assert tc.ipc2221_area_mil2(1.0, 10.0, tc.K_EXTERNAL) == pytest.approx(area)
    assert area / 1.378 * 0.0254 == pytest.approx(0.30, abs=0.005)


# power-and-thermal.md Table A (IPC-2221 widths in mm, computed there with the same formula)
TABLE_A = [
    ("1oz", "external", 10, [0.30, 0.78, 1.37, 2.77, 7.2]),
    ("1oz", "external", 20, [0.20, 0.51, 0.90, 1.82, 4.7]),
    ("1oz", "internal", 10, [0.78, 2.03, 3.56, 7.2, 18.7]),
    ("1oz", "internal", 20, [0.51, 1.33, 2.33, 4.7, 12.3]),
    ("2oz", "external", 10, [0.15, 0.39, 0.68, 1.38, 3.6]),
    ("2oz", "internal", 20, [0.26, 0.67, 1.17, 2.4, 6.1]),
]
CURRENTS = [1, 2, 3, 5, 10]


@pytest.mark.parametrize("copper,layer,dt,widths", TABLE_A)
def test_matches_power_and_thermal_table_a(copper, layer, dt, widths):
    cu_um, _ = tc.parse_copper(copper)
    for amps, expect in zip(CURRENTS, widths):
        area = tc.ipc2221_area_mil2(amps, dt, tc.k_for(layer))
        width_mm = area / (cu_um / 1000 / 0.0254) * 0.0254
        tol = 0.006 if expect < 1 else 0.051
        assert width_mm == pytest.approx(expect, abs=tol), (copper, layer, dt, amps)


# power-and-thermal.md Table B (IPC-2152 no-plane widths in mm)
TABLE_B = [
    ("1oz", 10, [0.29, 1.0, 2.1, 5.3, 18.6]),
    ("1oz", 20, [0.16, 0.55, 1.13, 2.8, 9.5]),
    ("2oz", 10, [0.14, 0.50, 1.05, 2.65, 9.3]),
    ("2oz", 20, [0.08, 0.28, 0.56, 1.39, 4.7]),
]


@pytest.mark.parametrize("copper,dt,widths", TABLE_B)
def test_conservative_width_covers_ipc2152_table_b(copper, dt, widths):
    for amps, ipc2152 in zip(CURRENTS, widths):
        code, data = run_json("width", "--current", str(amps), "--temp-rise", str(dt),
                              "--copper", copper, "--layer", "external")
        assert code == 0
        assert data["details"]["result"]["conservative_width_mm"] >= ipc2152


def test_current_is_inverse_of_width():
    area = tc.ipc2221_area_mil2(4.2, 15.0, tc.K_INTERNAL)
    assert tc.ipc2221_current_a(area, 15.0, tc.K_INTERNAL) == pytest.approx(4.2)


def test_copper_parsing():
    assert tc.parse_copper("1oz")[0] == pytest.approx(35.0, abs=0.01)
    assert tc.parse_copper("0.5oz")[0] == pytest.approx(17.5, abs=0.01)
    assert tc.parse_copper("35um")[0] == pytest.approx(35.0)
    assert tc.parse_copper("0.035mm")[0] == pytest.approx(35.0)
    assert tc.parse_copper("1.378mil")[0] == pytest.approx(35.0, abs=0.01)
    for bad in ("abc", "2kg", "0um", "5mm"):
        with pytest.raises(tc.UsageError):
            tc.parse_copper(bad)


# ------------------------------------------------------------------ resistance


def test_resistance_hand_calculation():
    # 100 mm x 1 mm x 35 um at 20 degC: 1.7241e-5 ohm*mm * 100 / 0.035 mm^2
    r = tc.trace_resistance_ohm(100.0, 1.0, 35.0, 20.0)
    assert r == pytest.approx(1.7241e-5 * 100 / 0.035)
    assert r * 1000 == pytest.approx(49.26, abs=0.01)


def test_temperature_law_matches_234_5_rule():
    # NBS Handbook 100: R proportional to (234.5 + t) for 100 % conductivity copper
    for temp in (0.0, 60.0, 100.0, 150.0):
        ratio = tc.resistivity_ohm_mm(temp) / tc.resistivity_ohm_mm(20.0)
        assert ratio == pytest.approx((234.5 + temp) / 254.5, rel=2e-4)


def test_cli_resistance_drop_and_power():
    code, data = run_json("resistance", "--length", "120", "--width", "0.4", "--copper", "1oz",
                          "--temperature", "60", "--current", "2")
    r = data["details"]["result"]
    assert code == 0 and data["status"] == "ok"
    expect = 1.7241e-5 * (1 + 0.00393 * 40) * 120 / (0.4 * tc.parse_copper("1oz")[0] / 1000)
    assert r["resistance_ohm"] == pytest.approx(expect)
    assert r["voltage_drop_v"] == pytest.approx(2 * expect)
    assert r["power_w"] == pytest.approx(4 * expect)
    assert r["squares"] == pytest.approx(300)


def test_resistance_warns_outside_linear_range():
    code, data = run_json("resistance", "--length", "10", "--width", "1", "--copper", "1oz",
                          "--temperature", "250")
    assert code == 0 and data["status"] == "warn"


# ------------------------------------------------------------------ vias


def test_via_thermal_resistance_ti_an2020_example():
    # TI AN-2020 table 1: drill radius 6 mil, plating 0.5 oz (0.00175 cm), 65 mil board,
    # lambda_cu 4 W/(cm degC) -> 261 degC/W
    code, data = run_json("via", "--drill", "12mil", "--plating", "17.5um",
                          "--board-thickness", "65mil")
    assert code == 0
    assert data["details"]["result"]["thermal_resistance_per_via_c_per_w"] == \
        pytest.approx(261, abs=1)


def test_via_matches_power_and_thermal_section_3():
    # power-and-thermal.md 3.1 uses A = pi t (d + t): 0.3 mm, 18 um -> 28 mil^2, 1.5 A at
    # 10 degC and 2.0 A at 20 degC; 25 um -> 40 mil^2, 1.9 A / 2.6 A; 25 um, 1.6 mm -> 1.1 mOhm
    code, data = run_json("via", "--finished-hole", "0.3", "--plating", "18um",
                          "--board-thickness", "1.6", "--temp-rise", "10")
    r = data["details"]["result"]
    assert r["barrel_area_mil2"] == pytest.approx(28, abs=0.5)
    assert r["current_capacity_per_via_a"] == pytest.approx(1.5, abs=0.05)
    code, data = run_json("via", "--finished-hole", "0.3", "--plating", "25um",
                          "--board-thickness", "1.6", "--temp-rise", "20")
    r = data["details"]["result"]
    assert r["barrel_area_mil2"] == pytest.approx(40, abs=0.5)
    assert r["current_capacity_per_via_a"] == pytest.approx(2.6, abs=0.05)
    assert r["resistance_per_via_mohm"] == pytest.approx(1.1, abs=0.05)


def test_drilled_area_is_smaller_than_finished():
    drilled = tc.via_area_mm2(0.3, 0.018, "drilled")
    finished = tc.via_area_mm2(0.3, 0.018, "finished")
    assert drilled == pytest.approx(math.pi * 0.018 * 0.282)
    assert finished == pytest.approx(math.pi * 0.018 * 0.318)
    assert drilled < finished


def test_via_parallel_count_divides_r_and_theta():
    code, data = run_json("via", "--drill", "0.3", "--board-thickness", "1.6", "--count", "4")
    r = data["details"]["result"]
    assert r["resistance_total_mohm"] == pytest.approx(r["resistance_per_via_mohm"] / 4)
    assert r["thermal_resistance_total_c_per_w"] == \
        pytest.approx(r["thermal_resistance_per_via_c_per_w"] / 4)


def test_via_default_plating_is_jlcpcb_18um():
    code, data = run_json("via", "--drill", "0.3", "--board-thickness", "1.6")
    assert data["details"]["inputs"]["plating_mm"] == pytest.approx(0.018)
    assert data["details"]["sources_of_inputs"]["plating"] == "default"


def test_via_overload_fails():
    code, data = run_json("via", "--drill", "0.3", "--board-thickness", "1.6", "--temp-rise",
                          "10", "--count", "2", "--current", "5")
    assert code == 1 and data["status"] == "fail"


def test_via_one_per_amp_warning():
    code, data = run_json("via", "--drill", "0.4", "--plating", "25um", "--board-thickness",
                          "1.6", "--temp-rise", "30", "--count", "2", "--current", "3")
    assert code == 0 and data["status"] == "warn"
    assert any("1 via per amp" in w for w in data["details"]["warnings"])


def test_via_current_needs_temp_rise():
    code, data = run_json("via", "--drill", "0.3", "--board-thickness", "1.6", "--current", "1")
    assert code == 2 and data["error"]["code"] == "MISSING_PARAMETER"


def test_via_needs_exactly_one_hole():
    code, data = run_json("via", "--drill", "0.3", "--finished-hole", "0.3",
                          "--board-thickness", "1.6")
    assert code == 2
    code, data = run_json("via", "--board-thickness", "1.6")
    assert code == 2


def test_via_plating_too_thick():
    code, data = run_json("via", "--drill", "0.1", "--plating", "60um", "--board-thickness",
                          "1.6")
    assert code == 2 and data["error"]["code"] == "BAD_GEOMETRY"


# ------------------------------------------------------------------ CLI


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=ENV)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "trace_calc"
    return proc.returncode, data


def test_cli_width_external_warns_about_ipc2152():
    code, data = run_json("width", "--current", "3", "--temp-rise", "10", "--copper", "1oz",
                          "--layer", "external")
    r = data["details"]["result"]
    assert code == 0 and data["status"] == "warn"
    assert r["width_mm"] == pytest.approx(1.37, abs=0.01)
    assert r["conservative_width_mm"] == pytest.approx(3.56, abs=0.01)


def test_cli_width_small_current_ok():
    code, data = run_json("width", "--current", "0.5", "--temp-rise", "10", "--copper", "1oz",
                          "--layer", "internal")
    assert code == 0 and data["status"] == "ok" and data["error"] is None


def test_cli_current_with_load():
    code, data = run_json("current", "--width", "0.5", "--temp-rise", "20", "--copper", "35um",
                          "--layer", "internal", "--load", "1.5")
    assert code == 1 and data["status"] == "fail"
    code, data = run_json("current", "--width", "0.5", "--temp-rise", "20", "--copper", "35um",
                          "--layer", "internal", "--load", "0.5")
    assert code == 0


def test_cli_missing_parameters():
    code, data = run_json("width", "--current", "3", "--temp-rise", "10")
    assert code == 2 and data["error"]["code"] == "MISSING_PARAMETER"
    assert "--copper" in data["summary"] and "--layer" in data["summary"]


def test_cli_bad_values():
    code, data = run_json("width", "--current", "-1", "--temp-rise", "10", "--copper", "1oz",
                          "--layer", "external")
    assert code == 2
    code, data = run_json("resistance", "--length", "10x", "--width", "1", "--copper", "1oz")
    assert code == 2


def test_cli_usage_error_is_json():
    code, data = run_json("width", "--bogus", "1")
    assert code == 2 and data["status"] == "error"


def test_cli_no_command():
    code, data = run_json()
    assert code == 2


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text(
        "[trace_calc]\ncopper = \"2oz\"\nlayer = \"internal\"\ntemp_rise = 20\nfoo = 1\n")
    code, data = run_json("width", "--current", "3", cwd=str(tmp_path))
    d = data["details"]
    assert code == 0 and d["inputs"]["layer"] == "internal"
    assert d["sources_of_inputs"]["copper"].startswith("boulder.toml")
    assert any("foo" in n for n in d["notes"])
    code, data = run_json("width", "--current", "3", "--copper", "1oz", cwd=str(tmp_path))
    assert data["details"]["inputs"]["copper_um"] == pytest.approx(35.0, abs=0.01)


def test_mini_toml_reader():
    text = "[other]\ncopper = 1\n[trace_calc]\ncopper = \"1oz\" # c\ntemp_rise = 10\nx = true\n"
    vals = tc.mini_toml_section(text, "trace_calc")
    assert vals == {"copper": "1oz", "temp_rise": 10, "x": True}


def test_human_output_and_help():
    proc = run("width", "--current", "1", "--temp-rise", "10", "--copper", "1oz", "--layer",
               "external")
    assert proc.returncode == 0 and "IPC-2221 width" in proc.stdout
    proc = run("--help")
    assert proc.returncode == 0 and "IPC-2221" in proc.stdout
    proc = run("via", "--help")
    assert proc.returncode == 0 and "--finished-hole" in proc.stdout


def test_json_flag_before_command():
    proc = run("--json", "width", "--current", "1", "--temp-rise", "10", "--copper", "1oz",
               "--layer", "external")
    data = json.loads(proc.stdout)
    assert proc.returncode == 0 and data["action"] == "trace_calc"
