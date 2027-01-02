"""Tests for thermal_calc.py (formulas, shared helpers, JSON shape, exit codes).
Run from the plugin root:
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider skills/engineering-calculators/scripts/tests
"""

import json
import math
import os
import subprocess
import sys

import pytest

sys.dont_write_bytecode = True  # keep the plugin free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import thermal_calc as tc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "thermal_calc.py")


def run_json(argv, capsys):
    code = tc.main(list(argv) + ["--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


# ----------------------------------------------------------------- value parsing


@pytest.mark.parametrize("text,unit,expected", [
    ("4.7u", "H", 4.7e-6), ("4.7uH", "H", 4.7e-6), ("500kHz", "Hz", 500e3), ("1MHz", "Hz", 1e6),
    ("300mA", "A", 0.3), ("235mAh", "Ah", 0.235), ("2.6Ah", "Ah", 2.6), ("12m", "ohm", 0.012),
    ("0.1ohm", "ohm", 0.1), ("59.5s", "s", 59.5), ("20ms", "s", 0.02), ("5min", "s", 300.0),
    ("2h", "s", 7200.0), ("1y", "s", 365.25 * 86400), ("22nC", "C", 22e-9), ("85C", "degC", 85.0),
    ("45C/W", "C/W", 45.0), ("1.5e-3", "", 1.5e-3), (3, "V", 3.0), ("µ", None, None),
])
def test_parse_quantity(text, unit, expected):
    if expected is None:
        with pytest.raises(tc.UsageError):
            tc.parse_quantity(text, "A")
    else:
        assert tc.parse_quantity(text, unit) == pytest.approx(expected)


def test_parse_quantity_rejects_garbage():
    for bad in ("abc", "1.2.3", "5 kk", True, "nan"):
        with pytest.raises(tc.UsageError):
            tc.parse_quantity(bad, "V")


def test_parse_fraction():
    assert tc.parse_fraction("90%") == pytest.approx(0.9)
    assert tc.parse_fraction(0.85) == pytest.approx(0.85)
    with pytest.raises(tc.UsageError):
        tc.parse_fraction("90")


def test_parse_range():
    assert tc.parse_range("1.2", "V") == (1.2, 1.2, 1.2)
    assert tc.parse_range("1.1:1.3", "V") == pytest.approx((1.1, 1.2, 1.3))
    assert tc.parse_range("0.58u:1.2u:1.8u", "A") == pytest.approx((0.58e-6, 1.2e-6, 1.8e-6))
    with pytest.raises(tc.UsageError):
        tc.parse_range("1.3:1.2:1.1", "V")


def test_si_format():
    assert tc.si(4.563e-6, "F") == "4.563 uF"
    assert tc.si(0.0548, "ohm") == "54.8 mohm"
    assert tc.si(None, "V") == "n/a"


def test_mini_toml_parser():
    data = tc.mini_toml('# c\n[thermal_calc]\nta = 40 # inline\nname = "a#b"\nflag = true\n'
                        '[thermal_calc.tj]\ntheta_ja = 45.5\nlist = ["1", "2"]\n')
    assert data["thermal_calc"]["ta"] == 40
    assert data["thermal_calc"]["name"] == "a#b"
    assert data["thermal_calc"]["flag"] is True
    assert data["thermal_calc"]["tj"] == {"theta_ja": 45.5, "list": ["1", "2"]}
    with pytest.raises(ValueError):
        tc.mini_toml("[a]\nnot a pair\n")


# ----------------------------------------------------------------- formulas


def test_slva462_derating_example(capsys):
    # TI SLVA462: theta_JA 44.5 C/W, Tj max 125 C -> about 2.25 W at 25 C, 0.9 W at 85 C,
    # derating about 22.5 mW/C
    code, r = run_json(["derate", "--tj-max", "125", "--theta-ja", "44.5", "--ta", "25", "--ta", "85"],
                       capsys)
    rows = r["details"]["results"]["rows"]
    assert rows[0]["max_power_w"] == pytest.approx(2.25, abs=0.01)
    assert rows[1]["max_power_w"] == pytest.approx(0.9, abs=0.01)
    assert r["details"]["results"]["derating_w_per_c"] == pytest.approx(0.0225, abs=1e-4)
    assert code == 0


def test_richtek_an044_point(capsys):
    # Richtek AN044: theta_JA 135 C/W, Tj 125 C, Ta 25 C -> 0.741 W
    code, r = run_json(["derate", "--tj-max", "125", "--theta-ja", "135", "--ta", "25"], capsys)
    assert r["details"]["results"]["rows"][0]["max_power_w"] == pytest.approx(0.741, abs=1e-3)


def test_tj_theta_ja(capsys):
    code, r = run_json(["tj", "--power", "1.2", "--ta", "50", "--theta-ja", "45", "--tj-max", "125"],
                       capsys)
    res = r["details"]["results"]
    assert res["tj_c"] == pytest.approx(104.0)
    assert res["max_power_w"] == pytest.approx(75 / 45)
    assert code == 0 and r["status"] == "ok"


def test_tj_over_limit_fails(capsys):
    code, r = run_json(["tj", "--power", "2", "--ta", "60", "--theta-ja", "45", "--tj-max", "125"],
                       capsys)
    assert code == 1 and r["status"] == "fail"


def test_tj_chain(capsys):
    code, r = run_json(["tj", "--power", "8", "--ta", "40", "--theta-jc", "1.5", "--theta-cs", "0.5",
                        "--theta-sa", "6"], capsys)
    assert r["details"]["results"]["tj_c"] == pytest.approx(104.0)
    assert r["details"]["results"]["theta_total_c_per_w"] == pytest.approx(8.0)


def test_tj_chain_needs_all_three(capsys):
    code, r = run_json(["tj", "--power", "8", "--ta", "40", "--theta-jc", "1.5", "--theta-sa", "6"],
                       capsys)
    assert code == 2 and "--theta-cs" in r["error"]["message"]


def test_tj_not_both_theta_forms(capsys):
    code, r = run_json(["tj", "--power", "1", "--ta", "25", "--theta-ja", "50", "--theta-jc", "5"],
                       capsys)
    assert code == 2


def test_tj_from_case_psi(capsys):
    code, r = run_json(["tj", "--power", "0.9", "--tcase", "78", "--psi-jt", "1.2"], capsys)
    assert r["details"]["results"]["tj_c"] == pytest.approx(79.08)


def test_tj_missing_theta(capsys):
    code, r = run_json(["tj", "--power", "1", "--ta", "25"], capsys)
    assert code == 2 and r["error"]["code"] == "MISSING_PARAMETER"


def test_heatsink(capsys):
    code, r = run_json(["heatsink", "--power", "8", "--ta", "50", "--tj-limit", "110", "--theta-jc",
                        "1.5", "--theta-cs", "0.5"], capsys)
    assert r["details"]["results"]["theta_sa_required_c_per_w"] == pytest.approx(5.5)
    assert code == 0
    code, r = run_json(["heatsink", "--power", "50", "--ta", "50", "--tj-limit", "110",
                        "--theta-jc", "1.5", "--theta-cs", "0.5"], capsys)
    assert code == 1 and r["details"]["results"]["theta_sa_required_c_per_w"] == pytest.approx(-0.8)


def test_heatsink_lm317_budget():
    # LM317 Eq. 10-12: theta_HA <= (Tj max - Ta max) / P - (theta_CH + theta_JC)
    assert tc.heatsink_theta_sa(5.0, 40.0, 125.0, 15.9, 1.0) == pytest.approx(85 / 5 - 16.9)


def test_resistor_derating(capsys):
    # 0.25 W rated to 70 C, zero at 155 C (Vishay D/CRCW e3 style); at 85 C: 0.25 x 70/85
    allowed = 0.25 * (155 - 85) / (155 - 70)
    code, r = run_json(["resistor", "--r", "0.05", "--i", "2", "--rated-power", "0.25", "--ta", "85",
                        "--knee", "70", "--t-zero", "155"], capsys)
    assert r["details"]["results"]["allowed_power_w"] == pytest.approx(allowed)
    assert r["details"]["results"]["power_w"] == pytest.approx(0.2)
    assert code == 0
    code, r = run_json(["resistor", "--r", "0.05", "--i", "3", "--rated-power", "0.25", "--ta", "85",
                        "--knee", "70", "--t-zero", "155"], capsys)
    assert code == 1
    code, r = run_json(["resistor", "--r", "0.05", "--i", "2", "--rated-power", "0.25", "--ta", "85",
                        "--knee", "70", "--t-zero", "155", "--design-fraction", "50%"], capsys)
    assert code == 0 and r["status"] == "warn"


def test_resistor_voltage_form_and_edges():
    assert tc.resistor_power(100.0, v=5.0) == pytest.approx(0.25)
    assert tc.resistor_allowed_power(0.1, 160, 70, 155) == 0.0
    assert tc.resistor_allowed_power(0.1, 25, 70, 155) == 0.1
    with pytest.raises(tc.UsageError):
        tc.resistor_power(100.0, i=1.0, v=1.0)


def test_ldo_power(capsys):
    code, r = run_json(["ldo", "--vin", "5", "--vout", "3.3", "--iout", "0.3", "--ignd", "50u",
                        "--ta", "60", "--theta-ja", "100.8"], capsys)
    p = 1.7 * 0.3 + 5 * 50e-6
    assert r["details"]["results"]["power_w"] == pytest.approx(p)
    assert r["details"]["results"]["tj_c"] == pytest.approx(60 + p * 100.8)


def test_ldo_max_current_formula():
    i = tc.ldo_max_current(5.0, 3.3, 0.0, 25.0, 125.0, 100.0)
    assert i == pytest.approx(1.0 / 1.7)
    assert math.isinf(tc.ldo_max_current(3.3, 3.3, 0.0, 25.0, 125.0, 100.0))


def test_conduction(capsys):
    code, r = run_json(["conduction", "--i", "4", "--rdson", "12m", "--rdson-factor", "1.5",
                        "--duty", "0.5"], capsys)
    assert r["details"]["results"]["power_w"] == pytest.approx(16 * 0.012 * 1.5 * 0.5)
    code, r = run_json(["conduction", "--i", "4", "--rdson", "12m"], capsys)
    assert code == 2 and "--rdson-factor" in r["error"]["message"]


def test_copper_preset_and_interpolation(capsys):
    code, r = run_json(["copper", "--preset", "richtek-an044-sot223", "--area", "100"], capsys)
    assert r["details"]["results"]["theta_ja_c_per_w"] == pytest.approx(107.0)
    pts = tc.COPPER_PRESETS["richtek-an044-sot223"]["points"]
    f = math.log(4) / math.log(25)
    assert tc.theta_for_area(pts, 400) == pytest.approx(107 + f * (50 - 107))
    assert tc.area_for_theta(pts, 107) == pytest.approx(100)
    assert tc.area_for_theta(pts, 40) is None


def test_copper_out_of_table_and_unreachable(capsys):
    code, r = run_json(["copper", "--preset", "richtek-an044-sot223", "--area", "5000"], capsys)
    assert code == 2 and r["error"]["code"] == "OUT_OF_TABLE"
    code, r = run_json(["copper", "--table", "16:135,100:107,2500:50", "--theta-target", "40"],
                       capsys)
    assert code == 1
    code, r = run_json(["copper", "--table", "16:135,100:107,2500:50", "--theta-target", "80"],
                       capsys)
    assert code == 0 and 100 < r["details"]["results"]["area_mm2"] < 2500


def test_copper_table_errors():
    with pytest.raises(tc.UsageError):
        tc.parse_table("16-135")
    with pytest.raises(tc.UsageError):
        tc.parse_table("16:135")


# ----------------------------------------------------------------- CLI, config, JSON


def test_json_shape_help_and_bad_input(tmp_path):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    ok = subprocess.run([sys.executable, SCRIPT, "tj", "--power", "1", "--ta", "25", "--theta-ja",
                         "50", "--json"], capture_output=True, text=True, cwd=tmp_path, env=env)
    obj = json.loads(ok.stdout)
    assert ok.returncode == 0
    assert set(obj) == {"status", "action", "summary", "details", "error"}
    assert obj["action"] == "thermal_calc" and obj["error"] is None
    bad = subprocess.run([sys.executable, SCRIPT, "--json", "tj", "--power", "one"],
                         capture_output=True, text=True, cwd=tmp_path, env=env)
    assert bad.returncode == 2 and json.loads(bad.stdout)["error"]["code"] == "BAD_VALUE"
    hlp = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True,
                         cwd=tmp_path, env=env)
    assert hlp.returncode == 0 and "SLVA462" in hlp.stdout
    txt = subprocess.run([sys.executable, SCRIPT, "tj", "--power", "1", "--ta", "25", "--theta-ja",
                          "50"], capture_output=True, text=True, cwd=tmp_path, env=env)
    assert "[OK]" in txt.stdout and "75.0 C" in txt.stdout


def test_boulder_toml_sections(tmp_path, monkeypatch, capsys):
    (tmp_path / "boulder.toml").write_text(
        "[thermal_calc]\nta = 40\ntheta_ja = 50\n[thermal_calc.tj]\ntheta_ja = 30\n")
    sub = tmp_path / "project" / "deep"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)  # found in a parent folder
    code, r = run_json(["tj", "--power", "1"], capsys)
    assert r["details"]["results"]["tj_c"] == pytest.approx(70.0)  # sub-table wins
    code, r = run_json(["tj", "--power", "1", "--ta", "20"], capsys)
    assert r["details"]["results"]["tj_c"] == pytest.approx(50.0)  # command line wins
    assert any("boulder.toml" in n for n in r["details"]["notes"])


def test_bad_toml_is_config_error(tmp_path, monkeypatch, capsys):
    (tmp_path / "boulder.toml").write_text("[thermal_calc\nta = \n")
    monkeypatch.chdir(tmp_path)
    code, r = run_json(["tj", "--power", "1", "--theta-ja", "50"], capsys)
    assert code == 2 and r["error"]["code"] == "CONFIG_ERROR"
