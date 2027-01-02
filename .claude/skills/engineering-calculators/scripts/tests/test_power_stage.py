"""Tests for power_stage.py. Run from the plugin root:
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

import power_stage as ps  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "power_stage.py")


def run_json(argv, capsys):
    code = ps.main(list(argv) + ["--json"])
    out = capsys.readouterr().out
    return code, json.loads(out)


@pytest.fixture(autouse=True)
def _no_project_file(tmp_path, monkeypatch):
    # keep a boulder.toml in a parent folder of the test run from leaking in
    monkeypatch.chdir(tmp_path)


# ----------------------------------------------------------------- buck formulas


def test_buck_tps54202_design_example(capsys):
    # TI TPS54202 datasheet, 8-28 V to 5 V / 2 A at 500 kHz, K_IND 0.3: L_min 13.7 uH,
    # 15 uH chosen, 30 mV ripple -> C_out 4.56 uF and ESR max 54.8 mohm; Cin RMS = Iout/2.
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--ripple-ratio", "0.3", "--inductance", "15u",
                        "--vripple", "30m"], capsys)
    res = r["details"]["results"]
    assert code == 0 and r["status"] in ("ok", "warn")
    assert res["inductance_for_ratio_h"] == pytest.approx(13.69e-6, rel=1e-3)
    assert res["cout_min_ripple_f"] == pytest.approx(4.56e-6, rel=2e-3)
    assert res["esr_max_ohm"] == pytest.approx(54.8e-3, rel=2e-3)
    assert res["cin_rms_a"] == pytest.approx(1.0)


def test_buck_tps54560_design_example(capsys):
    # TI TPS54560 datasheet example: 7-60 V to 5 V / 5 A, 400 kHz, 7.2 uH:
    # ripple 1.591 A, peak 5.797 A, Cin RMS 2.26 A at 7 V, C_out 19.9 uF for 25 mV,
    # ESR < 15.7 mohm, input ripple 355 mV with 8.8 uF, Vin(min) 5.71 V at D_max 0.99.
    code, r = run_json(["buck", "--vin-min", "7", "--vin-max", "60", "--vout", "5", "--iout", "5",
                        "--fsw", "400k", "--inductance", "7.2u", "--vripple", "25m",
                        "--vin-ripple", "355m", "--dmax", "0.99", "--rdc", "11.3m",
                        "--rdson-hs", "0.12", "--vf", "0.5", "--ton-min", "135n"], capsys)
    res = r["details"]["results"]
    assert res["ripple_a_at_vin_max"] == pytest.approx(1.591, rel=1e-3)
    assert res["inductor_peak_a"] == pytest.approx(5.797, rel=1e-3)
    assert res["cin_rms_a_at_vin_min"] == pytest.approx(2.26, rel=2e-3)
    assert res["cin_rms_a"] == pytest.approx(2.5)  # D = 0.5 lies inside 7-60 V (at 10 V)
    assert res["cout_min_ripple_f"] == pytest.approx(19.9e-6, rel=2e-3)
    assert res["esr_max_ohm"] == pytest.approx(15.7e-3, rel=3e-3)
    assert res["cin_min_f"] == pytest.approx(8.8e-6, rel=3e-3)
    assert res["vin_min_required_v"] == pytest.approx(5.71, abs=0.005)
    assert code == 0


def test_buck_rms_formula():
    assert ps.inductor_rms(2.0, 0.6) == pytest.approx((4 + 0.36 / 12) ** 0.5)


def test_cin_rms_worst_case_outside_half_duty():
    # D range 0.1..0.25 never reaches 0.5: worst at D = 0.25
    assert ps.buck_cin_rms(4.0, 16.0, 40.0, 4.0) == pytest.approx(4.0 * (0.25 * 0.75) ** 0.5)


def test_buck_min_on_time_fails_at_high_vin_low_vout(capsys):
    # 48 V to 1.2 V at 2 MHz: t_on = 1.2 / (48 x 2 MHz) = 12.5 ns, far below 100 ns
    code, r = run_json(["buck", "--vin-min", "36", "--vin-max", "48", "--vout", "1.2", "--iout", "1",
                        "--fsw", "2M", "--ton-min", "100n"], capsys)
    assert code == 1 and r["status"] == "fail"
    res = r["details"]["results"]
    assert res["t_on_min_actual_s"] == pytest.approx(12.5e-9)
    assert res["fsw_max_for_ton_hz"] == pytest.approx(250e3)
    names = [c["name"] for c in r["details"]["checks"] if c["status"] == "fail"]
    assert "minimum on-time" in names


def test_buck_dropout_fail(capsys):
    code, r = run_json(["buck", "--vin-min", "5.2", "--vin-max", "12", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--toff-min", "200n", "--rdc", "30m", "--rdson-hs", "80m"],
                       capsys)
    # D_max = 1 - 200 ns x 500 kHz = 0.9 -> Vin(min) = (5 + 0.06) / 0.9 + 0.16 = 5.782 V
    assert r["details"]["results"]["vin_min_required_v"] == pytest.approx(5.06 / 0.9 + 0.16)
    assert code == 1


def test_buck_inductor_checks(capsys):
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--inductance", "15u", "--isat", "2.0",
                        "--irms-rating", "3"], capsys)
    fails = {c["name"] for c in r["details"]["checks"] if c["status"] == "fail"}
    assert "inductor saturation" in fails and code == 1
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--inductance", "15u", "--isat", "3", "--ilim-max", "4",
                        "--irms-rating", "3"], capsys)
    st = {c["name"]: c["status"] for c in r["details"]["checks"]}
    assert st["inductor saturation"] == "pass" and st["Isat vs current limit"] == "warn"
    assert code == 0 and r["status"] == "warn"


def test_buck_current_limit_eq3(capsys):
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--inductance", "15u", "--ilim-min", "2.2"], capsys)
    ripple = 5 * 23 / (28 * 15e-6 * 500e3)
    assert r["details"]["results"]["iout_max_ic_a"] == pytest.approx(2.2 - ripple / 2)
    assert code == 1


def test_buck_esr_eats_budget(capsys):
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--inductance", "15u", "--vripple", "10m", "--esr", "50m"],
                       capsys)
    assert code == 1 and r["details"]["results"]["cout_min_ripple_f"] is None


def test_buck_cout_with_esr_budget():
    # 0.5 A ripple, 1 MHz, 20 mV target, 10 mohm ESR: 5 mV for ESR, 15 mV for C
    assert ps.cout_for_ripple(0.5, 1e6, 0.02, 0.01) == pytest.approx(0.5 / (8 * 1e6 * 0.015))


def test_buck_load_step_eq14(capsys):
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k", "--inductance", "15u", "--istep", "1", "--vovershoot",
                        "0.1"], capsys)
    assert r["details"]["results"]["cout_min_overshoot_f"] == pytest.approx(15e-6 * 1 / (2 * 5 * 0.1))


def test_buck_default_inductor_is_e12(capsys):
    code, r = run_json(["buck", "--vin-min", "8", "--vin-max", "28", "--vout", "5", "--iout", "2",
                        "--fsw", "500k"], capsys)
    assert r["details"]["results"]["inductance_h"] == pytest.approx(15e-6)
    assert any("E12" in n for n in r["details"]["notes"])


def test_buck_step_up_is_rejected(capsys):
    code, r = run_json(["buck", "--vin-min", "3", "--vin-max", "4", "--vout", "5", "--iout", "1",
                        "--fsw", "1M"], capsys)
    assert code == 1


# ----------------------------------------------------------------- boost


def test_boost_hand_values(capsys):
    code, r = run_json(["boost", "--vin-min", "3.0", "--vin-max", "4.2", "--vout", "5", "--iout",
                        "0.5", "--fsw", "1M", "--efficiency", "0.85", "--inductance", "4.7u",
                        "--vripple", "50m", "--ilim-min", "3.7", "--vf", "0.4"], capsys)
    res = r["details"]["results"]
    d = 1 - 3.0 * 0.85 / 5
    rip = 3.0 * d / (1e6 * 4.7e-6)
    assert res["duty_max"] == pytest.approx(d)
    assert res["ripple_a"] == pytest.approx(rip)
    assert res["switch_peak_a"] == pytest.approx(0.5 / (1 - d) + rip / 2)
    assert res["iout_max_ic_a"] == pytest.approx((3.7 - rip / 2) * (1 - d))
    assert res["cout_min_ripple_f"] == pytest.approx(0.5 * d / (1e6 * 0.05))
    assert res["diode_power_w"] == pytest.approx(0.5 * 0.4)
    assert code == 0


def test_boost_needs_efficiency(capsys):
    code, r = run_json(["boost", "--vin-min", "3", "--vin-max", "4", "--vout", "5", "--iout", "1",
                        "--fsw", "1M"], capsys)
    assert code == 2 and r["error"]["code"] == "MISSING_PARAMETER"


def test_boost_input_above_output_fails(capsys):
    code, r = run_json(["boost", "--vin-min", "3", "--vin-max", "5.5", "--vout", "5", "--iout", "1",
                        "--fsw", "1M", "--efficiency", "0.9"], capsys)
    assert code == 1


def test_boost_inductance_eq5():
    assert ps.boost_inductance(3.0, 5.0, 0.3, 1e6) == pytest.approx(3 * 2 / (0.3 * 1e6 * 5))


# ----------------------------------------------------------------- ldo


def test_ldo_power_tj_and_imax(capsys):
    code, r = run_json(["ldo", "--vin-min", "4.75", "--vin-max", "5.25", "--vout", "3.3", "--iout",
                        "0.3", "--dropout", "238m", "--ignd", "40u", "--ta", "60", "--theta-ja",
                        "100.8", "--tj-max", "125"], capsys)
    res = r["details"]["results"]
    p = 1.95 * 0.3 + 5.25 * 40e-6
    assert res["power_w"] == pytest.approx(p)
    assert res["tj_c"] == pytest.approx(60 + p * 100.8)
    assert res["iout_max_for_tj_a"] == pytest.approx(((125 - 60) / 100.8 - 5.25 * 40e-6) / 1.95)
    assert res["dropout_margin_v"] == pytest.approx(4.75 - 3.3 - 0.238)
    assert code == 0


def test_ldo_dropout_fail_on_low_battery(capsys):
    # Li-ion at 3.4 V into a 3.3 V LDO with 238 mV dropout
    code, r = run_json(["ldo", "--vin-min", "3.4", "--vin-max", "4.2", "--vout", "3.3", "--iout",
                        "0.5", "--dropout", "0.238"], capsys)
    assert code == 1 and r["details"]["results"]["dropout_margin_v"] < 0


def test_ldo_requires_dropout(capsys):
    code, r = run_json(["ldo", "--vin-min", "5", "--vin-max", "5", "--vout", "3.3", "--iout", "0.1"],
                       capsys)
    assert code == 2 and "--dropout" in r["error"]["message"]


# ----------------------------------------------------------------- divider


def test_divider_exact_pair_worst_case(capsys):
    code, r = run_json(["divider", "--vref", "0.6", "--vref-tol", "1", "--vout", "1.2",
                        "--series", "E96", "--tol", "1"], capsys)
    best = r["details"]["results"]["pairs"][0]
    assert best["r1_ohm"] == best["r2_ohm"]
    assert best["vout_nominal_v"] == pytest.approx(1.2)
    assert best["vout_min_v"] == pytest.approx(0.594 * (1 + 0.99 / 1.01))
    assert best["vout_max_v"] == pytest.approx(0.606 * (1 + 1.01 / 0.99))
    assert code == 0


def test_divider_ifb_limits_r2(capsys):
    code, r = run_json(["divider", "--vref", "0.6", "--vref-min", "0.594", "--vref-max", "0.606",
                        "--vout", "3.3", "--ifb", "50n", "--top", "10"], capsys)
    r2max = 0.6 / (100 * 50e-9)
    assert all(p["r2_ohm"] <= r2max for p in r["details"]["results"]["pairs"])
    # the bias current widens the window by I_FB x R1
    p = r["details"]["results"]["pairs"][0]
    assert p["vout_max_v"] - p["vout_min_v"] > 0


def test_divider_requires_vref_limits(capsys):
    code, r = run_json(["divider", "--vref", "0.8", "--vout", "3.3"], capsys)
    assert code == 2 and r["error"]["code"] == "MISSING_PARAMETER"


def test_divider_tolerance_check(capsys):
    code, r = run_json(["divider", "--vref", "0.8", "--vref-tol", "2", "--vout", "3.3",
                        "--vout-tol", "1"], capsys)
    assert code == 1


# ----------------------------------------------------------------- uvlo


def test_uvlo_tps54560_example():
    # TPS54560 datasheet: Vstart 6.5 V, Vstop 5 V, EN 1.2 V, I1 1.2 uA, Ihys 3.4 uA
    # -> 442 kohm and 90.9 kohm (datasheet values)
    rt, rb = ps.uvlo_resistors(6.5, 5.0, 1.2, 1.2, 1.2e-6, 3.4e-6)
    assert rt == pytest.approx(442e3, rel=3e-3)
    assert rb == pytest.approx(90.9e3, rel=3e-3)


def test_uvlo_tps54202_round_trip():
    # TPS54202 Ip 0.7 uA, Ih 1.55 uA, VENr 1.21 V, VENf 1.19 V
    rt, rb = ps.uvlo_resistors(6.74, 5.83, 1.21, 1.19, 0.7e-6, 1.55e-6)
    s, p = ps.uvlo_window(rt, rb, 1.21, 1.19, 0.7e-6, 1.55e-6)
    assert s == pytest.approx(6.74) and p == pytest.approx(5.83)
    # the 511k / 105k pair of the TPS54202 example schematic (hand-computed window)
    s, p = ps.uvlo_window(511e3, 105e3, 1.21, 1.19, 0.7e-6, 1.55e-6)
    assert s == pytest.approx(6.740967, abs=1e-5)
    assert p == pytest.approx(5.831583, abs=1e-5)


def test_uvlo_no_hysteresis_impossible():
    with pytest.raises(ps.UsageError):
        ps.uvlo_resistors(6.5, 5.0, 1.2, 1.2, 1e-6, 0.0)


def test_uvlo_cli_corners(capsys):
    code, r = run_json(["uvlo", "--vstart", "6.5", "--vstop", "5", "--en-rising", "1.1:1.2:1.3",
                        "--ip", "0.58u:1.2u:1.8u", "--ih", "2.2u:3.4u:4.5u", "--source-min", "7"],
                       capsys)
    res = r["details"]["results"]
    assert res["r_top_ohm"] == pytest.approx(442e3) and res["r_bottom_ohm"] == pytest.approx(90.9e3)
    assert res["vstart_min_v"] < res["vstart_nominal_v"] < res["vstart_max_v"]
    assert res["hysteresis_min_v"] > 0
    # the spread of the EN threshold and currents pushes the start above 7 V in a corner
    assert res["vstart_max_v"] > 7 and code == 1


def test_uvlo_requires_currents(capsys):
    code, r = run_json(["uvlo", "--vstart", "6.5", "--vstop", "5", "--en-rising", "1.2"], capsys)
    assert code == 2 and "--ip" in r["error"]["message"]


# ----------------------------------------------------------------- source check


def test_source_check_usb_schottky_case(capsys):
    # USB 4.75 V - 0.4 V Schottky = 4.35 V < 4.5 V regulator minimum
    code, r = run_json(["source-check", "--source", "usb2-high-power", "--drop", "schottky:0.4",
                        "--reg-vin-min", "4.5", "--uvlo-rising-max", "4.5"], capsys)
    res = r["details"]["results"]
    assert res["vin_at_regulator_min_v"] == pytest.approx(4.35)
    assert res["margin_v"] == pytest.approx(-0.15)
    assert code == 1 and r["status"] == "fail"


def test_source_check_ideal_diode_and_cable(capsys):
    code, r = run_json(["source-check", "--source", "usb2-high-power", "--drop", "ideal-diode:0.03",
                        "--drop", "cable:0.2ohm", "--current", "0.5", "--reg-vin-min", "4.2",
                        "--uvlo-rising-max", "4.4"], capsys)
    res = r["details"]["results"]
    assert res["total_drop_v"] == pytest.approx(0.13)
    assert res["binding_requirement"] == "UVLO rising max"
    assert res["margin_v"] == pytest.approx(4.75 - 0.13 - 4.4)
    assert code == 0


def test_source_check_ldo_headroom(capsys):
    code, r = run_json(["source-check", "--source-min", "4.4", "--reg-vin-min", "2.5", "--vout",
                        "3.3", "--dropout", "0.25", "--drop", "fuse:0.05"], capsys)
    assert r["details"]["results"]["binding_requirement"] == "Vout + dropout"
    assert code == 0


def test_source_check_ohm_drop_needs_current(capsys):
    code, r = run_json(["source-check", "--source-min", "5", "--reg-vin-min", "4.5", "--drop",
                        "cable:0.2ohm"], capsys)
    assert code == 2


# ----------------------------------------------------------------- CLI, config, JSON


def test_json_shape_and_exit_codes_subprocess(tmp_path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    out = subprocess.run([sys.executable, SCRIPT, "--json", "ldo", "--vin-min", "5", "--vin-max",
                          "5", "--vout", "3.3", "--iout", "0.1", "--dropout", "0.3"],
                         capture_output=True, text=True, cwd=tmp_path, env=env)
    obj = json.loads(out.stdout)
    assert out.returncode == 0
    assert set(obj) == {"status", "action", "summary", "details", "error"}
    assert obj["action"] == "power_stage" and obj["details"]["subcommand"] == "ldo"
    bad = subprocess.run([sys.executable, SCRIPT, "buck", "--vin-min", "x", "--json"],
                         capture_output=True, text=True, cwd=tmp_path, env=env)
    assert bad.returncode == 2 and json.loads(bad.stdout)["status"] == "error"
    hlp = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True,
                         cwd=tmp_path, env=env)
    assert hlp.returncode == 0 and "SLVA477B" in hlp.stdout


def test_unknown_subcommand_is_usage_error(capsys):
    code, r = run_json(["flyback"], capsys)
    assert code == 2 and r["error"]["code"] == "USAGE"


def test_boulder_toml_precedence(tmp_path, monkeypatch, capsys):
    (tmp_path / "boulder.toml").write_text(
        "[power_stage]\nvin_min = 8\nvin_max = 28\nvout = 5\n"
        "[power_stage.buck]\niout = 2\nfsw = \"500k\"\ninductance = \"15u\"\nvout = 3.3\n")
    monkeypatch.chdir(tmp_path)
    code, r = run_json(["buck"], capsys)
    inp = r["details"]["input"]
    assert inp["vout_v"] == 3.3 and inp["vin_min_v"] == 8 and inp["fsw_hz"] == 500e3
    code, r = run_json(["buck", "--vout", "5"], capsys)  # command line wins
    assert r["details"]["input"]["vout_v"] == 5


def test_text_report(capsys):
    code = ps.main(["source-check", "--source", "usb2-low-power", "--reg-vin-min", "4.5"])
    out = capsys.readouterr().out
    assert code == 1 and "[FAIL]" in out and "4.400" in out
