"""Tests for spice_run.py: helpers, and every example netlist against hand calculations."""
import json
import math
import sys

import pytest

import spice_run
from conftest import EXAMPLES, FIXTURES, needs_ngspice

PI = math.pi
VT27 = 1.380649e-23 * 300.15 / 1.602176634e-19  # thermal voltage at 27 C (ngspice default)


def rel(a, b):
    return abs(a - b) / abs(b)


# ----------------------------------------------------------------------------
# helpers (no ngspice needed)
# ----------------------------------------------------------------------------
@pytest.mark.parametrize("text,value", [
    ("10k", 1e4), ("4.7u", 4.7e-6), ("1meg", 1e6), ("1M", 1e-3), ("2.2e-9", 2.2e-9),
    ("4k7", 4700.0), ("4R7", 4.7), ("10kOhm", 1e4), ("22uF", 22e-6), ("-3.3", -3.3),
])
def test_parse_spice_number(text, value):
    assert math.isclose(spice_run.parse_spice_number(text), value, rel_tol=1e-12)


def test_logical_lines_and_meas_names():
    text = "title\nR1 a b\n+ 1k\n.meas tran vmax max v(out)\n.control\nmeas ac f3 when vdb(o)=-3\n.endc\n"
    lines = spice_run.logical_lines(text)
    assert lines[1] == "R1 a b 1k"
    assert spice_run.meas_names(lines) == ["vmax", "f3"]


def test_apply_params_in_place_element_and_append():
    lines = ["t", ".param RV=10k CV={2*RV}", "R1 a b {RV}", "R2 b 0 4k7", "V1 a 0 DC 5"]
    out, applied, warns = spice_run.apply_params(lines, {"RV": "4k7", "R2": "1k", "V1": "3.3",
                                                         "NOPE": "1"})
    assert ".param RV=4700 CV={2*RV}" in out
    assert "R2 b 0 {R2}" in out and ".param R2=1000" in out
    assert "V1 a 0 DC {V1}" in out and ".param V1=3.3" in out
    hows = {a["name"]: a["how"] for a in applied}
    assert hows == {"RV": "param", "R2": "element", "V1": "element", "NOPE": "appended"}
    assert len(warns) == 1 and "NOPE" in warns[0]


def test_prepare_netlist_adds_control_and_absolute_includes(tmp_path):
    (tmp_path / "m.lib").write_text("* empty\n")
    text = "t\n.include m.lib\nR1 a 0 1k\n.op\n.end\n"
    run_text, info = spice_run.prepare_netlist(text, tmp_path, vectors=["v(a)"],
                                               data_file=tmp_path / "d.data")
    assert f'"{(tmp_path / "m.lib").resolve()}"' in run_text
    assert "wrdata" in run_text and run_text.strip().endswith(".end")
    assert "quit" in run_text and info["control_block"] == "added"


def test_parse_output_measures_and_failures():
    out = """
Error: measure  bad  when(WHEN) : out of interval
 .meas ac bad when vdb(out)=-300 failed!
fc                  =   1.59155e+03
tdiff = 1.000000e-003 targ= 1.083343e-003 trig= 8.334295e-005
Warning: can't parse 'vd': ignored
doAnalyses: TRAN:  Timestep too small; initial timepoint: trouble with m1
"""
    p = spice_run.parse_output(out, ["fc", "bad", "tdiff"])
    assert math.isclose(p["measures"]["fc"], 1591.55)
    assert math.isclose(p["measure_extra"]["tdiff"]["targ"], 1.083343e-3)
    assert "bad" in p["failed_measures"]
    assert p["notes"] and p["convergence"] and p["errors"]


# ----------------------------------------------------------------------------
# examples against hand calculations
# ----------------------------------------------------------------------------
def run_example(name, **kw):
    res = spice_run.simulate(EXAMPLES / name, **kw)
    status, error, _ = spice_run.classify(res)
    assert status in ("ok", "warn"), (error, res["output_tail"])
    assert not res["failed_measures"], res["failed_measures"]
    return res["measures"]


@needs_ngspice
def test_rc_lowpass():
    m = run_example("rc_lowpass_ac.cir")
    fc = 1 / (2 * PI * 10e3 * 10e-9)
    assert rel(m["fc"], fc) < 0.005
    assert abs(m["g_10fc"] - (-10 * math.log10(1 + 10 ** 2))) < 0.05
    assert abs(m["ph_fc_rad"] - (-PI / 4)) < 0.005


@needs_ngspice
def test_rc_lowpass_param_override_moves_fc():
    m = run_example("rc_lowpass_ac.cir", params={"RV": "20k"})
    assert rel(m["fc"], 1 / (2 * PI * 20e3 * 10e-9)) < 0.005


@needs_ngspice
def test_divider_adc():
    m = run_example("divider_adc_corners.cir")
    vadc = 12 * 10e3 / 49e3
    assert rel(m["vadc"], vadc) < 1e-4
    assert rel(m["code"], vadc / 3.3 * 4096) < 1e-4
    assert rel(m["vadc_15"], 15 * 10e3 / 49e3) < 1e-4
    assert rel(m["headroom_15"], 3.3 - 15 * 10e3 / 49e3) < 1e-3


@needs_ngspice
def test_opamp_noninverting():
    m = run_example("opamp_noninverting_ac.cir")
    g = 1 + 91e3 / 10e3
    assert abs(m["g_100"] - 20 * math.log10(g)) < 0.02
    assert rel(m["f3db"], 1e6 / g) < 0.01
    assert abs(m["ph_f3db_rad"] - (-PI / 4)) < 0.01


@needs_ngspice
def test_sallen_key():
    m = run_example("sallen_key_lowpass_ac.cir")
    r, c1, c2 = 10.7e3, 22e-9, 10e-9
    f0 = 1 / (2 * PI * r * math.sqrt(c1 * c2))
    q = 0.5 * math.sqrt(c1 / c2)
    a = 1 - 1 / (2 * q * q)
    f3 = f0 * math.sqrt(a + math.sqrt(a * a + 1))
    peak_db = 20 * math.log10(q / math.sqrt(1 - 1 / (4 * q * q)))
    assert abs(m["g_100"]) < 0.02
    assert abs(m["g_peak"] - peak_db) < 0.01
    assert rel(m["f3db"], f3) < 0.005
    assert abs(m["g_10k"] - 40 * math.log10(f0 / 10e3)) < 0.2
    # stopband floor set by the op-amp output impedance: ROUT * f / GBW over R1
    floor_db = 20 * math.log10(50 * (100e3 / 1e6) / r)
    assert abs(m["g_100k"] - floor_db) < 5


@needs_ngspice
def test_mosfet_flyback():
    m = run_example("mosfet_lowside_inductive_tran.cir")
    L, R, vdd = 10e-3, 24.0, 12.0
    tau = L / R
    i0 = vdd / (R + 0.02) * (1 - math.exp(-2.9e-3 / tau))
    assert rel(m["i_on"], i0) < 0.01
    # diode forward voltage at 0.5 A from the D1N5819_GEN equation
    vf = 2.67 * VT27 * math.log(0.5 / 0.86e-3 + 1) + 0.112 * 0.5
    assert abs(m["vd_peak_diode"] - (vdd + vf)) < 0.1
    vclamp = 30 + VT27 * math.log(0.5 / 250e-6)
    assert abs(m["vd_peak_nodiode"] - vclamp) < 0.3
    vf_avg = 0.4
    t_d = tau * math.log((0.5 + vf_avg / R) / (0.05 + vf_avg / R))
    assert rel(m["t_decay_diode"], t_d) < 0.05
    a = m["vd_peak_nodiode"] - vdd
    t_nd = tau * math.log((a + 0.5 * R) / (a + 0.05 * R))
    assert rel(m["t_decay_nodiode"], t_nd) < 0.03
    e = m["vd_peak_nodiode"] * tau * (0.5 - a / R * math.log((a + 0.5 * R) / a))
    assert rel(m["e_aval"], e) < 0.03
    assert m["e_aval"] < 0.5 * L * 0.25 * vclamp / (vclamp - vdd)  # R = 0 bound


@needs_ngspice
def test_ldo_load_step():
    m = run_example("ldo_load_step_tran.cir")
    assert abs(m["v_before"] - (3.3 - 0.01 * 5e-3)) < 1e-3
    assert abs(m["v_loaded"] - (3.3 - 0.2 * 5e-3)) < 1e-3
    assert 0.05 < m["dip"] < 0.19 * 0.8e-6 / 1e-6 + 0.01
    assert 3.33 < m["v_max_release"] < 3.45
    assert rel(m["i_in"], -(0.2 + 50e-6)) < 1e-3
    assert abs(m["v_dropout"] - 3.4 * 16.5 / (16.5 + 0.8)) < 3e-3


@needs_ngspice
def test_buck():
    m = run_example("buck_averaged_or_switching_tran.cir", timeout=120)
    vin, d, f, L, C, esr, ron, dcr = 12.0, 0.45, 500e3, 22e-6, 22e-6, 10e-3, 50e-3, 50e-3
    iout = 1.0
    vf = 2.67 * VT27 * math.log(iout / 0.86e-3 + 1) + 0.112 * iout
    vout = d * (vin - iout * ron) - (1 - d) * vf - iout * dcr
    assert rel(m["vout_sw_avg"], vout) < 0.01
    assert rel(m["vout_avg_model"], vout) < 0.01
    assert abs(m["vout_sw_avg"] - m["vout_avg_model"]) < 0.02
    assert rel(m["il_avg"], m["vout_sw_avg"] / 5.0) < 0.01
    dil = (vin - vout) * d / (f * L)
    assert rel(m["il_pp"], dil) < 0.05
    ripple = math.hypot(dil / (8 * f * C), dil * esr)
    assert 0.6 * ripple < m["vout_ripple_pp"] < 1.3 * ripple
    assert m["vout_peak_startup"] < 5.6


# ----------------------------------------------------------------------------
# KiCad export, vectors, errors, CLI
# ----------------------------------------------------------------------------
@needs_ngspice
def test_kicad10_export_with_injected_meas():
    res = spice_run.simulate(FIXTURES / "kicad10_rc_export.cir",
                             extra_lines=[".meas ac f3db when vdb(/out)=-3.0103"])
    assert rel(res["measures"]["f3db"], 1 / (2 * PI * 10e3 * 15.9e-9)) < 0.005


@needs_ngspice
def test_vectors_csv(tmp_path):
    rc = spice_run.main([str(EXAMPLES / "rc_lowpass_ac.cir"), "--vec", "vdb(out)", "--vec", "v(out)",
                         "--csv", str(tmp_path / "rc.csv"), "--json"])
    assert rc == 0
    header = (tmp_path / "rc.csv").read_text().splitlines()[0]
    assert header == "frequency,vdb(out),v(out).re,v(out).im"


@needs_ngspice
def test_vectors_png(tmp_path):
    pytest.importorskip("matplotlib")          # the plot is optional: the CSV test above runs without it
    rc = spice_run.main([str(EXAMPLES / "rc_lowpass_ac.cir"), "--vec", "vdb(out)", "--png", str(tmp_path / "rc.png"),
                         "--json"])
    assert rc == 0
    assert (tmp_path / "rc.png").stat().st_size > 5000


@needs_ngspice
def test_png_without_matplotlib_says_what_is_missing(tmp_path, monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def no_mpl(name, *a, **k):
        if name.split(".")[0] == "matplotlib":
            raise ImportError("no matplotlib")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_mpl)
    for m in [m for m in list(sys.modules) if m.split(".")[0] == "matplotlib"]:
        monkeypatch.delitem(sys.modules, m)
    rc = spice_run.main([str(EXAMPLES / "rc_lowpass_ac.cir"), "--vec", "vdb(out)", "--png", str(tmp_path / "rc.png"),
                         "--json"])
    assert rc == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "MISSING_DEPENDENCY"


@needs_ngspice
def test_expect_fail_and_missing_file(capsys):
    assert spice_run.main([str(EXAMPLES / "rc_lowpass_ac.cir"), "--expect", "fc=1000:1500"]) == 1
    assert spice_run.main(["/nonexistent/x.cir", "--json"]) == 2
    out = capsys.readouterr().out
    assert '"FILE_NOT_FOUND"' in out


@needs_ngspice
def test_operating_point_option():
    res = spice_run.simulate(EXAMPLES / "opamp_noninverting_ac.cir", op=True)
    # output offset = VOS * noise gain = 1 mV * 10.1 (plus the AOL error, negligible)
    assert abs(res["op"]["out"] - 1e-3 * 10.1) < 1e-4
    assert res["op"]["vcc"] == 5.0


@needs_ngspice
def test_simulation_error_is_reported(tmp_path):
    bad = tmp_path / "bad.cir"
    bad.write_text("bad\nV1 a 0 1\nM1 a a 0 NOMODEL\n.tran 1u 10u\n.end\n")
    rc = spice_run.main([str(bad), "--json"])
    assert rc == 2


@needs_ngspice
def test_rkm_value_trap_and_compat(tmp_path):
    """ngspice reads 4k7 as 4k unless LTspice compatibility is on; spice_run writes
    --param values as plain numbers."""
    net = tmp_path / "rkm.cir"
    net.write_text("rkm\nV1 a 0 1\nR1 a b 4k7\nR2 b 0 4k7\n.dc V1 0 1 0.5\n"
                   ".meas dc ia find i(V1) at=1\n.end\n")
    plain = spice_run.simulate(net)["measures"]["ia"]
    lt = spice_run.simulate(net, compat="lta")["measures"]["ia"]
    fixed = spice_run.simulate(net, params={"R1": "4k7", "R2": "4k7"})["measures"]["ia"]
    assert rel(plain, -1 / 8e3) < 1e-6        # 4k7 read as 4k: silent error
    assert rel(lt, -1 / 9.4e3) < 1e-6
    assert rel(fixed, -1 / 9.4e3) < 1e-6


def test_settings_precedence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOULDER_NGSPICE", "/env/ngspice")
    assert spice_run.resolve_settings()["ngspice"] == "/env/ngspice"
    (tmp_path / "boulder.toml").write_text('[spice_run]\nngspice = "/toml/ngspice"\ntimeout_s = 7\n'
                                           'compat = "ltpsa"\n')
    s = spice_run.resolve_settings()
    assert s == {"ngspice": "/toml/ngspice", "timeout_s": 7.0, "compat": "ltpsa"}
    s = spice_run.resolve_settings(ngspice="/flag/ngspice", timeout=3, compat="lt")
    assert s == {"ngspice": "/flag/ngspice", "timeout_s": 3.0, "compat": "lt"}


def test_missing_ngspice_binary(monkeypatch):
    with pytest.raises(spice_run.SpiceError) as exc:
        spice_run.find_ngspice("/nonexistent/ngspice")
    assert exc.value.code == "NGSPICE_NOT_FOUND"
