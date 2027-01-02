"""Tests for divider_calc.py (no hardware, no network)."""

import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import divider_calc as dc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "divider_calc.py")


def run(*args, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=env)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "divider_calc"
    return proc.returncode, data


# ----------------------------------------------------------------- formulas


def test_divider_forward_hand_values():
    d = dc.divider(100e3, 22e3, 12.0)
    assert d["vout"] == pytest.approx(12 * 22 / 122)          # 2.1639 V
    assert d["rth"] == pytest.approx(100e3 * 22e3 / 122e3)     # 18.03 kOhm
    assert d["current"] == pytest.approx(12 / 122e3)
    assert d["p_r1"] == pytest.approx((12 / 122e3) ** 2 * 100e3)


def test_loading_example():
    # 10k/10k from 5 V into a 10k load gives 1.67 V, not 2.5 V
    d = dc.divider(10e3, 10e3, 5.0, rload=10e3)
    assert d["vout"] == pytest.approx(5.0 / 3.0)
    assert d["vout_unloaded"] == pytest.approx(2.5)


def test_corners_bracket_nominal():
    lo, hi = dc.divider_corners(100e3, 22e3, 12.0, 1.0)
    nom = dc.divider(100e3, 22e3, 12.0)["vout"]
    assert lo < nom < hi
    # top resistor high and bottom low gives the minimum
    assert lo == pytest.approx(12 * 22e3 * 0.99 / (22e3 * 0.99 + 100e3 * 1.01))


def test_settle_factor_an2834_forms():
    assert dc.settle_factor(12, 0.5) == pytest.approx(math.log(2 ** 13))
    assert dc.settle_factor(12, 0.25) == pytest.approx(math.log(2 ** 14))


def test_sample_time_rule_16pf_12bit():
    # AN2834 rule: ts >= R x Csh x ln(2^(N+1)); 1 us with 16 pF allows about 6.94 kOhm
    s = dc.sample_time_check(0.0, 0.0, 16e-12, 1e-6, 12)
    assert s["rsrc_max"] == pytest.approx(1e-6 / (16e-12 * math.log(8192)))
    assert 6.9e3 < s["rsrc_max"] < 7.0e3
    s = dc.sample_time_check(10e3, 1e3, 16e-12, 1e-6, 12)
    assert not s["ok"]
    assert s["ts_needed"] == pytest.approx(11e3 * 16e-12 * math.log(8192))


def test_cext_an2834_example():
    # AN2834 4.4.3: 16 pF, 4095 LSB, 0.5 LSB -> 131 nF minimum, ~207 nF suggested,
    # 150 kOhm with 220 nF -> wait about 29 879 us
    c = dc.cext_check(150e3, 16e-12, 220e-9, 12, 0.5)
    assert c["cext_min"] == pytest.approx(131.04e-9, rel=1e-3)
    assert c["cext_suggested"] == pytest.approx(207e-9, rel=5e-3)
    assert c["t_wait"] == pytest.approx(29.879e-3, rel=1e-3)
    assert c["ok"]


def test_cext_too_small_and_rate():
    assert not dc.cext_check(10e3, 16e-12, 100e-9, 12)["ok"]
    c = dc.cext_check(150e3, 16e-12, 220e-9, 12, rate=100.0)
    assert c["rate_ok"] is False and not c["ok"]
    c = dc.cext_check(150e3, 16e-12, 220e-9, 12, rate=10.0)
    assert c["rate_ok"] is True


def test_network_formula():
    # superposition: R1 from Vin, R3 from Vref, R2 to ground
    v = dc.network(10e3, 10e3, 10e3, 3.0, 3.0)
    assert v == pytest.approx(2.0)


def test_network_rejects_impossible_mapping():
    with pytest.raises(dc.UsageError):
        dc.design_network(1.2, 0.5, 3.3, "E24", 1e3, 1e6, 5)


def test_num_parsing():
    assert dc.num("16pF") == pytest.approx(16e-12)
    assert dc.num("4k7") == pytest.approx(4700)
    assert dc.num("1u") == pytest.approx(1e-6)
    assert dc.num("10ms") == pytest.approx(0.01)
    assert dc.num("2.2M") == pytest.approx(2.2e6)
    assert dc.num("27fF") == pytest.approx(27e-15)
    with pytest.raises(dc.UsageError):
        dc.num("abc")


def test_tiny_toml_fallback():
    data = dc._tiny_toml('[divider_calc]\nseries = "E24"  # comment\ntol = 1.0\ntop = 3\n'
                         'flag = true\n[other]\nx = 1\n')
    assert data["divider_calc"] == {"series": "E24", "tol": 1.0, "top": 3, "flag": True}
    assert data["other"]["x"] == 1


# ----------------------------------------------------------------- CLI


def test_cli_forward():
    code, data = run_json("forward", "--r1", "100k", "--r2", "22k", "--vin", "12", "--tol", "1")
    assert code == 0 and data["status"] == "ok"
    assert data["details"]["vout"] == pytest.approx(2.1639, rel=1e-4)
    assert data["details"]["vout_min"] < data["details"]["vout"] < data["details"]["vout_max"]


def test_cli_design_pairs_within_range():
    code, data = run_json("design", "--vin", "12", "--vout", "2.5", "--series", "E96",
                          "--rtotal", "10k:200k")
    assert code == 0
    pairs = data["details"]["pairs"]
    assert pairs and abs(pairs[0]["error_pct"]) < 0.5
    for p in pairs:
        assert 10e3 <= p["r1"] + p["r2"] <= 200e3
        assert p["vout_min"] <= p["vout"] <= p["vout_max"]


def test_cli_adc_plain_divider_fits_and_samples():
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3.0",
                          "--bits", "12", "--csh", "16p", "--rsw", "1k", "--ts", "1u")
    assert code == 0 and data["status"] == "ok"
    d = data["details"]
    assert d["kind"] == "divider"
    assert d["vout_worst"][1] <= 3.0 + 1e-9
    assert d["sampling"]["ok"] and d["rsrc"] <= d["sampling"]["rsrc_max"]


def test_cli_adc_sampling_fail_exit_1():
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3.0",
                          "--bits", "12", "--csh", "16p", "--rsw", "1k", "--ts", "0.1u",
                          "--r-range", "47k:1M")
    assert code == 1 and data["status"] == "fail"


def test_cli_adc_cext_rate():
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3.0",
                          "--bits", "12", "--csh", "16p", "--rsw", "1k", "--ts", "1u",
                          "--cext", "220n", "--rate", "10", "--r-range", "47k:1M")
    assert code == 0
    c = data["details"]["charge_sharing"]
    assert c["ok"] and c["t_wait"] < 0.1


def test_cli_adc_bipolar_network_corners_inside():
    code, data = run_json("adc", "--vin-min", "-10", "--vin-max", "10", "--adc-max", "3.3",
                          "--vref", "3.3", "--r-range", "10k:1M")
    assert code == 0 and data["status"] == "warn"      # sampling not checked
    d = data["details"]
    assert d["kind"] == "network"
    assert d["vout_worst"][0] >= 0.0 and d["vout_worst"][1] <= 3.3


def test_cli_adc_bipolar_needs_vref():
    code, data = run_json("adc", "--vin-min", "-10", "--vin-max", "10", "--adc-max", "3.3")
    assert code == 2 and data["error"]["code"] == "MISSING_PARAMETER"


def test_cli_incomplete_model_is_usage_error():
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3",
                          "--bits", "12", "--csh", "16p")
    assert code == 2 and "--rsw" in data["error"]["message"]


def test_cli_fault_current():
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3.0",
                          "--vfault", "40", "--vclamp", "3.6", "--iinj-max", "5m")
    d = data["details"]
    ratio = d["chosen"]["ratio"]
    expect = (40 * ratio - 3.6) / d["rsrc"]
    assert d["fault"]["injected_a"] == pytest.approx(expect)
    code, data = run_json("adc", "--vin-min", "0", "--vin-max", "16", "--adc-max", "3.0",
                          "--vfault", "400", "--vclamp", "3.6", "--iinj-max", "1m",
                          "--r-range", "1k:20k")
    assert code == 1


def test_cli_missing_and_bad_values():
    code, data = run_json("forward", "--r1", "10k")
    assert code == 2 and data["status"] == "error"
    code, data = run_json("forward", "--r1", "ten", "--r2", "1k", "--vin", "5")
    assert code == 2 and data["error"]["code"] == "BAD_VALUE"
    code, data = run_json("design", "--vin", "5", "--vout", "6")
    assert code == 2


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text('[divider_calc]\nseries = "E24"\nvin = 12\n')
    code, data = run_json("design", "--vout", "3.3", cwd=str(tmp_path))
    assert code == 0 and data["details"]["series"] == "E24"
    code, data = run_json("design", "--vout", "3.3", "--series", "E12", cwd=str(tmp_path))
    assert data["details"]["series"] == "E12"


def test_help_and_human_output():
    assert run("--help").returncode == 0
    proc = run("forward", "--r1", "10k", "--r2", "10k", "--vin", "5")
    assert proc.returncode == 0 and "[OK]" in proc.stdout
