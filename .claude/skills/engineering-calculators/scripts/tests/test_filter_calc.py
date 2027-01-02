"""Tests for filter_calc.py (no hardware, no network)."""

import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import filter_calc as fc  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "filter_calc.py")


def run(*args, cwd=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=env)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "filter_calc"
    return proc.returncode, data


# ----------------------------------------------------------------- analysis formulas


def test_rc_lowpass_and_load():
    st = fc.rc_analyse("lp", 10e3, 100e-9)
    assert st["f0"] == pytest.approx(1 / (2 * math.pi * 1e-3))      # 159.15 Hz
    st = fc.rc_analyse("lp", 10e3, 100e-9, rl=10e3)                   # tau = C x (R || RL)
    assert st["tau"] == pytest.approx(0.5e-3) and st["k"] == pytest.approx(0.5)


def test_rc_highpass_source_resistance():
    st = fc.rc_analyse("hp", 10e3, 1e-6, rs=1e3)
    assert st["tau"] == pytest.approx(11e-3)
    assert st["k"] == pytest.approx(10 / 11)


def test_rlc_hand_values():
    st = fc.rlc_analyse(10e-6, 22e-6, 0.05, 4.0)
    assert st["f0"] == pytest.approx(10797, rel=1e-3)
    assert st["q"] == pytest.approx(4.146, rel=1e-3)
    # series-damped only: Q = Z0 / R (1 uH, 10 uF, 5 mOhm -> Q about 63)
    st = fc.rlc_analyse(1e-6, 10e-6, 0.005)
    assert st["q"] == pytest.approx(math.sqrt(0.1) / 0.005)
    assert st["f0"] == pytest.approx(50329, rel=1e-3)


@pytest.mark.parametrize("r1,r2,c1,c2,f0,q", [
    # TI SLOA049D Table 10-1, unity-gain Sallen-Key, fc = 1 kHz, C1 = 10 nF
    (4.22e3, 18.4e3, 10e-9, 33e-9, 1000.0, 0.7071),      # Butterworth
    (7.23e3, 14.5e3, 10e-9, 15e-9, 1273.6, 0.5773),      # Bessel (f0 = FSF x fc)
    (7.32e3, 7.32e3, 10e-9, 68e-9, 841.4, 1.3049),       # 3 dB Chebyshev
])
def test_sallen_key_lp_matches_ti_examples(r1, r2, c1, c2, f0, q):
    st = fc.sk_lp(r1, r2, c1, c2)
    assert st["f0"] == pytest.approx(f0, rel=0.015)
    assert st["q"] == pytest.approx(q, rel=0.005)


@pytest.mark.parametrize("r1,r3,c2,f0,q", [
    # TI SLOA049D Table 10-2, MFB gain -1, C1 = 10 nF, R1 = R2 = 15.4 k
    (15.4e3, 3.48e3, 47e-9, 1000.0, 0.7071),             # Butterworth
    (15.4e3, 3.01e3, 33e-9, 1273.6, 0.5773),             # Bessel
])
def test_mfb_matches_ti_examples(r1, r3, c2, f0, q):
    st = fc.mfb_lp(r1, r1, r3, 10e-9, c2)
    assert st["f0"] == pytest.approx(f0, rel=0.015)
    assert st["q"] == pytest.approx(q, rel=0.005)
    assert st["k"] == pytest.approx(-1.0)


def test_sallen_key_equal_components_q_half():
    # SLOA024: equal components, K = 1 -> Q = 1 / (3 - K) = 0.5 for both types
    assert fc.sk_lp(10e3, 10e3, 10e-9, 10e-9)["q"] == pytest.approx(0.5)
    hp = fc.sk_hp(10e3, 10e3, 10e-9, 10e-9)
    assert hp["q"] == pytest.approx(0.5)
    assert hp["f0"] == pytest.approx(1 / (2 * math.pi * 1e-4))


def test_sallen_key_hp_ratio_form():
    # SLOA024 4.2: R1 = mR (to ground), R2 = R (feedback), C2 = nC -> Q = sqrt(mn)/(n+1)
    m, n = 4.0, 2.0
    st = fc.sk_hp(m * 10e3, 10e3, 10e-9, n * 10e-9)
    assert st["q"] == pytest.approx(math.sqrt(m * n) / (n + 1))


def test_stage_response_at_f0():
    st = {"kind": "lp2", "f0": 1e3, "q": 0.7071, "k": 1.0}
    assert abs(fc.stage_h(st, 1e3)) == pytest.approx(0.7071)
    hp = {"kind": "hp2", "f0": 1e3, "q": 2.0, "k": 1.0}
    assert abs(fc.stage_h(hp, 1e3)) == pytest.approx(2.0)


@pytest.mark.parametrize("order", [2, 3, 4, 5, 6])
def test_butterworth_tables_give_minus_3db_at_fc(order):
    st = fc.table_stages("butterworth", order, 1e3, False)
    assert fc.db(fc.response(st, 1e3)) == pytest.approx(-3.01, abs=0.02)
    hp = fc.table_stages("butterworth", order, 1e3, True)
    assert fc.db(fc.response(hp, 1e3)) == pytest.approx(-3.01, abs=0.02)


@pytest.mark.parametrize("order", [2, 3, 5, 6])
def test_bessel_tables_minus_3db_near_fc(order):
    st = fc.table_stages("bessel", order, 1e3, False)
    assert fc.db(fc.response(st, 1e3)) == pytest.approx(-3.0, abs=0.02)


def test_bessel_order4_table_offset_and_normalise():
    # SLOA049D Table 9-2 order 4 (1.4192/0.5219, 1.5912/0.8055): -3 dB at about 0.992 fc
    st = fc.table_stages("bessel", 4, 1e3, False)
    assert fc.f_minus3db(st, False, 1e3) == pytest.approx(992.2, rel=1e-3)
    code, data = run_json("design", "--type", "lp", "--response", "bessel", "--order", "4",
                          "--fc", "1k", "--normalise-3db")
    assert code == 0
    assert data["details"]["overall"]["f3db_ideal"] == pytest.approx(1000, rel=1e-4)
    assert data["details"]["table_scale"] == pytest.approx(1000 / 992.2, rel=1e-3)


def test_table_q_values():
    assert [q for _, q in fc.TABLES["butterworth"][4]] == [0.5412, 1.3065]
    assert fc.TABLES["cheby3"][2] == [(0.8414, 1.3049)]


def test_gbw_rule():
    st = {"kind": "lp2", "f0": 1e3, "q": 0.7071, "k": 1.0}
    assert fc.gbw_needed(st) == pytest.approx(7071)
    st["k"] = -2.0
    assert fc.gbw_needed(st) == pytest.approx(14142)


def test_corners_contain_nominal():
    vals = [10e3, 10e3, 220e-9, 470e-9]
    cr = fc.corners(fc.sk_lp, vals, [0.01, 0.01, 0.05, 0.05])
    nom = fc.sk_lp(*vals)
    assert cr["f0_min"] < nom["f0"] < cr["f0_max"]
    assert cr["q_min"] <= nom["q"] <= cr["q_max"]
    assert cr["f0_max"] == pytest.approx(nom["f0"] / (0.99 * 0.95), rel=1e-9)


# ----------------------------------------------------------------- design search


def _ctx(**kw):
    o = dict(fc.DEFAULTS)
    o.update(kw)
    return fc.Ctx(o)


def test_design_sk_lp_round_trip():
    res = fc.design_sk_lp(1e3, 0.7071, _ctx())
    best = res[0]
    st = fc.sk_lp(best["values"]["r1"], best["values"]["r2"], best["values"]["c1"],
                  best["values"]["c2"])
    assert abs(st["f0"] - 1e3) / 1e3 < 0.005 and abs(st["q"] - 0.7071) / 0.7071 < 0.005
    assert best["values"]["c2"] / best["values"]["c1"] >= 4 * 0.7071 ** 2 * 0.999


def test_design_sk_hp_and_mfb_round_trip():
    best = fc.design_sk_hp(50.0, 0.691, _ctx())[0]
    assert best["error_pct"] < 1.0
    best = fc.design_mfb(1e3, 0.7071, 2.0, _ctx())[0]
    assert best["error_pct"] < 1.0
    assert abs(best["k"]) == pytest.approx(2.0, rel=0.02)


def test_design_rc_and_rlc():
    res = fc.design_rc("lp", 1e3, _ctx(series="E24", c_series="E6"))
    assert abs(res[0]["f0_error_pct"]) < 1.0
    res = fc.design_rlc(10e3, 0.7071, 0.0, 8.0, _ctx())
    assert abs(res[0]["f0_error_pct"]) < 5 and abs(res[0]["q_error_pct"]) < 10


def test_design_rlc_needs_damping():
    with pytest.raises(fc.UsageError):
        fc.design_rlc(10e3, 0.7, 0.0, math.inf, _ctx())


# ----------------------------------------------------------------- CLI


def test_cli_rc_values():
    code, data = run_json("rc", "--type", "lp", "--r", "10k", "--c", "100n", "--f", "1k")
    assert code == 0 and data["details"]["f0"] == pytest.approx(159.15, rel=1e-3)
    assert data["details"]["gain_at_f_db"] == pytest.approx(-16.07, abs=0.02)


def test_cli_sk_design_and_gbw_warn():
    code, data = run_json("sk", "--type", "lp", "--f0", "1k", "--q", "0.7071", "--gbw", "5k")
    assert code == 0 and data["status"] == "warn"
    assert data["details"]["results"][0]["error_pct"] < 0.5


def test_cli_design_butterworth_overall():
    code, data = run_json("design", "--type", "lp", "--response", "butterworth", "--order", "4",
                          "--fc", "1k", "--f", "10k")
    assert code == 0 and data["status"] == "ok"
    ov = data["details"]["overall"]
    assert ov["f3db_realised"] == pytest.approx(1000, rel=0.01)
    assert ov["gain_at_f_ideal_db"] == pytest.approx(-80.0, abs=0.1)


def test_cli_design_mfb_hp_rejected():
    code, data = run_json("design", "--type", "hp", "--response", "bessel", "--order", "2",
                          "--fc", "1k", "--topology", "mfb")
    assert code == 2


def test_cli_no_solution_exit_1():
    code, data = run_json("sk", "--type", "lp", "--f0", "1", "--q", "0.7", "--r-range", "1k:1.1k",
                          "--c-range", "1n:1.1n")
    assert code == 1 and data["status"] == "fail"


def test_cli_mfb_high_q_warn():
    code, data = run_json("mfb", "--r1", "10k", "--r2", "10k", "--r3", "10k", "--c1", "10p",
                          "--c2", "100u")
    assert data["details"]["q"] > 20 and data["status"] == "warn"


def test_cli_usage_errors():
    assert run_json("rc", "--type", "lp")[0] == 2
    assert run_json("rc", "--type", "lp", "--r", "x", "--c", "1n")[0] == 2
    assert run_json("design", "--type", "lp", "--response", "bessel", "--order", "7",
                    "--fc", "1k")[0] == 2
    assert run("table", "--response", "nope", "--order", "2").returncode == 2


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text('[filter_calc]\nc_series = "E6"\n')
    code, data = run_json("rc", "--type", "lp", "--fc", "1k", cwd=str(tmp_path))
    e6 = {1.0, 1.5, 2.2, 3.3, 4.7, 6.8}
    for r in data["details"]["results"]:
        mant = round(r["values"]["c"] / 10 ** math.floor(math.log10(r["values"]["c"])), 3)
        assert mant in e6
    code, data = run_json("rc", "--type", "lp", "--fc", "1k", "--c-series", "E24",
                          cwd=str(tmp_path))
    assert code == 0


def test_help_and_table():
    assert run("--help").returncode == 0
    proc = run("table", "--response", "cheby1", "--order", "4")
    assert proc.returncode == 0 and "3.5600" in proc.stdout
