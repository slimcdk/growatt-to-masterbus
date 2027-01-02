#!/usr/bin/env python3
"""Controlled-impedance PCB traces: geometry -> Z0 / Zdiff, or target impedance -> width or gap.

Structures (sub-commands) and the models behind them:

  microstrip        surface microstrip, uncoated. Hammerstad & Jensen (1980) Z0 and
                    effective permittivity as restated in M. Steer, "Microwave and RF Design II"
                    sec. 3.5 (NC State University, LibreTexts), with the Hammerstad & Jensen
                    strip-thickness correction as restated in the Qucs technical papers ("Single
                    microstrip line"). Stated accuracy of the zero-thickness fit: eps_eff better
                    than 0.2 % for 0.01 <= w/h <= 100 and er <= 128, Z0 better than 0.1 %.
                    The IPC-2141 formula 87/sqrt(er+1.41)*ln(5.98h/(0.8w+t)) (ADI MT-094) is
                    printed as a cross-check only.
  stripline         symmetric stripline, h = dielectric from each face of the trace to its
                    plane, plane spacing b = 2h + t. Finite-thickness formula of Steer sec. 3.7
                    (stated: better than 1 % for w/(b-t) > 0.05 and t/b < 0.025). Cross-checks:
                    the numerical solution below, Cohn's exact zero-thickness result (the wide-gap
                    limit of the coupled-line moduli in Rogers' design note) and IPC-2141
                    (MT-094, about 6 %).
  offset-stripline  asymmetric stripline (h1 to one plane, h2 to the other). No primary source
                    that states a closed form could be read, so the value is a numerical
                    electrostatic solution (method of moments, below). The parallel-capacitance
                    estimate 2*Z1*Z2/(Z1+Z2) of two symmetric striplines (b1 = 2*h1 + t,
                    b2 = 2*h2 + t) is printed as a derived cross-check; it reads high when h2/h1
                    is large (about +3 % at 3:1, +6 % at 5:1, computed).
  cpwg              coplanar waveguide with a bottom ground (conductor-backed CPW): conformal
                    mapping with moduli k1 and k3 as given in the Qucs technical papers
                    ("Coplanar waveguides"); Gupta's thickness correction sets the effective
                    coplanar modulus k_e, the bottom-ground modulus k3 keeps the drawn geometry.
                    Side grounds are assumed wide and stitched to the bottom ground with vias.
  diff-microstrip   edge-coupled microstrip: Hammerstad & Jensen even/odd-mode formulas as
                    restated in Steer sec. 5.6 and the Qucs papers ("Parallel coupled microstrip
                    lines"; stated accuracy better than 1 % for 0.1 <= w/h <= 10). The two
                    restatements differ in the odd-mode term (Steer prints u^n(g), Qucs u^-n(g))
                    and in the even-mode exponent (a(u) vs a(mu)); the Qucs form is used: it
                    matched a 2-D finite-difference solve within 0.1 % at w/h = 0.25 and 4, the
                    Steer form was 3-6 % low (computed). Jansen's thickness correction (Qucs)
                    with the H&J single-strip width correction as dW. Zdiff = 2 * Z0odd. The
                    IPC-2141 form 2*Z0*(1 - 0.48*exp(-0.96*s/h)) (TI LVDS Owner's Manual
                    sec. 5.1; TI/National AN-905) is printed as a check.
  diff-stripline    edge-coupled stripline, symmetric (--h) or offset (--h1/--h2): numerical
                    solution (method of moments) including the copper thickness. Cohn's exact
                    zero-thickness even/odd formulas (Rogers' design note "Design Equations for
                    Broadside and Edgewise Stripline Couplers") and the IPC-2141 form
                    2*Z0*(1 - 0.347*exp(-2.9*s/b)) (TI LVDS Owner's Manual; AN-905, b = plane
                    spacing) are printed as checks for the symmetric case.
  stackups          list the built-in JLCPCB stackup presets.

Numerical stripline solver: one homogeneous dielectric between two grounded planes; the strip
perimeter is split into graded segments with uniform charge each (pulse basis, point
matching), using the image-series Green's function of the parallel-plate region. It matches
Cohn's exact results within 0.2 % (tests) and runs in well under a second.

Every structure reports Z0 (or Z0even, Z0odd, Zdiff, Zcommon), the effective permittivity,
the propagation delay tpd = sqrt(eps_eff)/c in ps/mm, and C and L per mm (Steer sec. 3.5).
Complete elliptic integrals use the arithmetic-geometric mean, K(k) = pi / (2 M(1, k'))
(NIST DLMF 19.8.5), so no K/K' approximation error enters.

Checked against a 2-D finite-difference field solve (computed, er 4.4, h 0.21 mm, 1 oz):
microstrip within 0.4 %, CPWG within about 3 %, coupled microstrip Zdiff within about 2 %
(Z0even up to 6 % low; the odd-mode eps_eff, hence the differential delay, reads high with
thick copper on tight gaps), stripline closed form within 0.7 % up to t/b = 0.08.

Directions:
  * forward: give --w (and --s for the coupled and CPW structures);
  * solve width: give --target (ohm) without --w; bisection over w;
  * solve gap: give --target and --w without --s (diff-microstrip, diff-stripline, cpwg).
With --target and a full geometry the result is checked against --tolerance (default 10 %,
the impedance tolerance JLCPCB states on its capabilities page).

Stackup presets (outer-layer structures only; --stackup NAME). Numbers read on
https://jlcpcb.com/impedance and https://jlcpcb.com/capabilities/pcb-capabilities on
11 Oct 2026; JLCPCB gives no test frequency for its dielectric constants:
  jlc04161h-7628  L1 over L2: 7628 prepreg 0.2104 mm, er 4.4, outer copper 0.035 mm
  jlc04161h-3313  L1 over L2: 3313 prepreg 0.0994 mm, er 4.1, outer copper 0.035 mm
  jlc04161h-2116  L1 over L2: 2116 prepreg 0.1164 mm, er 4.16, outer copper 0.035 mm
  jlc04161h-1080  L1 over L2: 1080 prepreg 0.0764 mm, er 3.91, outer copper 0.035 mm
  jlc-2layer-1.6  er 4.5 (FR-4, 2-layer), copper 0.035 mm (1 oz); h = 1.53 mm is COMPUTED
                  as 1.6 mm nominal minus two copper layers (JLCPCB does not publish the core
                  thickness; board thickness tolerance is +/-10 %)
Solder mask is not modelled: JLCPCB's mask (er 3.8, about 0.6 mil over traces, 1.2 mil over
laminate) lowers a microstrip impedance by a few percent; use JLCPCB's impedance calculator
or a field solver for the final numbers.

Accuracy: closed forms are design estimates. Order controlled impedance from the fab and let
its field solver set the final width; the fab adjusts width within its tolerance.

Units: lengths in mm; a suffix selects another unit: 5mil, 35um, 0.2mm. Impedances in ohm.

Examples:
    impedance_calc.py microstrip --h 0.2104 --er 4.4 --t 0.035 --w 0.35
    impedance_calc.py microstrip --stackup jlc04161h-7628 --target 50
    impedance_calc.py cpwg --stackup jlc04161h-7628 --s 0.15 --target 50
    impedance_calc.py diff-microstrip --stackup jlc04161h-3313 --s 0.15 --target 90
    impedance_calc.py diff-microstrip --stackup jlc04161h-7628 --w 0.2 --target 100
    impedance_calc.py stripline --h 0.2 --t 0.0152 --er 4.3 --target 50
    impedance_calc.py offset-stripline --h1 0.15 --h2 0.45 --t 0.0152 --er 4.3 --w 0.15
    impedance_calc.py diff-stripline --h 0.2 --t 0.0152 --er 4.3 --w 0.12 --s 0.2 --json
    impedance_calc.py stackups

Configuration precedence: command-line flag > [impedance_calc] section of boulder.toml
(current directory or a parent; tomllib on 3.11+, tomli if installed, else a small built-in
reader) > stackup preset > built-in default. Keys: stackup, h, h1, h2, er, t, w, s, target,
tolerance. Heights, er and copper thickness have no default: give them or a preset.
No environment variables are read.

Exit codes: 0 ok or warn, 1 check failed (target outside tolerance, or the target cannot be
reached inside the searched width or gap range), 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

ACTION = "impedance_calc"

ETA0 = 376.730313668            # ohm, free-space wave impedance (CODATA 2018, mu0 * c)
C0 = 299792458.0                # m/s, exact
PS_PER_MM_VACUUM = 1e9 / C0     # ps per mm at eps_eff = 1 (3.3356 ps/mm)
DEFAULT_TOLERANCE_PCT = 10.0    # JLCPCB capabilities page: impedance control +/-10 %

JLC_SOURCES = ["https://jlcpcb.com/impedance (read 2026-10-11)",
               "https://jlcpcb.com/capabilities/pcb-capabilities (read 2026-10-11)"]
JLC_MASK = {"over_laminate_mil": 1.2, "over_trace_mil": 0.6, "between_traces_mil": 1.2,
            "er": 3.8}
JLC_MIN_TRACE_MM = {"2-layer": 0.10, "4-layer": 0.09}   # 1 oz, capabilities page

STACKUPS: Dict[str, Dict[str, Any]] = {
    "jlc04161h-7628": {"board": "4-layer 1.6 mm", "h": 0.2104, "er": 4.4, "t": 0.035,
                       "dielectric": "7628 x1 prepreg between L1 and L2 (L4 over L3 the same)",
                       "computed": [], "min_trace_mm": JLC_MIN_TRACE_MM["4-layer"]},
    "jlc04161h-3313": {"board": "4-layer 1.6 mm", "h": 0.0994, "er": 4.1, "t": 0.035,
                       "dielectric": "3313 x1 prepreg between L1 and L2 (L4 over L3 the same)",
                       "computed": [], "min_trace_mm": JLC_MIN_TRACE_MM["4-layer"]},
    "jlc04161h-2116": {"board": "4-layer 1.6 mm", "h": 0.1164, "er": 4.16, "t": 0.035,
                       "dielectric": "2116 x1 prepreg between L1 and L2 (L4 over L3 the same)",
                       "computed": [], "min_trace_mm": JLC_MIN_TRACE_MM["4-layer"]},
    "jlc04161h-1080": {"board": "4-layer 1.6 mm", "h": 0.0764, "er": 3.91, "t": 0.035,
                       "dielectric": "1080 x1 prepreg between L1 and L2 (L4 over L3 the same)",
                       "computed": [], "min_trace_mm": JLC_MIN_TRACE_MM["4-layer"]},
    "jlc-2layer-1.6": {"board": "2-layer 1.6 mm", "h": 1.53, "er": 4.5, "t": 0.035,
                       "dielectric": "FR-4 core, top over bottom copper",
                       "computed": ["h = 1.6 mm nominal board - 2 x 0.035 mm copper (computed; "
                                    "JLCPCB does not publish the 2-layer core thickness; "
                                    "board thickness tolerance +/-10 %)"],
                       "min_trace_mm": JLC_MIN_TRACE_MM["2-layer"]},
}

STRUCTURES = ("microstrip", "stripline", "offset-stripline", "cpwg", "diff-microstrip",
              "diff-stripline")
OUTER = ("microstrip", "cpwg", "diff-microstrip")


class UsageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ math helpers


def agm(a: float, g: float) -> float:
    """Arithmetic-geometric mean (DLMF 19.8.1)."""
    for _ in range(60):
        if abs(a - g) <= 1e-15 * a:
            break
        a, g = (a + g) / 2.0, math.sqrt(a * g)
    return (a + g) / 2.0


def ellip_k(k: float) -> float:
    """Complete elliptic integral of the first kind, modulus k (DLMF 19.8.5)."""
    if not 0.0 <= k < 1.0:
        raise ValueError("elliptic modulus must be in [0, 1)")
    kp = math.sqrt((1.0 - k) * (1.0 + k))
    return math.pi / (2.0 * agm(1.0, kp))


def k_ratio(k: float) -> float:
    """K(k) / K'(k) with K'(k) = K(k'), k' = sqrt(1 - k^2)."""
    kp = math.sqrt((1.0 - k) * (1.0 + k))
    return ellip_k(k) / ellip_k(kp)


def coth(x: float) -> float:
    return 1.0 / math.tanh(x)


def sech(x: float) -> float:
    return 1.0 / math.cosh(x)


# ------------------------------------------------------------------ microstrip (H&J)


def hj_z01(u: float) -> float:
    """Air-filled microstrip impedance for normalised width u = w/h (Steer eq. 3.5.13/14)."""
    f1 = 6.0 + (2.0 * math.pi - 6.0) * math.exp(-((30.666 / u) ** 0.7528))
    return ETA0 / (2.0 * math.pi) * math.log(f1 / u + math.sqrt(1.0 + (2.0 / u) ** 2))


def hj_a(u: float) -> float:
    return (1.0 + math.log((u ** 4 + (u / 52.0) ** 2) / (u ** 4 + 0.432)) / 49.0
            + math.log(1.0 + (u / 18.1) ** 3) / 18.7)


def hj_b(er: float) -> float:
    return 0.564 * ((er - 0.9) / (er + 3.0)) ** 0.053


def hj_eeff(u: float, er: float) -> float:
    """Effective permittivity, zero thickness (Steer eq. 3.5.9-11)."""
    return (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * (1.0 + 10.0 / u) ** (-hj_a(u) * hj_b(er))


def hj_thickness_du(u: float, t_n: float, er: float) -> Tuple[float, float]:
    """Hammerstad & Jensen width corrections (Qucs eq. 11.22-11.23), normalised to h.
    Returns (du1 for the homogeneous medium, dur for the mixed medium)."""
    if t_n <= 0.0:
        return 0.0, 0.0
    du1 = t_n / math.pi * math.log(1.0 + 4.0 * math.e
                                   / (t_n * coth(math.sqrt(6.517 * u)) ** 2))
    dur = 0.5 * du1 * (1.0 + sech(math.sqrt(er - 1.0)))
    return du1, dur


def microstrip_hj(w: float, h: float, t: float, er: float) -> Dict[str, float]:
    u = w / h
    du1, dur = hj_thickness_du(u, t / h, er)
    u1, ur = u + du1, u + dur
    z01_r = hj_z01(ur)
    e_r = hj_eeff(ur, er)
    eeff = e_r * (hj_z01(u1) / z01_r) ** 2
    z0 = z01_r / math.sqrt(e_r)
    return {"z0": z0, "eps_eff": eeff, "u": u, "du_homogeneous": du1, "du_mixed": dur}


def microstrip_ipc(w: float, h: float, t: float, er: float) -> float:
    """IPC-2141 surface microstrip (ADI MT-094 eq. 3)."""
    arg = 5.98 * h / (0.8 * w + t)
    if arg <= 1.0:
        return float("nan")
    return 87.0 / math.sqrt(er + 1.41) * math.log(arg)


# ------------------------------------------------------------------ stripline


def stripline_steer(w: float, b: float, t: float, er: float) -> float:
    """Symmetric stripline with finite thickness (Steer sec. 3.7 eq. 1-3); b = plane spacing."""
    x = w / b
    tb = t / b
    weff = x - (0.35 - x) ** 2 / (1.0 + 12.0 * tb) if x < 0.35 else x
    if tb > 0.0:
        cf = (2.0 / math.pi * math.log(1.0 / (1.0 - tb) + 1.0)
              - tb / math.pi * math.log(1.0 / (1.0 - tb) ** 2 - 1.0))
    else:
        cf = 2.0 * math.log(2.0) / math.pi
    return 30.0 * math.pi / math.sqrt(er) * (1.0 - tb) / (weff + cf)


def stripline_exact_zero_t(w: float, b: float, er: float) -> float:
    """Exact zero-thickness symmetric stripline: 30*pi/sqrt(er) * K(k')/K(k), k = tanh(pi*w/2b)
    (the wide-gap limit of Cohn's coupled-stripline moduli in Rogers' design note)."""
    k = math.tanh(math.pi * w / (2.0 * b))
    return 30.0 * math.pi / math.sqrt(er) / k_ratio(k)


def stripline_ipc(w: float, b: float, t: float, er: float) -> float:
    """IPC-2141 symmetric stripline (ADI MT-094 eq. 7), b = plane spacing."""
    arg = 1.9 * b / (0.8 * w + t)
    if arg <= 1.0:
        return float("nan")
    return 60.0 / math.sqrt(er) * math.log(arg)


def offset_stripline_parallel(w: float, h1: float, h2: float, t: float, er: float
                              ) -> Dict[str, float]:
    """Parallel-capacitance approximation (derived, cross-check only): the strip sees half of a
    symmetric stripline of spacing 2*h1 + t towards one plane and half of one of spacing
    2*h2 + t towards the other. Reads high when h2/h1 is large."""
    z1 = stripline_steer(w, 2.0 * h1 + t, t, er)
    z2 = stripline_steer(w, 2.0 * h2 + t, t, er)
    return {"z0": 2.0 * z1 * z2 / (z1 + z2), "z_sym_h1": z1, "z_sym_h2": z2}


# ------------------------------------------------------------------ grounded CPW


def cpwg(w: float, s: float, h: float, t: float, er: float) -> Dict[str, float]:
    """Conductor-backed coplanar waveguide (Qucs technical papers, "Coplanar waveguides")."""
    if t > 0.0:
        delta = 1.25 * t / math.pi * (1.0 + math.log(4.0 * math.pi * w / t))
    else:
        delta = 0.0
    we, se = w + delta, s - delta
    if se <= 0.0:
        raise UsageError("BAD_GEOMETRY", "gap too small for the copper thickness "
                                         "(Gupta correction makes the effective gap <= 0)")
    # Gupta's correction defines the effective coplanar modulus k_e (Qucs sec. 12.1, "thickness
    # correction"); the backside-ground modulus k3 keeps the drawn geometry.
    k1 = we / (we + 2.0 * se)
    k3 = math.tanh(math.pi * w / (4.0 * h)) / math.tanh(math.pi * (w + 2.0 * s) / (4.0 * h))
    r1, r3 = k_ratio(k1), k_ratio(k3)
    q = r3 / (r1 + r3)
    eeff = 1.0 + q * (er - 1.0)
    z0 = 60.0 * math.pi / math.sqrt(eeff) / (r1 + r3)
    return {"z0": z0, "eps_eff": eeff, "k1": k1, "k3": k3, "filling_factor": q,
            "thickness_delta": delta}


# ------------------------------------------------------------------ coupled microstrip


def _hj_coupled_zero_t(u: float, g: float, er: float, ue: float, uo: float
                       ) -> Dict[str, float]:
    """Hammerstad & Jensen even/odd mode for normalised widths ue (even) and uo (odd), gap g."""
    psi = 1.0 + g / 1.45 + g ** 2.09 / 3.95
    alpha = 0.5 * math.exp(-g)
    m = (0.2175 + (4.113 + (20.36 / g) ** 6) ** -0.251
         + math.log(g ** 10 / (1.0 + (g / 13.8) ** 10)) / 323.0)
    theta = 1.729 + 1.175 * math.log(1.0 + 0.627 / (g + 0.327 * g ** 2.17))
    beta = (0.2306 + math.log(g ** 10 / (1.0 + (g / 3.73) ** 10)) / 301.8
            + math.log(1.0 + 0.646 * g ** 1.175) / 5.3)
    n = ((1.0 / 17.7 + math.exp(-6.424 - 0.76 * math.log(g) - (g / 0.23) ** 5))
         * math.log((10.0 + 68.3 * g * g) / (1.0 + 32.5 * g ** 3.093)))

    def phi_e(x: float) -> float:
        return 0.8645 * x ** 0.172 / (psi * (alpha * x ** m + (1.0 - alpha) * x ** -m))

    def phi_o(x: float) -> float:
        return phi_e(x) - theta / psi * math.exp(beta * x ** -n * math.log(x))

    z_e_air = hj_z01(ue) / (1.0 - hj_z01(ue) * phi_e(ue) / ETA0)
    z_o_air = hj_z01(uo) / (1.0 - hj_z01(uo) * phi_o(uo) / ETA0)

    mu = g * math.exp(-g) + ue * (20.0 + g * g) / (10.0 + g * g)
    e_even = (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * (1.0 + 10.0 / mu) ** (-hj_a(mu) * hj_b(er))
    p = math.exp(-0.745 * g ** 0.295) / math.cosh(g ** 0.68)
    q = math.exp(-1.366 - g)
    r = 1.0 + 0.15 * (1.0 - math.exp(1.0 - (er - 1.0) ** 2 / 8.2) / (1.0 + g ** -6))
    fo1 = 1.0 - math.exp(-0.179 * g ** 0.15
                         - 0.328 * g ** r / math.log(math.e + (g / 7.0) ** 2.8))
    fo = fo1 * math.exp(p * math.log(uo) + q * math.sin(math.pi * math.log10(uo)))
    e_odd = ((er + 1.0) / 2.0
             + (er - 1.0) / 2.0 * fo * (1.0 + 10.0 / uo) ** (-hj_a(uo) * hj_b(er)))
    return {"z0e": z_e_air / math.sqrt(e_even), "z0o": z_o_air / math.sqrt(e_odd),
            "eps_eff_even": e_even, "eps_eff_odd": e_odd}


def coupled_microstrip(w: float, s: float, h: float, t: float, er: float) -> Dict[str, float]:
    """Edge-coupled microstrip, H&J zero-thickness model with Jansen's thickness correction."""
    u, g = w / h, s / h
    ue = uo = u
    if t > 0.0:
        # dW: single-strip width correction. Hammerstad-Bekkadal's form was unreadable in the
        # source; the H&J homogeneous-medium value stands in (it tracked a 2-D finite-difference
        # solve of Zdiff within about 2 % for 1 oz copper, computed; Z0even reads ~4 % low)
        du1, _ = hj_thickness_du(u, t / h, er)
        dw = du1 * h
        dt = 2.0 * t * h / (s * er)
        we = w + dw * (1.0 - 0.5 * math.exp(-0.69 * dw / dt))
        ue, uo = we / h, (we + dt) / h
    res = _hj_coupled_zero_t(u, g, er, ue, uo)
    res.update({"u": u, "g": g, "u_even_eff": ue, "u_odd_eff": uo})
    return res


def diff_ipc_microstrip(z0: float, s: float, h: float) -> float:
    """IPC-2141 edge-coupled microstrip (TI LVDS Owner's Manual sec. 5.1, AN-905)."""
    return 2.0 * z0 * (1.0 - 0.48 * math.exp(-0.96 * s / h))


# ------------------------------------------------------------------ coupled stripline


def coupled_stripline_zero_t(w: float, s: float, b: float, er: float) -> Tuple[float, float]:
    """Cohn's exact zero-thickness edge-coupled stripline (Rogers design note)."""
    a = math.tanh(math.pi * w / (2.0 * b))
    c = math.pi * (w + s) / (2.0 * b)
    ke = a * math.tanh(c)
    ko = a * coth(c)
    if ko >= 1.0:
        ko = 1.0 - 1e-15
    z = 30.0 * math.pi / math.sqrt(er)
    return z / k_ratio(ke), z / k_ratio(ko)


def diff_ipc_stripline(z0: float, s: float, b: float) -> float:
    """IPC-2141 edge-coupled stripline (TI LVDS Owner's Manual; AN-905), b = plane spacing."""
    return 2.0 * z0 * (1.0 - 0.347 * math.exp(-2.9 * s / b))


# ------------------------------------------------------------------ numerical stripline (MoM)
#
# For the stripline family in one homogeneous dielectric the script also solves the
# electrostatic problem directly (method of moments, pulse basis, point matching). The
# potential of a unit line charge at (xq, yq) between grounded planes y = 0 and y = b
# follows from the method of images:
#     phi = 1/(4 pi eps) * ln[1 + 2 sin(pi yp/b) sin(pi yq/b) / (cosh(pi dx/b) - cos(pi dy/b))]
# The strip perimeter is cut into segments graded towards the corners; mirror symmetry
# about x = 0 gives the single line (images in phase), the even mode (in phase) and the odd
# mode (anti-phase) of an edge-coupled pair. Z0 = 1 / (c * C_air * sqrt(er)). Checked in the
# tests against Cohn's exact zero-thickness results (within 0.2 %).

_GL4 = [(-0.8611363115940526, 0.3478548451374538), (-0.3399810435848563, 0.6521451548625461),
        (0.3399810435848563, 0.6521451548625461), (0.8611363115940526, 0.3478548451374538)]


def _gauss_legendre(n: int) -> List[Tuple[float, float]]:
    pts = []
    for i in range(1, n + 1):
        x = math.cos(math.pi * (i - 0.25) / (n + 0.5))
        dp = 1.0
        for _ in range(100):
            p0, p1 = 1.0, x
            for k in range(2, n + 1):
                p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
            dp = n * (x * p1 - p0) / (x * x - 1.0)
            dx = p1 / dp
            x -= dx
            if abs(dx) < 1e-15:
                break
        pts.append((x, 2.0 / ((1.0 - x * x) * dp * dp)))
    return pts


_GL16 = _gauss_legendre(16)
MOM_SEGMENTS = 20


def _green(xp: float, yp: float, xq: float, yq: float, b: float) -> float:
    """Potential of a unit line charge between grounded planes, in units of 1/(2 pi eps)."""
    k = math.pi / b
    ax = k * abs(xp - xq)
    if ax > 300.0:
        return 0.0
    den = math.cosh(ax) - math.cos(k * (yp - yq))
    return 0.5 * math.log1p(2.0 * math.sin(k * yp) * math.sin(k * yq) / den)


def _graded(a: float, c: float, n: int, both: bool) -> List[float]:
    if both:
        return [a + (c - a) * 0.5 * (1.0 - math.cos(math.pi * i / n)) for i in range(n + 1)]
    return [a + (c - a) * math.sin(0.5 * math.pi * i / n) for i in range(n + 1)]


def _strip_segments(x0: float, x1: float, y0: float, t: float, n: int, half: bool
                    ) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Perimeter of the strip x0..x1, y0..y0+t; with half=True x0 lies on the symmetry line."""
    xs = _graded(x0, x1, n, both=not half)
    segs = []
    if t <= 0.0:
        return [((xs[i], y0), (xs[i + 1], y0)) for i in range(n)]
    nt = max(2, int(round(n * 0.25)))
    ys = _graded(y0, y0 + t, nt, both=True)
    for i in range(n):
        segs.append(((xs[i], y0), (xs[i + 1], y0)))
        segs.append(((xs[i], y0 + t), (xs[i + 1], y0 + t)))
    for i in range(nt):
        segs.append(((x1, ys[i]), (x1, ys[i + 1])))
        if not half:
            segs.append(((x0, ys[i]), (x0, ys[i + 1])))
    return segs


def _solve_dense(a: List[List[float]], rhs: List[float]) -> List[float]:
    n = len(a)
    m = [row[:] + [rhs[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        rc = m[c]
        piv = rc[c]
        for r in range(c + 1, n):
            f = m[r][c] / piv
            if f:
                rr = m[r]
                for k in range(c, n + 1):
                    rr[k] -= f * rc[k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def _mom_charge(segs: List[Tuple[Tuple[float, float], Tuple[float, float]]], b: float,
                mirror: int) -> float:
    """Charge per unit length (units of 2 pi eps) on the strip at 1 V; mirror image about
    x = 0 with sign +1 (in phase), -1 (anti-phase) or 0 (none)."""
    n = len(segs)
    mids = [((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0) for p, q in segs]
    lens = [math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in segs]
    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        xp, yp = mids[i]
        row = mat[i]
        for j in range(n):
            (ax, ay), (cx, cy) = segs[j]
            ln_ = lens[j]
            dist = math.hypot(mids[j][0] - xp, mids[j][1] - yp)
            quad = _GL16 if dist < 2.5 * ln_ else _GL4
            acc = 0.0
            if i == j:
                acc = -ln_ * (math.log(ln_ / 2.0) - 1.0)      # integral of -ln r
                for u, wgt in quad:
                    xq = ax + (cx - ax) * (u + 1.0) / 2.0
                    yq = ay + (cy - ay) * (u + 1.0) / 2.0
                    r = math.hypot(xq - xp, yq - yp)
                    acc += wgt * ln_ / 2.0 * (_green(xp, yp, xq, yq, b) + math.log(r))
            else:
                for u, wgt in quad:
                    xq = ax + (cx - ax) * (u + 1.0) / 2.0
                    yq = ay + (cy - ay) * (u + 1.0) / 2.0
                    acc += wgt * ln_ / 2.0 * _green(xp, yp, xq, yq, b)
            if mirror:
                quad_m = _GL16 if abs(xp + mids[j][0]) < 2.5 * ln_ else _GL4
                img = 0.0
                for u, wgt in quad_m:
                    xq = ax + (cx - ax) * (u + 1.0) / 2.0
                    yq = ay + (cy - ay) * (u + 1.0) / 2.0
                    img += wgt * ln_ / 2.0 * _green(xp, yp, -xq, yq, b)
                acc += mirror * img
            row[j] = acc
    sig = _solve_dense(mat, [1.0] * n)
    return sum(sg * ln_ for sg, ln_ in zip(sig, lens))


def mom_stripline(w: float, h1: float, h2: float, t: float, er: float,
                  n: int = MOM_SEGMENTS) -> float:
    """Single strip of width w, thickness t, h1 above the lower plane and h2 below the upper."""
    b = h1 + t + h2
    q = 2.0 * _mom_charge(_strip_segments(0.0, w / 2.0, h1, t, n, half=True), b, +1)
    return ETA0 / (2.0 * math.pi) / q / math.sqrt(er)


def mom_coupled_stripline(w: float, s: float, h1: float, h2: float, t: float, er: float,
                          n: int = MOM_SEGMENTS) -> Dict[str, float]:
    """Edge-coupled pair (gap s) between planes; returns even- and odd-mode impedances."""
    b = h1 + t + h2
    segs = _strip_segments(s / 2.0, s / 2.0 + w, h1, t, n, half=False)
    z = ETA0 / (2.0 * math.pi) / math.sqrt(er)
    return {"z0e": z / _mom_charge(segs, b, +1), "z0o": z / _mom_charge(segs, b, -1)}


# ------------------------------------------------------------------ evaluation


def line_params(z: float, eeff: float) -> Dict[str, float]:
    """Delay, capacitance and inductance per mm of a TEM / quasi-TEM line (Steer sec. 3.5)."""
    tpd = math.sqrt(eeff) * PS_PER_MM_VACUUM
    return {"delay_ps_per_mm": tpd, "c_pf_per_mm": tpd / z, "l_nh_per_mm": tpd * z / 1000.0}


def _pct(a: float, b: float) -> float:
    return 100.0 * (a / b - 1.0)


def evaluate(st: str, g: Dict[str, float]) -> Dict[str, Any]:
    """Compute one structure. g holds w, s, h, h1, h2, t, er in mm (er dimensionless)."""
    w, t, er = g["w"], g["t"], g["er"]
    warnings: List[str] = []
    notes: List[str] = []
    checks: Dict[str, Any] = {}
    out: Dict[str, Any] = {}
    if st == "microstrip":
        h = g["h"]
        r = microstrip_hj(w, h, t, er)
        out = {"z0_ohm": r["z0"], "eps_eff": r["eps_eff"], **line_params(r["z0"], r["eps_eff"])}
        checks["ipc2141_z0_ohm"] = microstrip_ipc(w, h, t, er)
        out["primary"] = r["z0"]
        model = "Hammerstad & Jensen with thickness correction (uncoated)"
        if not 0.01 <= w / h <= 100.0:
            warnings.append(f"w/h = {w / h:.3g} is outside 0.01-100, the range stated for the "
                            "Hammerstad & Jensen fit")
        notes.append("IPC-2141 check: ADI MT-094 calls it most accurate for 50-100 ohm; "
                     "AN-905 gives about 3 % error for w <= 2h")
    elif st == "stripline":
        h = g["h"]
        b = 2.0 * h + t
        z = stripline_steer(w, b, t, er)
        num = mom_stripline(w, h, h, t, er)
        out = {"z0_ohm": z, "eps_eff": er, "plane_spacing_mm": b, **line_params(z, er),
               "primary": z}
        checks = {"numerical_z0_ohm": num, "ipc2141_z0_ohm": stripline_ipc(w, b, t, er),
                  "exact_zero_thickness_z0_ohm": stripline_exact_zero_t(w, b, er)}
        model = "Steer sec. 3.7 finite-thickness stripline"
        if not (w / (b - t) > 0.05 and t / b < 0.025):
            notes.append(f"outside the range stated for 1 % accuracy (w/(b-t) > 0.05 and "
                         f"t/b < 0.025; here t/b = {t / b:.3f}); the numerical solution "
                         f"differs by {_pct(z, num):+.1f} %")
        if abs(_pct(z, num)) > 2.0:
            warnings.append(f"closed form and numerical solution differ by {_pct(z, num):+.1f} %:"
                            f" trust the numerical value ({num:.1f} ohm)")
    elif st == "offset-stripline":
        h1, h2 = g["h1"], g["h2"]
        z = mom_stripline(w, h1, h2, t, er)
        par = offset_stripline_parallel(w, h1, h2, t, er)
        out = {"z0_ohm": z, "eps_eff": er, "plane_spacing_mm": h1 + t + h2,
               **line_params(z, er), "primary": z}
        checks = {"parallel_approximation_z0_ohm": par["z0"],
                  "symmetric_with_h1_z0_ohm": par["z_sym_h1"],
                  "symmetric_with_h2_z0_ohm": par["z_sym_h2"]}
        model = "numerical (method of moments), homogeneous dielectric"
        notes.append("no closed form from a primary source was found for offset stripline; the "
                     "value is a numerical electrostatic solution")
    elif st == "cpwg":
        h, s = g["h"], g["s"]
        r = cpwg(w, s, h, t, er)
        out = {"z0_ohm": r["z0"], "eps_eff": r["eps_eff"], **line_params(r["z0"], r["eps_eff"]),
               "primary": r["z0"]}
        z_ms = microstrip_hj(w, h, t, er)["z0"]
        checks = {"microstrip_same_width_z0_ohm": z_ms,
                  "gupta_thickness_delta_mm": r["thickness_delta"]}
        model = "conductor-backed CPW (Qucs), Gupta thickness correction on the coplanar modulus"
        if r["z0"] >= z_ms:
            warnings.append(f"CPWG result {r['z0']:.1f} ohm is not below the plain microstrip "
                            f"{z_ms:.1f} ohm: the gap is too wide for the conformal-mapping "
                            "model (side grounds can only lower Z); treat it as microstrip")
        elif s > h:
            notes.append(f"gap/h = {s / h:.2f}: the model was checked against a field solve "
                         "only up to gap/h = 1")
        notes.append("side grounds assumed wide and stitched to the bottom ground with vias "
                     "along the line; the thickness correction is first order")
    elif st == "diff-microstrip":
        h, s = g["h"], g["s"]
        r = coupled_microstrip(w, s, h, t, er)
        zd = 2.0 * r["z0o"]
        out = {"zdiff_ohm": zd, "z0_odd_ohm": r["z0o"], "z0_even_ohm": r["z0e"],
               "zcommon_ohm": r["z0e"] / 2.0,
               "coupling_k": (r["z0e"] - r["z0o"]) / (r["z0e"] + r["z0o"]),
               "eps_eff_odd": r["eps_eff_odd"], "eps_eff_even": r["eps_eff_even"],
               "delay_odd_ps_per_mm": math.sqrt(r["eps_eff_odd"]) * PS_PER_MM_VACUUM,
               "delay_even_ps_per_mm": math.sqrt(r["eps_eff_even"]) * PS_PER_MM_VACUUM,
               "single_trace_z0_ohm": microstrip_hj(w, h, t, er)["z0"], "primary": zd}
        z0_ipc = microstrip_ipc(w, h, t, er)
        checks["ipc2141_zdiff_ohm"] = diff_ipc_microstrip(z0_ipc, s, h)
        model = "Hammerstad & Jensen coupled microstrip, Jansen thickness correction (uncoated)"
        if not 0.1 <= w / h <= 10.0:
            warnings.append(f"w/h = {w / h:.3g} is outside 0.1-10, the range stated for the "
                            "coupled-line fit")
        if s / h < 0.01:
            warnings.append(f"s/h = {s / h:.3g} is below 0.01, the range stated for the "
                            "coupled-line fit")
        if t > 0 and s < 4.0 * t:
            warnings.append("gap below 4 x copper thickness: Jansen's thickness correction is "
                            "stated for s >> 2t")
        if not 0.2 <= s / h <= 3.0:
            notes.append("IPC-2141 check is outside its s/h range 0.2-3.0 (AN-905)")
        if t > 0:
            notes.append("with thick copper the odd-mode eps_eff (differential delay) reads high; "
                         "the impedance is the better-checked number")
    elif st == "diff-stripline":
        h1, h2, s = g["h1"], g["h2"], g["s"]
        r = mom_coupled_stripline(w, s, h1, h2, t, er)
        zd = 2.0 * r["z0o"]
        b = h1 + t + h2
        out = {"zdiff_ohm": zd, "z0_odd_ohm": r["z0o"], "z0_even_ohm": r["z0e"],
               "zcommon_ohm": r["z0e"] / 2.0,
               "coupling_k": (r["z0e"] - r["z0o"]) / (r["z0e"] + r["z0o"]),
               "eps_eff": er, "delay_ps_per_mm": math.sqrt(er) * PS_PER_MM_VACUUM,
               "single_trace_z0_ohm": mom_stripline(w, h1, h2, t, er),
               "plane_spacing_mm": b, "primary": zd}
        model = "numerical (method of moments), homogeneous dielectric"
        if abs(h1 - h2) <= 1e-9:
            z0e0, z0o0 = coupled_stripline_zero_t(w, s, b, er)
            checks["cohn_zero_thickness_zdiff_ohm"] = 2.0 * z0o0
            checks["ipc2141_zdiff_ohm"] = diff_ipc_stripline(stripline_steer(w, b, t, er), s, b)
            if not 0.2 <= s / b <= 1.5:
                notes.append("IPC-2141 check is outside its s/b range 0.2-1.5 (AN-905)")
        else:
            notes.append("offset pair: closed-form checks apply to symmetric stripline only")
        notes.append("Cohn's exact formulas (Rogers design note) assume zero thickness; the "
                     "numerical solution includes the copper thickness")
    else:
        raise UsageError("BAD_STRUCTURE", f"unknown structure {st}")
    return {"result": out, "checks": checks, "model": model, "warnings": warnings,
            "notes": notes}


def primary(st: str, g: Dict[str, float]) -> float:
    return evaluate(st, g)["result"]["primary"]


def _primary_fast(st: str, g: Dict[str, float]) -> float:
    """Primary impedance only (skips the cross-checks) for the solvers."""
    w, t, er = g["w"], g["t"], g["er"]
    if st == "microstrip":
        return microstrip_hj(w, g["h"], t, er)["z0"]
    if st == "stripline":
        return stripline_steer(w, 2.0 * g["h"] + t, t, er)
    if st == "offset-stripline":
        return mom_stripline(w, g["h1"], g["h2"], t, er)
    if st == "cpwg":
        return cpwg(w, g["s"], g["h"], t, er)["z0"]
    if st == "diff-microstrip":
        return 2.0 * coupled_microstrip(w, g["s"], g["h"], t, er)["z0o"]
    if st == "diff-stripline":
        return 2.0 * mom_coupled_stripline(w, g["s"], g["h1"], g["h2"], t, er)["z0o"]
    raise UsageError("BAD_STRUCTURE", f"unknown structure {st}")


def _ref_height(st: str, g: Dict[str, float]) -> float:
    if st in ("stripline",):
        return 2.0 * g["h"] + g["t"]
    if st in ("offset-stripline", "diff-stripline"):
        return g["h1"] + g["h2"] + g["t"]
    return g["h"]


def solve(st: str, g: Dict[str, float], var: str, target: float
          ) -> Tuple[Optional[float], Dict[str, float]]:
    """Bisection (log scale) for width (Z falls as w grows) or gap (Z rises as s grows).
    Returns (value or None when out of range, {"lo":..., "hi":..., "z_lo":..., "z_hi":...})."""
    ref = _ref_height(st, g)
    if var == "w":
        lo, hi = 0.01 * ref, 20.0 * ref
        increasing = False
    else:
        lo, hi = 0.02 * ref, 20.0 * ref
        if st == "cpwg" and g["t"] > 0:
            w = g["w"]
            delta = 1.25 * g["t"] / math.pi * (1.0 + math.log(4.0 * math.pi * w / g["t"]))
            lo = max(lo, 1.05 * delta)
        if st == "diff-microstrip":
            lo = max(lo, 0.05 * ref)
        increasing = True

    def f(x: float) -> float:
        gg = dict(g)
        gg[var] = x
        return _primary_fast(st, gg)

    z_lo, z_hi = f(lo), f(hi)
    info = {"search_lo_mm": lo, "search_hi_mm": hi, "z_at_lo_ohm": z_lo, "z_at_hi_ohm": z_hi}
    zmin, zmax = min(z_lo, z_hi), max(z_lo, z_hi)
    if not zmin <= target <= zmax:
        return None, info
    rel_tol = 1e-5 if st in ("offset-stripline", "diff-stripline") else 1e-9
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        zm = f(mid)
        if (zm < target) == increasing:
            lo = mid
        else:
            hi = mid
        if hi / lo - 1.0 < rel_tol:
            break
    return math.sqrt(lo * hi), info


# ------------------------------------------------------------------ inputs and config

MM_PER = {"mm": 1.0, "um": 1e-3, "µm": 1e-3, "mil": 0.0254, "in": 25.4, "oz": 1.378 * 0.0254}
_NUM_UNIT = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)\s*$")


def parse_length(value: Any, name: str, allow_oz: bool = False) -> float:
    """Number in mm, or a string with a unit suffix (mm, um, mil, in; oz for copper)."""
    if isinstance(value, bool):
        raise UsageError("BAD_VALUE", f"{name}: expected a length, got {value!r}")
    if isinstance(value, (int, float)):
        v = float(value)
    else:
        m = _NUM_UNIT.match(str(value))
        if not m:
            raise UsageError("BAD_VALUE", f"{name}: cannot read {value!r} (use e.g. 0.2, 8mil, "
                                          f"35um)")
        unit = m.group(2).lower() or "mm"
        if unit == "oz" and not allow_oz:
            raise UsageError("BAD_VALUE", f"{name}: oz is only accepted for copper thickness")
        if unit not in MM_PER:
            raise UsageError("BAD_VALUE", f"{name}: unknown unit {m.group(2)!r}")
        v = float(m.group(1)) * MM_PER[unit]
    if not math.isfinite(v) or v < 0:
        raise UsageError("BAD_VALUE", f"{name} must be a finite number >= 0")
    return v


def parse_number(value: Any, name: str) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        v = float(value)
    except (TypeError, ValueError):
        raise UsageError("BAD_VALUE", f"{name}: expected a number, got {value!r}") from None
    if not math.isfinite(v):
        raise UsageError("BAD_VALUE", f"{name} must be finite")
    return v


def find_project_file(start: Optional[str] = None) -> Optional[str]:
    path = os.path.abspath(start or os.getcwd())
    while True:
        candidate = os.path.join(path, "boulder.toml")
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def mini_toml_section(text: str, section: str) -> Dict[str, Any]:
    """Tiny reader for `key = value` lines of one [section] (numbers, strings, booleans)."""
    out: Dict[str, Any] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            continue
        if current != section or "=" not in line:
            continue
        key, val = (p.strip() for p in line.split("=", 1))
        if val[:1] in ("'", '"'):
            end = val.find(val[0], 1)
            out[key] = val[1:end] if end > 0 else val[1:]
            continue
        val = val.split("#", 1)[0].strip()
        if val.lower() in ("true", "false"):
            out[key] = val.lower() == "true"
            continue
        try:
            out[key] = int(val)
        except ValueError:
            try:
                out[key] = float(val)
            except ValueError:
                out[key] = val
    return out


def load_project_section(section: str) -> Tuple[Dict[str, Any], Optional[str]]:
    path = find_project_file()
    if not path:
        return {}, None
    try:
        import tomllib  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ModuleNotFoundError:
            tomllib = None  # type: ignore[assignment]
    try:
        if tomllib is None:
            with open(path, "r", encoding="utf-8") as fh:
                return mini_toml_section(fh.read(), section), path
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, ValueError) as exc:
        raise UsageError("CONFIG_ERROR", f"cannot read {path}: {exc}") from None
    values = data.get(section, {})
    if not isinstance(values, dict):
        raise UsageError("CONFIG_ERROR", f"[{section}] in {path} is not a table")
    return values, path


ALLOWED: Dict[str, Tuple[str, ...]] = {
    "microstrip": ("stackup", "h", "er", "t", "w", "target", "tolerance"),
    "stripline": ("h", "er", "t", "w", "target", "tolerance"),
    "offset-stripline": ("h1", "h2", "er", "t", "w", "target", "tolerance"),
    "cpwg": ("stackup", "h", "er", "t", "w", "s", "target", "tolerance"),
    "diff-microstrip": ("stackup", "h", "er", "t", "w", "s", "target", "tolerance"),
    "diff-stripline": ("h", "h1", "h2", "er", "t", "w", "s", "target", "tolerance"),
}
ALL_KEYS = ("stackup", "h", "h1", "h2", "er", "t", "w", "s", "target", "tolerance")
LENGTH_KEYS = ("h", "h1", "h2", "t", "w", "s")


def resolve_inputs(st: str, args: argparse.Namespace
                   ) -> Tuple[Dict[str, Any], Dict[str, str], Optional[Dict[str, Any]], List[str]]:
    """Merge CLI > boulder.toml > stackup preset > defaults. Returns values, their sources,
    the preset (or None) and notes."""
    file_vals, file_path = load_project_section(ACTION)
    notes: List[str] = []
    allowed = ALLOWED[st]
    for key in ALL_KEYS:
        if getattr(args, key, None) is not None and key not in allowed:
            raise UsageError("BAD_OPTION", f"--{key} does not apply to {st}")
    unknown = sorted(set(file_vals) - set(ALL_KEYS))
    if unknown:
        notes.append(f"ignored unknown keys in boulder.toml: {', '.join(unknown)}")
    vals: Dict[str, Any] = {}
    src: Dict[str, str] = {}
    for key in allowed:
        cli = getattr(args, key, None)
        if cli is not None:
            vals[key], src[key] = cli, "command line"
        elif key in file_vals:
            vals[key], src[key] = file_vals[key], f"boulder.toml [{ACTION}]"
    preset = None
    if vals.get("stackup") is not None:
        name = str(vals["stackup"]).strip().lower()
        if name not in STACKUPS:
            raise UsageError("BAD_STACKUP", f"unknown stackup {vals['stackup']!r}; known: "
                                            f"{', '.join(sorted(STACKUPS))}")
        preset = dict(STACKUPS[name], name=name)
        for key in ("h", "er", "t"):
            if key not in vals:
                vals[key], src[key] = preset[key], f"preset {name}"
    if "tolerance" not in vals:
        vals["tolerance"], src["tolerance"] = DEFAULT_TOLERANCE_PCT, "default (JLCPCB +/-10 %)"
    if file_path and any(v.startswith("boulder.toml") for v in src.values()):
        notes.append(f"values from {file_path}")
    return vals, src, preset, notes


def build_geometry(st: str, vals: Dict[str, Any]) -> Tuple[Dict[str, Optional[float]], str]:
    """Convert and validate; return geometry (None where solved) and the mode."""
    g: Dict[str, Optional[float]] = {k: None for k in ("w", "s", "h", "h1", "h2", "t", "er")}
    for key in LENGTH_KEYS:
        if vals.get(key) is not None:
            g[key] = parse_length(vals[key], key, allow_oz=(key == "t"))
    if vals.get("er") is not None:
        g["er"] = parse_number(vals["er"], "er")
    missing = []
    if st == "offset-stripline":
        missing += [k for k in ("h1", "h2") if g[k] is None]
    elif st == "diff-stripline":
        if g["h"] is not None and (g["h1"] is not None or g["h2"] is not None):
            raise UsageError("BAD_OPTION", "give either --h (symmetric) or --h1 and --h2")
        if g["h"] is not None:
            g["h1"] = g["h2"] = g["h"]
        missing += [k for k in ("h1", "h2") if g[k] is None and g["h"] is None]
    else:
        if g["h"] is None:
            missing.append("h")
    for key in ("er", "t"):
        if g[key] is None:
            missing.append(key)
    if missing:
        raise UsageError("MISSING_PARAMETER",
                         "missing " + ", ".join("--" + m for m in missing)
                         + " (no defaults for heights, er or copper thickness; use --stackup "
                           "for a JLCPCB outer-layer preset)")
    if g["er"] is not None and not 1.0 <= g["er"] <= 128.0:
        raise UsageError("BAD_VALUE", "er must be between 1 and 128")
    for key in ("h", "h1", "h2"):
        if g[key] is not None and g[key] <= 0:
            raise UsageError("BAD_VALUE", f"--{key} must be > 0")
    for key in ("w", "s"):
        if g[key] is not None and g[key] <= 0:
            raise UsageError("BAD_VALUE", f"--{key} must be > 0")
    target = vals.get("target")
    has_w, has_s = g["w"] is not None, g["s"] is not None
    two_var = st in ("cpwg", "diff-microstrip", "diff-stripline")
    if not two_var:
        if has_w:
            mode = "forward"
        elif target is not None:
            mode = "solve-width"
        else:
            raise UsageError("MISSING_PARAMETER", "give --w (analyse) or --target (solve width)")
    else:
        if has_w and has_s:
            mode = "forward"
        elif target is not None and has_s:
            mode = "solve-width"
        elif target is not None and has_w:
            mode = "solve-gap"
        else:
            raise UsageError("MISSING_PARAMETER", "give --w and --s (analyse), or --target with "
                                                  "one of them (solve the other)")
    return g, mode


# ------------------------------------------------------------------ CLI


class _Parser(argparse.ArgumentParser):
    """argparse that prints the JSON error object (exit 2) when --json is on the command line."""

    argv: List[str] = []

    def error(self, message: str) -> None:  # type: ignore[override]
        if "--json" in _Parser.argv:
            print(json.dumps({"status": "error", "action": ACTION,
                              "summary": f"usage error: {message}", "details": {},
                              "error": {"code": "USAGE", "message": message}}, indent=2))
            sys.exit(2)
        super().error(message)


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(description="Controlled-impedance PCB traces (microstrip, stripline, offset "
                            "stripline, grounded CPW, edge-coupled pairs): geometry to Z0 / "
                            "Zdiff or target impedance to width or gap.",
                formatter_class=argparse.RawDescriptionHelpFormatter,
                epilog="Lengths in mm unless suffixed (8mil, 35um, 1oz for copper). "
                       "Run '<structure> --help' for the options of one structure. "
                       "Closed forms are estimates: let the fab's field solver set the "
                       "final width.")
    p.add_argument("--json", action="store_true", help="print one JSON result object")
    sub = p.add_subparsers(dest="structure", metavar="structure")
    helps = {
        "microstrip": "surface microstrip (uncoated), Hammerstad & Jensen",
        "stripline": "symmetric stripline, h from each trace face to its plane",
        "offset-stripline": "asymmetric stripline (h1, h2), numerical solution",
        "cpwg": "coplanar waveguide with bottom ground",
        "diff-microstrip": "edge-coupled microstrip pair (Zdiff)",
        "diff-stripline": "edge-coupled stripline pair (Zdiff), numerical solution",
        "stackups": "list the JLCPCB stackup presets",
    }
    for name, text in helps.items():
        sp = sub.add_parser(name, help=text, description=text)
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print one JSON result object")
        if name == "stackups":
            continue
        allowed = ALLOWED[name]
        if "stackup" in allowed:
            sp.add_argument("--stackup", help="JLCPCB outer-layer preset: "
                                              + ", ".join(sorted(STACKUPS)))
        if "h" in allowed:
            sp.add_argument("--h", help="dielectric height to the reference plane"
                                        + (" (each side)" if "stripline" in name else ""))
        if "h1" in allowed:
            sp.add_argument("--h1", help="dielectric from the trace to the nearer plane")
            sp.add_argument("--h2", help="dielectric from the trace to the other plane")
        sp.add_argument("--t", help="copper thickness (e.g. 0.035, 35um, 1oz)")
        sp.add_argument("--er", help="relative permittivity of the dielectric")
        sp.add_argument("--w", help="trace width (omit to solve it)")
        if "s" in allowed:
            sp.add_argument("--s", help="gap: between the pair, or trace to side ground "
                                        "for cpwg (omit to solve it)")
        sp.add_argument("--target", help="target impedance in ohm (Zdiff for pairs)")
        sp.add_argument("--tolerance", help="allowed deviation from --target in %% "
                                            "(default 10)")
    return p


def human_report(st: str, d: Dict[str, Any]) -> str:
    g = d["geometry_mm"]
    parts = [f"{k} {g[k]:.4g}" for k in ("w", "s", "h", "h1", "h2", "t") if g.get(k) is not None]
    head = f"{st}: " + ", ".join(parts) + f" mm, er {g['er']:.3g}"
    if d.get("stackup"):
        head += f" (preset {d['stackup']['name']})"
    lines = [head, f"model: {d['model']}"]
    r = d["result"]
    if "zdiff_ohm" in r:
        lines.append(f"Zdiff {r['zdiff_ohm']:.1f} ohm  (Z0odd {r['z0_odd_ohm']:.1f}, Z0even "
                     f"{r['z0_even_ohm']:.1f}, Zcommon {r['zcommon_ohm']:.1f}, single trace "
                     f"{r['single_trace_z0_ohm']:.1f} ohm)")
        if "eps_eff_odd" in r:
            lines.append(f"eps_eff odd {r['eps_eff_odd']:.3f} even {r['eps_eff_even']:.3f}; "
                         f"delay {r['delay_odd_ps_per_mm']:.2f} ps/mm (differential)")
        else:
            lines.append(f"delay {r['delay_ps_per_mm']:.2f} ps/mm")
    else:
        lines.append(f"Z0 {r['z0_ohm']:.1f} ohm, eps_eff {r['eps_eff']:.3f}, delay "
                     f"{r['delay_ps_per_mm']:.2f} ps/mm, C {r['c_pf_per_mm']:.4f} pF/mm, L "
                     f"{r['l_nh_per_mm']:.4f} nH/mm")
    if d.get("solved"):
        s = d["solved"]
        lines.append(f"solved {s['variable']} = {s['value_mm']:.4f} mm ({s['value_mil']:.2f} mil)"
                     f" for {s['target_ohm']:g} ohm")
    for k, v in d["checks"].items():
        if isinstance(v, float):
            lines.append(f"check {k}: {v:.2f}")
    for wmsg in d["warnings"]:
        lines.append(f"warning: {wmsg}")
    for n in d["notes"]:
        lines.append(f"note: {n}")
    return "\n".join(lines)


def emit(as_json: bool, status: str, summary: str, details: Dict[str, Any],
         error: Optional[Dict[str, str]] = None, text: str = "") -> None:
    if as_json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2))
    else:
        if text:
            print(text)
        print(("ERROR: " if status == "error" else f"[{status.upper()}] ") + summary)


def list_stackups() -> Dict[str, Any]:
    return {"stackups": {k: {kk: vv for kk, vv in v.items()} for k, v in STACKUPS.items()},
            "solder_mask": JLC_MASK, "sources": JLC_SOURCES,
            "note": "outer-layer microstrip presets; JLCPCB states no frequency for its "
                    "dielectric constants"}


def run(st: str, args: argparse.Namespace) -> Tuple[str, str, Dict[str, Any]]:
    vals, src, preset, notes = resolve_inputs(st, args)
    g, mode = build_geometry(st, vals)
    target = parse_number(vals["target"], "target") if vals.get("target") is not None else None
    tol = parse_number(vals["tolerance"], "tolerance")
    if target is not None and target <= 0:
        raise UsageError("BAD_VALUE", "--target must be > 0 ohm")
    if tol <= 0:
        raise UsageError("BAD_VALUE", "--tolerance must be > 0 %")
    details: Dict[str, Any] = {"structure": st, "mode": mode, "sources_of_inputs": src,
                               "stackup": preset, "solved": None}
    status = "ok"
    if mode != "forward":
        var = "w" if mode == "solve-width" else "s"
        gg = {k: v for k, v in g.items()}
        value, info = solve(st, gg, var, target)  # type: ignore[arg-type]
        details["search"] = info
        if value is None:
            details.update({"geometry_mm": g, "result": {}, "checks": {}, "model": "",
                            "warnings": [], "notes": notes})
            lo, hi = sorted((info["z_at_lo_ohm"], info["z_at_hi_ohm"]))
            summary = (f"{target:g} ohm is not reachable: {var} from {info['search_lo_mm']:.4g} "
                       f"to {info['search_hi_mm']:.4g} mm gives {lo:.1f}-{hi:.1f} ohm")
            return "fail", summary, details
        g[var] = value
        details["solved"] = {"variable": var, "value_mm": value, "value_mil": value / 0.0254,
                             "target_ohm": target}
    ev = evaluate(st, g)  # type: ignore[arg-type]
    warnings = list(ev["warnings"])
    notes = notes + ev["notes"]
    if st in OUTER:
        notes.append("solder mask is not modelled: a coating lowers the impedance by a few "
                     "percent (JLCPCB mask er 3.8); confirm with the fab's calculator")
    if preset:
        notes.extend(preset["computed"])
        notes.append("preset numbers from " + "; ".join(JLC_SOURCES))
        mn = preset["min_trace_mm"]
        if g["w"] is not None and g["w"] < mn:
            warnings.append(f"width {g['w']:.3f} mm is below JLCPCB's {mn} mm minimum "
                            f"({preset['board']}, 1 oz)")
        if g.get("s") is not None and g["s"] < mn:  # type: ignore[operator]
            warnings.append(f"gap {g['s']:.3f} mm is below JLCPCB's {mn} mm minimum spacing")
    res = ev["result"]
    z = res["primary"]
    label = "Zdiff" if "zdiff_ohm" in res else "Z0"
    details.update({"geometry_mm": g, "result": {k: v for k, v in res.items() if k != "primary"},
                    "checks": ev["checks"], "model": ev["model"], "warnings": warnings,
                    "notes": notes})
    if mode == "forward" and target is not None:
        dev = _pct(z, target)
        details["target_check"] = {"target_ohm": target, "deviation_pct": dev,
                                   "tolerance_pct": tol, "pass": abs(dev) <= tol}
        if abs(dev) > tol:
            status = "fail"
    if status == "ok" and warnings:
        status = "warn"
    if details["solved"]:
        s = details["solved"]
        summary = (f"{st}: {label} {target:g} ohm needs {s['variable']} = {s['value_mm']:.4f} mm "
                   f"({s['value_mil']:.2f} mil)")
    else:
        summary = f"{st}: {label} = {z:.1f} ohm"
        if "target_check" in details:
            tc = details["target_check"]
            summary += (f" ({tc['deviation_pct']:+.1f} % from {target:g} ohm, limit "
                        f"+/-{tol:g} %)")
    return status, summary, details


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _Parser.argv = argv
    args = build_parser().parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    try:
        st = args.structure
        if not st:
            raise UsageError("MISSING_PARAMETER", "give a structure: " + ", ".join(STRUCTURES)
                             + " or stackups")
        if st == "stackups":
            d = list_stackups()
            text = "\n".join(f"{k}: {v['board']}, h {v['h']} mm, er {v['er']}, t {v['t']} mm "
                             f"({v['dielectric']})" for k, v in STACKUPS.items())
            emit(as_json, "ok", f"{len(STACKUPS)} presets", d, text=text)
            return 0
        status, summary, details = run(st, args)
        emit(as_json, status, summary, details,
             text=human_report(st, details) if details.get("result") else "")
        return 1 if status == "fail" else 0
    except UsageError as exc:
        emit(as_json, "error", exc.message, {}, {"code": exc.code, "message": exc.message})
        return 2
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        msg = f"geometry outside what the formulas can evaluate: {exc}"
        emit(as_json, "error", msg, {}, {"code": "MATH_ERROR", "message": msg})
        return 2


if __name__ == "__main__":
    sys.exit(main())
