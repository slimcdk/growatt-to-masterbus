"""Tests for impedance_calc.py. Run from the plugin root:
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

import impedance_calc as ic  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "impedance_calc.py")
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
MIL = 0.0254


# ------------------------------------------------------------------ math


def test_elliptic_k_known_values():
    assert ic.ellip_k(0.0) == pytest.approx(math.pi / 2)
    # K(1/sqrt 2) = Gamma(1/4)^2 / (4 sqrt(pi))
    assert ic.ellip_k(1 / math.sqrt(2)) == pytest.approx(math.gamma(0.25) ** 2
                                                         / (4 * math.sqrt(math.pi)))
    assert ic.k_ratio(1 / math.sqrt(2)) == pytest.approx(1.0)


def test_hilberg_approximation_agrees_with_agm():
    # Steer sec. 3.8 / Qucs: K/K' ~ (1/pi) ln(2 (1+sqrt k)/(1-sqrt k)) for 0.707 < k <= 1
    for k in (0.75, 0.9, 0.99):
        approx = math.log(2 * (1 + math.sqrt(k)) / (1 - math.sqrt(k))) / math.pi
        assert ic.k_ratio(k) == pytest.approx(approx, rel=1e-4)


# ------------------------------------------------------------------ microstrip


def test_steer_microstrip_worked_example():
    # Steer sec. 3.5 example: w 600 um, h 635 um, er 4.1 -> a 0.991, b 0.541,
    # eps_eff 2.967, Z0(air) 129.7 ohm, Z0 75.3 ohm
    u = 600 / 635
    assert ic.hj_a(u) == pytest.approx(0.991, abs=0.001)
    assert ic.hj_b(4.1) == pytest.approx(0.541, abs=0.001)
    r = ic.microstrip_hj(0.600, 0.635, 0.0, 4.1)
    assert r["eps_eff"] == pytest.approx(2.967, abs=0.001)
    assert ic.hj_z01(u) == pytest.approx(129.7, abs=0.1)
    assert r["z0"] == pytest.approx(75.3, abs=0.05)


def test_mt094_ipc_microstrip_example():
    # ADI MT-094: W 20 mil, T 1.4 mil, H 10 mil, er 4.0 -> about 46 ohm; W ~8.3 mil -> 75 ohm
    assert ic.microstrip_ipc(20, 10, 1.4, 4.0) == pytest.approx(46, abs=0.5)
    assert ic.microstrip_ipc(8.3, 10, 1.4, 4.0) == pytest.approx(75, abs=0.5)


def test_an905_microstrip_example():
    # TI/National AN-905: w 0.127 cm, er 4.3, 1 oz, h 0.102 cm -> about 64 ohm (IPC form)
    assert ic.microstrip_ipc(1.27, 1.02, 0.035, 4.3) == pytest.approx(64, abs=0.5)
    # Hammerstad & Jensen agrees within a few percent here
    assert ic.microstrip_hj(1.27, 1.02, 0.035, 4.3)["z0"] == pytest.approx(64, rel=0.03)


def test_thickness_lowers_microstrip_impedance_and_vanishes_in_air():
    thin = ic.microstrip_hj(0.3, 0.2, 0.0, 4.4)["z0"]
    thick = ic.microstrip_hj(0.3, 0.2, 0.035, 4.4)["z0"]
    assert thick < thin
    r = ic.microstrip_hj(0.3, 0.2, 0.035, 1.0)
    assert r["eps_eff"] == pytest.approx(1.0)        # no dielectric: eps_eff stays 1


def test_eps_eff_bounds_and_trend():
    # Steer sec. 3.5: (er + 1)/2 < eps_eff < er, rising with w/h
    values = [ic.hj_eeff(u, 4.4) for u in (0.01, 0.1, 1, 10, 100)]
    assert all((4.4 + 1) / 2 < v < 4.4 for v in values)
    assert values == sorted(values)


# ------------------------------------------------------------------ coupled microstrip


def test_steer_coupled_microstrip_example():
    # Steer sec. 5.6 example (read from charts): alumina h 500 um, er 10, w 500 um,
    # s 250 um -> Z0e ~59, Z0o ~37 ohm, eps_ee ~7.28, eps_eo ~5.82
    r = ic.coupled_microstrip(0.5, 0.25, 0.5, 0.0, 10.0)
    assert r["z0e"] == pytest.approx(59, rel=0.02)
    assert r["z0o"] == pytest.approx(37, rel=0.02)
    assert r["eps_eff_even"] == pytest.approx(7.28, rel=0.01)
    assert r["eps_eff_odd"] == pytest.approx(5.82, rel=0.01)


def test_an905_differential_examples():
    # AN-905: 75 ohm lines, s 10 mil, h 20 mil -> 105 ohm; s 0.10 cm, h 0.076 cm -> ~128 ohm
    assert ic.diff_ipc_microstrip(75, 10, 20) == pytest.approx(105, abs=1)
    assert ic.diff_ipc_microstrip(75, 1.0, 0.76) == pytest.approx(128, rel=0.015)


def test_coupling_vanishes_at_wide_gap():
    single = ic.microstrip_hj(0.3, 0.2, 0.0, 4.4)["z0"]
    r = ic.coupled_microstrip(0.3, 20.0, 0.2, 0.0, 4.4)
    assert r["z0o"] == pytest.approx(single, rel=0.01)
    assert r["z0e"] == pytest.approx(single, rel=0.01)


# ------------------------------------------------------------------ stripline


def test_steer_stripline_example_and_exact_solution():
    # Steer sec. 3.7 example 1 (w 0.5 mm, b 1 mm, er 5.6, t 0): the closed form gives 42.3 ohm
    # (computed; the page prints 42.77); Cohn's exact zero-thickness value is 42.5 ohm.
    assert ic.stripline_steer(0.5, 1.0, 0.0, 5.6) == pytest.approx(42.31, abs=0.01)
    assert ic.stripline_exact_zero_t(0.5, 1.0, 5.6) == pytest.approx(42.47, abs=0.01)


@pytest.mark.parametrize("wb", [0.1, 0.2, 0.35, 0.5, 1.0, 2.0])
def test_stripline_closed_form_within_1_5_pct_of_exact(wb):
    assert ic.stripline_steer(wb, 1.0, 0.0, 1.0) == \
        pytest.approx(ic.stripline_exact_zero_t(wb, 1.0, 1.0), rel=0.015)


# Rogers design note "Design Equations for Broadside and Edgewise Stripline Couplers",
# edgewise table: (laminate thickness b in inch, s, w, coupling dB, Z0, laminate er).
# The stripline is two laminates, so the plane spacing is 2 x b (this reproduces all rows).
ROGERS = [
    (0.031, 0.005, 0.025, 9.74, 68.53, 2.20),   # RT/duroid 5880 (Dk 2.20, Rogers data sheet)
    (0.031, 0.005, 0.025, 9.74, 66.59, 2.33),   # RT/duroid 5870 (Dk 2.33)
    (0.030, 0.005, 0.020, 9.30, None, None),
    (0.025, 0.005, 0.015, 9.65, None, None),
    (0.025, 0.005, 0.010, 8.89, None, None),
    (0.030, 0.005, 0.025, 9.95, None, None),
]


@pytest.mark.parametrize("b,s,w,coupling_db,z0,er", ROGERS)
def test_rogers_edgewise_coupler_table(b, s, w, coupling_db, z0, er):
    ze, zo = ic.coupled_stripline_zero_t(w, s, 2 * b, er or 1.0)
    v = (ze - zo) / (ze + zo)
    assert -20 * math.log10(v) == pytest.approx(coupling_db, abs=0.01)
    if z0:
        assert math.sqrt(ze * zo) == pytest.approx(z0, abs=0.02)


def test_mom_matches_exact_zero_thickness():
    for wb in (0.2, 0.5, 1.0):
        num = ic.mom_stripline(wb, 0.5, 0.5, 0.0, 1.0)
        assert num == pytest.approx(ic.stripline_exact_zero_t(wb, 1.0, 1.0), rel=0.002)
    r = ic.mom_coupled_stripline(0.105, 0.105, 0.21, 0.21, 0.0, 1.0)
    ze, zo = ic.coupled_stripline_zero_t(0.105, 0.105, 0.42, 1.0)
    assert r["z0e"] == pytest.approx(ze, rel=0.002)
    assert r["z0o"] == pytest.approx(zo, rel=0.002)


def test_mom_thick_stripline_close_to_closed_form():
    # t/b = 0.04: Steer's formula and the numerical solution agree within 1 %
    for w in (0.105, 0.21, 0.42):
        b = 0.42 + 0.0175
        assert ic.mom_stripline(w, 0.21, 0.21, 0.0175, 1.0) == \
            pytest.approx(ic.stripline_steer(w, b, 0.0175, 1.0), rel=0.01)


def test_mom_converged():
    coarse = ic.mom_stripline(0.15, 0.1, 0.3, 0.0175, 4.3, n=16)
    fine = ic.mom_stripline(0.15, 0.1, 0.3, 0.0175, 4.3, n=32)
    assert coarse == pytest.approx(fine, rel=0.003)


def test_offset_stripline_between_symmetric_cases():
    z = ic.mom_stripline(0.15, 0.1, 0.3, 0.0175, 4.3)
    near = ic.mom_stripline(0.15, 0.1, 0.1, 0.0175, 4.3)
    far = ic.mom_stripline(0.15, 0.3, 0.3, 0.0175, 4.3)
    assert near < z < far
    par = ic.offset_stripline_parallel(0.15, 0.1, 0.3, 0.0175, 4.3)["z0"]
    assert par > z                                    # the derived approximation reads high
    assert ic.mom_stripline(0.15, 0.1, 0.3, 0.0175, 4.3) == \
        pytest.approx(ic.mom_stripline(0.15, 0.3, 0.1, 0.0175, 4.3), rel=1e-9)


def test_thick_copper_lowers_odd_mode_more_than_closed_forms_say():
    # copper side walls add odd-mode capacitance; Cohn's zero-thickness value is an upper bound
    r = ic.mom_coupled_stripline(0.105, 0.105, 0.21, 0.21, 0.035, 1.0)
    ze0, zo0 = ic.coupled_stripline_zero_t(0.105, 0.105, 0.455, 1.0)
    assert r["z0o"] < zo0 and r["z0e"] < ze0


# ------------------------------------------------------------------ grounded CPW


def test_cpwg_tends_to_cpw_on_thick_substrate():
    # h >> w + 2s: the bottom ground no longer matters (Qucs: Z = 30 pi / sqrt(eps) K'/K)
    k1 = 0.5 / 0.9
    cpw = 30 * math.pi / math.sqrt((12.85 + 1) / 2) / ic.k_ratio(k1)
    r = ic.cpwg(0.5, 0.2, 1000.0, 0.0, 12.85)
    assert r["z0"] == pytest.approx(cpw, rel=1e-4)
    assert r["eps_eff"] == pytest.approx((12.85 + 1) / 2, rel=1e-4)


def test_cpwg_hand_calculation():
    w, s, h, er = 0.3, 0.15, 0.2, 4.4
    k1 = w / (w + 2 * s)
    k3 = math.tanh(math.pi * w / (4 * h)) / math.tanh(math.pi * (w + 2 * s) / (4 * h))
    r1, r3 = ic.k_ratio(k1), ic.k_ratio(k3)
    e = 1 + r3 / (r1 + r3) * (er - 1)
    z = 60 * math.pi / math.sqrt(e) / (r1 + r3)
    r = ic.cpwg(w, s, h, 0.0, er)
    assert r["z0"] == pytest.approx(z) and r["eps_eff"] == pytest.approx(e)


def test_cpwg_side_grounds_lower_impedance():
    r = ic.cpwg(0.3, 0.15, 0.2, 0.035, 4.4)
    assert r["z0"] < ic.microstrip_hj(0.3, 0.2, 0.035, 4.4)["z0"]
    assert ic.cpwg(0.3, 0.15, 0.2, 0.035, 4.4)["z0"] < ic.cpwg(0.3, 0.15, 0.2, 0.0, 4.4)["z0"]


def test_cpwg_wide_gap_is_flagged():
    # with gap >> h the conformal-mapping result climbs above the plain microstrip value
    code, data = run_json("cpwg", "--h", "0.2104", "--t", "0.035", "--er", "4.4", "--w",
                          "0.372", "--s", "1.0")
    assert code == 0 and data["status"] == "warn"
    assert any("too wide" in w for w in data["details"]["warnings"])


def test_cpwg_gap_too_small_for_thickness():
    with pytest.raises(ic.UsageError):
        ic.cpwg(0.3, 0.02, 0.2, 0.035, 4.4)


# ------------------------------------------------------------------ field-solve regression
# Reference values from an offline 2-D finite-difference Laplace solve (not part of the plugin;
# grids of h/24, h/48 and h/96 with extrapolation; er 4.4, h 0.21 mm, grounded box at 12 h).
# The solver's own bias is about +0.3 % in Z (it read 0.3-0.4 % below Hammerstad & Jensen).

FD_COUPLED_ODD = [  # (w, s, t, Z0odd from the field solve)
    (0.0525, 0.0525, 0.0, 72.14),   # w/h 0.25: the Steer restatement gives 67.7 (-6 %)
    (0.84, 0.105, 0.0, 25.70),      # w/h 4: the Steer restatement gives 24.9 (-3 %)
    (0.21, 0.21, 0.0, 60.63),
    (0.21, 0.21, 0.035, 54.67),
    (0.21, 0.105, 0.035, 46.28),
    (0.105, 0.105, 0.035, 57.54),
]


@pytest.mark.parametrize("w,s,t,z_fd", FD_COUPLED_ODD)
def test_coupled_microstrip_against_field_solve(w, s, t, z_fd):
    r = ic.coupled_microstrip(w, s, 0.21, t, 4.4)
    assert r["z0o"] == pytest.approx(z_fd, rel=0.01 if t == 0 else 0.025)


@pytest.mark.parametrize("w,s,t,z_fd", [(0.315, 0.14, 0.0, 52.57), (0.315, 0.14, 0.035, 47.89),
                                        (0.315, 0.21, 0.035, 50.87),
                                        (0.21, 0.105, 0.035, 53.71)])
def test_cpwg_against_field_solve(w, s, t, z_fd):
    assert ic.cpwg(w, s, 0.21, t, 4.4)["z0"] == pytest.approx(z_fd, rel=0.035)


@pytest.mark.parametrize("w,t,z_fd", [(0.21, 0.0, 70.81), (0.21, 0.035, 66.21),
                                      (0.42, 0.0, 48.48), (0.42, 0.035, 46.44)])
def test_microstrip_against_field_solve(w, t, z_fd):
    assert ic.microstrip_hj(w, 0.21, t, 4.4)["z0"] == pytest.approx(z_fd, rel=0.005)


# ------------------------------------------------------------------ solvers / round trips


@pytest.mark.parametrize("st,g", [
    ("microstrip", {"h": 0.2104, "t": 0.035, "er": 4.4}),
    ("stripline", {"h": 0.2, "t": 0.0152, "er": 4.3}),
    ("offset-stripline", {"h1": 0.15, "h2": 0.45, "t": 0.0152, "er": 4.3}),
    ("cpwg", {"h": 0.2104, "t": 0.035, "er": 4.4, "s": 0.15}),
    ("diff-microstrip", {"h": 0.0994, "t": 0.035, "er": 4.1, "s": 0.15}),
    ("diff-stripline", {"h1": 0.2, "h2": 0.2, "t": 0.0152, "er": 4.3, "s": 0.2}),
])
def test_round_trip_width(st, g):
    target = 90.0 if st.startswith("diff") else 50.0
    base = {"w": None, "s": None, "h": None, "h1": None, "h2": None}
    base.update(g)
    w, _ = ic.solve(st, base, "w", target)
    assert w is not None
    base["w"] = w
    assert ic.primary(st, base) == pytest.approx(target, rel=1e-4)
    w2, _ = ic.solve(st, dict(base, w=None), "w", ic.primary(st, base))
    assert w2 == pytest.approx(w, rel=1e-3)


@pytest.mark.parametrize("st,g", [
    ("diff-microstrip", {"h": 0.2104, "t": 0.035, "er": 4.4, "w": 0.2}),
    ("diff-stripline", {"h1": 0.2, "h2": 0.2, "t": 0.0152, "er": 4.3, "w": 0.12}),
    ("cpwg", {"h": 0.2104, "t": 0.035, "er": 4.4, "w": 0.3}),
])
def test_round_trip_gap(st, g):
    base = {"s": None, "h": None, "h1": None, "h2": None}
    base.update(g)
    target = 50.0 if st == "cpwg" else 100.0
    s, _ = ic.solve(st, base, "s", target)
    assert s is not None
    base["s"] = s
    assert ic.primary(st, base) == pytest.approx(target, rel=1e-4)


def test_unreachable_target():
    g = {"w": None, "h": 0.2104, "t": 0.035, "er": 4.4}
    value, info = ic.solve("microstrip", g, "w", 400.0)
    assert value is None and info["z_at_lo_ohm"] < 400


# ------------------------------------------------------------------ CLI


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          cwd=cwd or HERE, env=ENV)


def run_json(*args, cwd=None):
    proc = run(*args, "--json", cwd=cwd)
    data = json.loads(proc.stdout)
    assert set(data) == {"status", "action", "summary", "details", "error"}
    assert data["action"] == "impedance_calc"
    return proc.returncode, data


def test_cli_preset_solve_width():
    code, data = run_json("microstrip", "--stackup", "jlc04161h-7628", "--target", "50")
    d = data["details"]
    assert code == 0 and d["mode"] == "solve-width"
    assert d["geometry_mm"]["h"] == 0.2104 and d["geometry_mm"]["er"] == 4.4
    assert d["sources_of_inputs"]["h"] == "preset jlc04161h-7628"
    assert d["result"]["z0_ohm"] == pytest.approx(50, abs=0.01)
    assert 0.3 < d["solved"]["value_mm"] < 0.45


def test_cli_forward_with_units_and_check():
    code, data = run_json("microstrip", "--h", "10mil", "--t", "1oz", "--er", "4.0",
                          "--w", "20mil", "--target", "50")
    d = data["details"]
    assert code == 0 and d["target_check"]["pass"]
    assert d["geometry_mm"]["w"] == pytest.approx(20 * MIL)
    code, data = run_json("microstrip", "--h", "10mil", "--t", "1oz", "--er", "4.0",
                          "--w", "20mil", "--target", "60")
    assert code == 1 and data["status"] == "fail"


def test_cli_tolerance_option():
    code, data = run_json("microstrip", "--h", "0.2", "--t", "0.035", "--er", "4.4", "--w",
                          "0.35", "--target", "52", "--tolerance", "1")
    assert data["details"]["target_check"]["tolerance_pct"] == 1


def test_cli_unreachable_target_fails():
    code, data = run_json("microstrip", "--stackup", "jlc04161h-7628", "--target", "300")
    assert code == 1 and data["status"] == "fail" and "not reachable" in data["summary"]


def test_cli_diff_solve_gap_and_fab_minimum_warning():
    code, data = run_json("diff-microstrip", "--stackup", "jlc04161h-3313", "--w", "0.12",
                          "--target", "90")
    d = data["details"]
    assert code == 0 and d["mode"] == "solve-gap"
    assert d["result"]["zdiff_ohm"] == pytest.approx(90, abs=0.01)
    code, data = run_json("diff-microstrip", "--stackup", "jlc04161h-3313", "--w", "0.07",
                          "--s", "0.15")
    assert data["status"] == "warn"
    assert any("minimum" in w for w in data["details"]["warnings"])


def test_cli_diff_microstrip_fields():
    code, data = run_json("diff-microstrip", "--h", "0.2", "--t", "0.035", "--er", "4.4",
                          "--w", "0.2", "--s", "0.2")
    r = data["details"]["result"]
    assert r["zdiff_ohm"] == pytest.approx(2 * r["z0_odd_ohm"])
    assert r["zcommon_ohm"] == pytest.approx(r["z0_even_ohm"] / 2)
    assert 0 < r["coupling_k"] < 1
    assert "ipc2141_zdiff_ohm" in data["details"]["checks"]


def test_cli_stripline_checks_present():
    code, data = run_json("stripline", "--h", "0.2", "--t", "0.0152", "--er", "4.3",
                          "--w", "0.15")
    c = data["details"]["checks"]
    assert code == 0
    assert set(c) >= {"numerical_z0_ohm", "ipc2141_z0_ohm", "exact_zero_thickness_z0_ohm"}
    assert data["details"]["result"]["plane_spacing_mm"] == pytest.approx(0.4152)


def test_cli_diff_stripline_offset_pair():
    code, data = run_json("diff-stripline", "--h1", "0.15", "--h2", "0.3", "--t", "0.0152",
                          "--er", "4.3", "--w", "0.12", "--s", "0.15")
    assert code == 0 and data["details"]["result"]["zdiff_ohm"] > 0
    code, data = run_json("diff-stripline", "--h", "0.2", "--h1", "0.15", "--t", "0.0152",
                          "--er", "4.3", "--w", "0.12", "--s", "0.15")
    assert code == 2


def test_cli_missing_and_bad_parameters():
    code, data = run_json("microstrip", "--h", "0.2", "--t", "0.035", "--w", "0.3")
    assert code == 2 and data["error"]["code"] == "MISSING_PARAMETER" and "--er" in data["summary"]
    code, data = run_json("microstrip", "--h", "0.2", "--t", "0.035", "--er", "4.4")
    assert code == 2
    code, data = run_json("microstrip", "--h", "0.2", "--t", "0.035", "--er", "0.5", "--w", "1")
    assert code == 2
    code, data = run_json("microstrip", "--h", "abc", "--t", "0.035", "--er", "4", "--w", "1")
    assert code == 2 and data["error"]["code"] == "BAD_VALUE"


def test_cli_option_not_for_structure():
    code, data = run_json("stripline", "--stackup", "jlc04161h-7628", "--w", "0.1")
    assert code == 2


def test_cli_unknown_stackup():
    code, data = run_json("microstrip", "--stackup", "jlc-xyz", "--target", "50")
    assert code == 2 and data["error"]["code"] == "BAD_STACKUP"


def test_cli_stackups_listing():
    code, data = run_json("stackups")
    s = data["details"]["stackups"]
    assert code == 0
    assert s["jlc04161h-7628"]["h"] == 0.2104 and s["jlc04161h-7628"]["er"] == 4.4
    assert s["jlc04161h-3313"]["h"] == 0.0994 and s["jlc04161h-3313"]["er"] == 4.1
    assert s["jlc-2layer-1.6"]["er"] == 4.5 and s["jlc-2layer-1.6"]["computed"]


def test_cli_usage_error_json():
    code, data = run_json("microstrip", "--nope", "1")
    assert code == 2 and data["status"] == "error"
    code, data = run_json()
    assert code == 2


def test_project_file_precedence(tmp_path):
    (tmp_path / "boulder.toml").write_text(
        "[impedance_calc]\nstackup = \"jlc04161h-7628\"\ner = 4.3\nbogus = 1\n")
    code, data = run_json("microstrip", "--target", "50", cwd=str(tmp_path))
    d = data["details"]
    assert code == 0
    assert d["geometry_mm"]["er"] == 4.3 and d["sources_of_inputs"]["er"].startswith("boulder")
    assert d["geometry_mm"]["h"] == 0.2104
    assert any("bogus" in n for n in d["notes"])
    code, data = run_json("microstrip", "--target", "50", "--er", "4.6", cwd=str(tmp_path))
    assert data["details"]["geometry_mm"]["er"] == 4.6


def test_mini_toml_reader():
    vals = ic.mini_toml_section("[impedance_calc]\nh = 0.2 # x\nstackup = 'jlc04161h-3313'\n",
                                "impedance_calc")
    assert vals == {"h": 0.2, "stackup": "jlc04161h-3313"}


def test_human_output_and_help():
    proc = run("cpwg", "--stackup", "jlc04161h-7628", "--s", "0.15", "--target", "50")
    assert proc.returncode == 0 and "solved w" in proc.stdout and "Z0 50.0 ohm" in proc.stdout
    proc = run("--help")
    assert proc.returncode == 0 and "microstrip" in proc.stdout
    proc = run("diff-microstrip", "--help")
    assert proc.returncode == 0 and "--stackup" in proc.stdout


def test_json_flag_before_structure():
    proc = run("--json", "microstrip", "--h", "0.2", "--t", "0.035", "--er", "4.4", "--w", "0.3")
    data = json.loads(proc.stdout)
    assert proc.returncode == 0 and data["details"]["result"]["z0_ohm"] > 0
