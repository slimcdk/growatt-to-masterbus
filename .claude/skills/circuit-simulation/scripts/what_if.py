#!/usr/bin/env python3
"""Tolerance corners, sensitivity, Monte Carlo and parameter sweeps on an ngspice netlist.

Every run goes through spice_run.simulate() with --param style overrides, so a
parameter is a top-level .param name or the name of an R/C/L/V/I element.

Examples:
  # all 2^n tolerance corners (n <= 10) plus the nominal run
  what_if.py ../examples/divider_adc_corners.cir --mode corners \\
      --tol R1V=39k:1% --tol R2V=10k:1% --tol VREF=3.3:1%
  # one-at-a-time sensitivity, then the worst-case corner for each measure
  what_if.py filter.cir --mode sensitivity --tol RV=10.7k:1% --tol C1V=22n:5% --tol C2V=10n:5%
  # Monte Carlo, 500 runs, Gaussian with tolerance = 3 sigma, fixed seed
  what_if.py filter.cir --mode montecarlo --runs 500 --seed 1 --tol RV=10.7k:1% --tol C1V=22n:5%
  # sweep R2V over the E24 values from 8k to 12k and pick the value closest to a target
  what_if.py divider.cir --mode sweep --sweep R2V=8k:12k:E24 --target code=3000
  # snap the nominal values to E96 first, check a spec over all corners (exit 1 if violated)
  what_if.py divider.cir --tol R1V=38.9k:1% --tol R2V=10.1k:1% --snap E96 --spec vadc=2.3:2.6

Tolerance syntax NAME=NOMINAL:TOL with TOL as '1%', '50ppm' or an absolute value
('2m' = +/-2 mV, useful for a zero-nominal offset). Sweep syntax NAME=A:B:E24
(series values in [A, B]), NAME=A:B:lin:N, NAME=A:B:log:N or NAME=v1,v2,v3.

Corner mode caps the full factorial at 10 parameters: with more, a sensitivity
pass picks the 10 that move the measures most and holds the rest at nominal
(warning). --sensitivity-first applies that selection even below 10.

Configuration: the same as spice_run.py (flags, [spice_run] in boulder.toml,
BOULDER_NGSPICE). Exit codes: 0 ok or warn, 1 a --spec check failed, 2 usage or
runtime error.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import itertools
import json
import math
import os
import random
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eseries  # noqa: E402
import spice_run  # noqa: E402
from spice_run import SpiceError, format_number, parse_spice_number  # noqa: E402

ACTION = "what_if"
MAX_CORNER_PARAMS = 10


# ----------------------------------------------------------------------------
# parsing
# ----------------------------------------------------------------------------
def parse_tol(item: str) -> dict:
    m = re.match(r"^\s*([A-Za-z_]\w*)\s*=\s*([^:]+):(.+)$", item)
    if not m:
        raise SpiceError("USAGE", f"--tol must be NAME=NOMINAL:TOL, got {item!r}")
    name, nom_text, tol_text = m.group(1), m.group(2).strip(), m.group(3).strip()
    try:
        nominal = parse_spice_number(nom_text)
        if tol_text.endswith("%"):
            rel = float(tol_text[:-1]) / 100.0
            abs_tol = abs(nominal) * rel
        elif tol_text.lower().endswith("ppm"):
            rel = float(tol_text[:-3]) * 1e-6
            abs_tol = abs(nominal) * rel
        else:
            abs_tol = abs(parse_spice_number(tol_text))
            rel = abs_tol / abs(nominal) if nominal else None
    except ValueError as exc:
        raise SpiceError("USAGE", f"--tol {item!r}: {exc}") from exc
    if abs_tol == 0:
        raise SpiceError("USAGE", f"--tol {item!r}: tolerance is zero")
    return {"name": name, "nominal": nominal, "abs_tol": abs_tol, "rel_tol": rel,
            "text": tol_text}


def parse_sweep(item: str, snap: str | None) -> tuple[str, list[float]]:
    if "=" not in item:
        raise SpiceError("USAGE", f"--sweep must be NAME=SPEC, got {item!r}")
    name, spec = item.split("=", 1)
    name, spec = name.strip(), spec.strip()
    try:
        if "," in spec:
            values = [parse_spice_number(v) for v in spec.split(",") if v.strip()]
        else:
            parts = spec.split(":")
            if len(parts) == 3 and parts[2].upper() in eseries.SERIES:
                lo, hi = parse_spice_number(parts[0]), parse_spice_number(parts[1])
                values = eseries.values_in_range(lo, hi, parts[2].upper())
            elif len(parts) == 4 and parts[2].lower() in ("lin", "log"):
                lo, hi, n = parse_spice_number(parts[0]), parse_spice_number(parts[1]), int(parts[3])
                if n < 2:
                    raise SpiceError("USAGE", "a sweep needs at least 2 points")
                if parts[2].lower() == "lin":
                    values = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
                else:
                    if lo <= 0 or hi <= 0:
                        raise SpiceError("USAGE", "log sweeps need positive limits")
                    values = [lo * (hi / lo) ** (i / (n - 1)) for i in range(n)]
            else:
                raise SpiceError("USAGE", f"bad sweep spec {spec!r}")
    except ValueError as exc:
        raise SpiceError("USAGE", f"--sweep {item!r}: {exc}") from exc
    if snap:
        values = sorted(set(eseries.snap(v, snap) for v in values))
    if not values:
        raise SpiceError("USAGE", f"--sweep {item!r} gives no values")
    return name, values


def parse_named_ranges(items: list[str] | None, flag: str) -> list[dict]:
    out = []
    for item in items or []:
        m = re.match(r"^\s*([A-Za-z_][\w.]*)\s*=\s*([^:]+):(.+)$", item)
        if not m:
            raise SpiceError("USAGE", f"{flag} must be NAME=MIN:MAX, got {item!r}")
        lo, hi = parse_spice_number(m.group(2)), parse_spice_number(m.group(3))
        out.append({"name": m.group(1).lower(), "min": min(lo, hi), "max": max(lo, hi)})
    return out


def parse_targets(items: list[str] | None) -> dict[str, float]:
    out = {}
    for item in items or []:
        if "=" not in item:
            raise SpiceError("USAGE", f"--target must be MEAS=VALUE, got {item!r}")
        k, v = item.split("=", 1)
        out[k.strip().lower()] = parse_spice_number(v)
    return out


# ----------------------------------------------------------------------------
# running
# ----------------------------------------------------------------------------
class Runner:
    """Runs simulations in parallel and records them."""

    def __init__(self, netlist: str, fixed: dict[str, str], extra: list[str], sim_opts: dict,
                 jobs: int):
        self.netlist = netlist
        self.fixed = fixed
        self.extra = extra
        self.sim_opts = sim_opts
        self.jobs = max(1, jobs)
        self.records: list[dict] = []

    def _one(self, kind: str, label: str, values: dict[str, float]) -> dict:
        params = dict(self.fixed)
        params.update({k: format_number(v) for k, v in values.items()})
        res = spice_run.simulate(self.netlist, params=params, extra_lines=self.extra,
                                 **self.sim_opts)
        status, error, _ = spice_run.classify(res)
        return {"kind": kind, "label": label, "values": dict(values), "status": status,
                "error": error, "measures": res["measures"],
                "failed_measures": res["failed_measures"],
                "warnings": res["warnings"] + res["prepare_warnings"] + res["convergence"],
                "runtime_s": res["runtime_s"]}

    def run(self, jobs: list[tuple[str, str, dict]]) -> list[dict]:
        with cf.ThreadPoolExecutor(max_workers=self.jobs) as pool:
            results = list(pool.map(lambda j: self._one(*j), jobs))
        for r in results:
            r["run"] = len(self.records)
            self.records.append(r)
        return results


def corner_label(tols: list[dict], signs: tuple[int, ...]) -> str:
    return " ".join(f"{t['name']}{'+' if s > 0 else '-'}" for t, s in zip(tols, signs))


def sensitivity_pass(runner: Runner, tols: list[dict], nominal: dict[str, float]) -> dict:
    """One-at-a-time runs at -tol and +tol. Returns per measure, per parameter
    deltas and the runs themselves."""
    jobs = []
    for t in tols:
        for sign in (-1, 1):
            vals = dict(nominal)
            vals[t["name"]] = t["nominal"] + sign * t["abs_tol"]
            jobs.append(("sensitivity", f"{t['name']}{'+' if sign > 0 else '-'}", vals))
    results = runner.run(jobs)
    return {"results": results}


def sensitivity_table(nom_meas: dict, results: list[dict], tols: list[dict]) -> dict:
    table: dict = {}
    by_label = {r["label"]: r for r in results}
    for meas, nom in nom_meas.items():
        rows = {}
        for t in tols:
            lo = by_label.get(f"{t['name']}-", {}).get("measures", {}).get(meas)
            hi = by_label.get(f"{t['name']}+", {}).get("measures", {}).get(meas)
            if lo is None or hi is None:
                rows[t["name"]] = None
                continue
            rows[t["name"]] = {"minus": lo - nom, "plus": hi - nom,
                               "half_span": (hi - lo) / 2.0,
                               "pct_of_nominal": ((hi - lo) / 2.0 / abs(nom) * 100.0) if nom else None}
        table[meas] = rows
    return table


def select_by_sensitivity(table: dict, tols: list[dict], keep: int, threshold_pct: float = 0.0
                          ) -> tuple[list[str], dict]:
    """Rank parameters by their largest share of any measure's total spread."""
    score = {t["name"]: 0.0 for t in tols}
    for meas, rows in table.items():
        total = sum(abs(r["half_span"]) for r in rows.values() if r)
        if total <= 0:
            continue
        for name, r in rows.items():
            if r:
                score[name] = max(score[name], abs(r["half_span"]) / total * 100.0)
    ranked = sorted(score, key=lambda n: -score[n])
    chosen = [n for n in ranked if score[n] > threshold_pct][:keep]
    if not chosen:
        chosen = ranked[:1]
    return chosen, score


def summarize(records: list[dict], meas_names: list[str], nominal_rec: dict | None,
              param_names: list[str]) -> dict:
    out = {}
    for meas in meas_names:
        vals = [(r["measures"][meas], r) for r in records if meas in r["measures"]]
        if not vals:
            out[meas] = None
            continue
        nums = [v for v, _ in vals]
        vmin, rmin = min(vals, key=lambda x: x[0])
        vmax, rmax = max(vals, key=lambda x: x[0])
        nom = nominal_rec["measures"].get(meas) if nominal_rec else None
        entry = {"nominal": nom, "min": vmin, "max": vmax, "mean": statistics.fmean(nums),
                 "std": statistics.pstdev(nums) if len(nums) > 1 else 0.0, "n": len(nums),
                 "min_run": {"run": rmin["run"], "label": rmin["label"],
                             "values": {k: rmin["values"].get(k) for k in param_names}},
                 "max_run": {"run": rmax["run"], "label": rmax["label"],
                             "values": {k: rmax["values"].get(k) for k in param_names}}}
        if nom:
            entry["minus_pct"] = (vmin - nom) / abs(nom) * 100.0
            entry["plus_pct"] = (vmax - nom) / abs(nom) * 100.0
        out[meas] = entry
    return out


def write_runs_csv(path: Path, records: list[dict], param_names: list[str],
                   meas_names: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run", "kind", "label", "status"] + param_names + meas_names)
        for r in records:
            w.writerow([r["run"], r["kind"], r["label"], r["status"]]
                       + [f"{r['values'].get(p):.8g}" if r["values"].get(p) is not None else ""
                          for p in param_names]
                       + [f"{r['measures'][m]:.8g}" if m in r["measures"] else "" for m in meas_names])


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def run_analysis(args) -> tuple[str, str, dict, dict | None]:
    warnings: list[str] = []
    fixed = spice_run.parse_keyvals(args.param, "--param")
    extra = list(args.analysis) + list(args.line) + list(args.meas_line)
    sim_opts = {"compat": args.compat, "timeout": args.timeout, "ngspice": args.ngspice}
    specs = parse_named_ranges(args.spec, "--spec")
    targets = parse_targets(args.target)
    runner = Runner(args.netlist, fixed, extra, sim_opts, args.jobs)
    snap = args.snap.upper() if args.snap else None
    if snap and snap not in eseries.SERIES:
        raise SpiceError("USAGE", f"--snap must be one of {', '.join(eseries.SERIES)}")

    tols = [parse_tol(t) for t in args.tol]
    names = [t["name"] for t in tols]
    if len(set(n.lower() for n in names)) != len(names):
        raise SpiceError("USAGE", "a parameter is given twice in --tol")
    snapped = []
    if snap:
        for t in tols:
            if t["nominal"] > 0:
                new = eseries.snap(t["nominal"], snap)
                if not math.isclose(new, t["nominal"], rel_tol=1e-9):
                    snapped.append({"name": t["name"], "from": t["nominal"], "to": new})
                    if t["rel_tol"] is not None:
                        t["abs_tol"] = abs(new) * t["rel_tol"]
                    t["nominal"] = new
    nominal = {t["name"]: t["nominal"] for t in tols}
    details: dict = {"mode": args.mode, "netlist": args.netlist,
                     "parameters": [{k: t[k] for k in ("name", "nominal", "abs_tol", "rel_tol", "text")}
                                    for t in tols],
                     "snapped": snapped, "fixed": fixed}

    if args.mode == "sweep":
        if not args.sweep:
            raise SpiceError("USAGE", "--mode sweep needs at least one --sweep")
        if tols:
            warnings.append("--tol values are used as fixed nominal values in sweep mode")
        sweeps = [parse_sweep(s, snap) for s in args.sweep]
        grid = list(itertools.product(*[v for _, v in sweeps]))
        if len(grid) > args.max_runs:
            raise SpiceError("TOO_MANY_RUNS", f"the sweep needs {len(grid)} runs (> --max-runs "
                             f"{args.max_runs})")
        jobs = []
        for combo in grid:
            vals = dict(nominal)
            vals.update({n: v for (n, _), v in zip(sweeps, combo)})
            label = " ".join(f"{n}={spice_run.eng(v)}" for (n, _), v in zip(sweeps, combo))
            jobs.append(("sweep", label, vals))
        runner.run(jobs)
        param_names = names + [n for n, _ in sweeps if n not in names]
        details["sweeps"] = {n: v for n, v in sweeps}
        nominal_rec = None
    else:
        if not tols:
            raise SpiceError("USAGE", f"--mode {args.mode} needs at least one --tol")
        param_names = names
        nominal_rec = runner.run([("nominal", "nominal", dict(nominal))])[0]
        if nominal_rec["status"] == "error":
            err = nominal_rec["error"] or {}
            raise SpiceError(err.get("code", "SIMULATION_FAILED"),
                             "nominal run failed: " + err.get("message", ""))
        nom_meas = nominal_rec["measures"]
        if not nom_meas:
            raise SpiceError("NO_MEASURES", "the nominal run produced no .meas results; add "
                             ".meas lines to the netlist or use --meas-line")

        if args.mode == "corners":
            active = list(tols)
            if len(tols) > MAX_CORNER_PARAMS or args.sensitivity_first:
                sens = sensitivity_pass(runner, tols, nominal)
                table = sensitivity_table(nom_meas, sens["results"], tols)
                keep = MAX_CORNER_PARAMS
                threshold = args.sensitivity_threshold if args.sensitivity_first else 0.0
                chosen, score = select_by_sensitivity(table, tols, keep, threshold)
                details["sensitivity"] = table
                details["sensitivity_score_pct"] = score
                details["corner_params"] = chosen
                if len(tols) > MAX_CORNER_PARAMS:
                    warnings.append(f"{len(tols)} parameters: corners limited to the "
                                    f"{len(chosen)} most sensitive ({', '.join(chosen)}); "
                                    "the others stay at nominal")
                active = [t for t in tols if t["name"] in chosen]
            jobs = []
            for signs in itertools.product((-1, 1), repeat=len(active)):
                vals = dict(nominal)
                for t, s in zip(active, signs):
                    vals[t["name"]] = t["nominal"] + s * t["abs_tol"]
                jobs.append(("corner", corner_label(active, signs), vals))
            runner.run(jobs)
        elif args.mode == "sensitivity":
            sens = sensitivity_pass(runner, tols, nominal)
            table = sensitivity_table(nom_meas, sens["results"], tols)
            details["sensitivity"] = table
            # linear estimates and the directed worst-case corners
            estimates = {}
            jobs = []
            for meas, rows in table.items():
                if any(r is None for r in rows.values()):
                    continue
                lin_up = sum(max(r["plus"], r["minus"], 0.0) for r in rows.values())
                lin_dn = sum(min(r["plus"], r["minus"], 0.0) for r in rows.values())
                rss = math.sqrt(sum(r["half_span"] ** 2 for r in rows.values()))
                estimates[meas] = {"linear_max": nom_meas[meas] + lin_up,
                                   "linear_min": nom_meas[meas] + lin_dn,
                                   "rss_half_span": rss}
                for direction in (1, -1):
                    vals = dict(nominal)
                    for t in tols:
                        r = rows[t["name"]]
                        up_sign = 1 if r["plus"] >= r["minus"] else -1
                        vals[t["name"]] = t["nominal"] + direction * up_sign * t["abs_tol"]
                    jobs.append(("worst_case", f"{meas} {'max' if direction > 0 else 'min'}", vals))
            runner.run(jobs)
            details["estimates"] = estimates
            if args.only:
                wanted = [m.lower() for m in args.only]
                details["estimates"] = {k: v for k, v in estimates.items() if k in wanted}
        elif args.mode == "montecarlo":
            rng = random.Random(args.seed)
            jobs = []
            for i in range(args.runs):
                vals = dict(nominal)
                for t in tols:
                    if args.dist == "uniform":
                        d = rng.uniform(-1.0, 1.0)
                    else:
                        d = rng.gauss(0.0, 1.0 / 3.0)
                        while abs(d) > 1.0:  # truncate at the tolerance limit
                            d = rng.gauss(0.0, 1.0 / 3.0)
                    vals[t["name"]] = t["nominal"] + d * t["abs_tol"]
                jobs.append(("montecarlo", f"mc{i}", vals))
            runner.run(jobs)
            details["seed"] = args.seed
            details["distribution"] = ("uniform within +/-tol" if args.dist == "uniform" else
                                       "Gaussian, tol = 3 sigma, truncated at +/-tol")
        else:
            raise SpiceError("USAGE", f"unknown mode {args.mode}")

    records = runner.records
    meas_names = []
    for r in records:
        for m in r["measures"]:
            if m not in meas_names:
                meas_names.append(m)
    if args.only:
        wanted = [m.lower() for m in args.only]
        meas_names = [m for m in meas_names if m in wanted]
    stats_records = records if args.mode in ("sweep", "montecarlo") else \
        [r for r in records if r["kind"] in ("nominal", "corner", "worst_case", "sensitivity")]
    details["measures"] = summarize(stats_records, meas_names, nominal_rec, param_names)
    failed = [r for r in records if r["status"] == "error"]
    details["runs"] = len(records)
    details["failed_runs"] = [{"run": r["run"], "label": r["label"], "error": r["error"]} for r in failed]
    if failed:
        warnings.append(f"{len(failed)} run(s) failed; statistics use the others")
    partial = [r for r in records if r["failed_measures"]]
    if partial:
        warnings.append(f"{len(partial)} run(s) had failed .meas results")

    if targets:
        best = {}
        for meas, target in targets.items():
            cands = [r for r in records if meas in r["measures"]]
            if not cands:
                warnings.append(f"--target {meas}: no run produced this measure")
                continue
            r = min(cands, key=lambda x: abs(x["measures"][meas] - target))
            best[meas] = {"target": target, "value": r["measures"][meas],
                          "error_pct": (r["measures"][meas] - target) / target * 100.0 if target else None,
                          "run": r["run"], "label": r["label"],
                          "values": {k: r["values"].get(k) for k in param_names}}
        details["best_for_target"] = best

    status = "warn" if warnings else "ok"
    checks = []
    for spec in specs:
        st = details["measures"].get(spec["name"])
        ok = bool(st) and spec["min"] <= st["min"] and st["max"] <= spec["max"]
        checks.append({**spec, "observed_min": st["min"] if st else None,
                       "observed_max": st["max"] if st else None, "pass": ok})
        if not ok:
            status = "fail"
    details["spec"] = checks
    details["warnings"] = warnings
    if args.csv:
        write_runs_csv(Path(args.csv), records, param_names, meas_names)
        details["csv"] = str(Path(args.csv).resolve())
    summary = f"{args.mode}: {len(records)} runs on {Path(args.netlist).name}"
    for meas in meas_names[:3]:
        st = details["measures"].get(meas)
        if st:
            summary += f"; {meas} {st['min']:.5g}..{st['max']:.5g}"
    if checks:
        summary += "; spec " + ("met" if status != "fail" else "VIOLATED")
    return status, summary, details, None


def print_human(status: str, summary: str, details: dict) -> None:
    print(f"[{status.upper()}] {summary}")
    for s in details.get("snapped", []):
        print(f"  snapped {s['name']}: {spice_run.eng(s['from'])} -> {spice_run.eng(s['to'])}")
    if details.get("corner_params"):
        print("  corner parameters: " + ", ".join(details["corner_params"]))
    for meas, st in details.get("measures", {}).items():
        if not st:
            print(f"  {meas:<16} no data")
            continue
        nom = f"{st['nominal']:.6g}" if st.get("nominal") is not None else "-"
        pct = ""
        if "minus_pct" in st:
            pct = f"  ({st['minus_pct']:+.3f} % / {st['plus_pct']:+.3f} %)"
        print(f"  {meas:<16} nominal {nom:>12}  min {st['min']:.6g}  max {st['max']:.6g}{pct}")
        print(f"  {'':<16} min at [{st['min_run']['label']}]  max at [{st['max_run']['label']}]")
        if details["mode"] == "montecarlo":
            print(f"  {'':<16} mean {st['mean']:.6g}  std {st['std']:.4g}  n={st['n']}")
    for meas, est in details.get("estimates", {}).items():
        print(f"  {meas:<16} linear estimate {est['linear_min']:.6g}..{est['linear_max']:.6g}, "
              f"RSS half-span {est['rss_half_span']:.4g}")
    for meas, b in details.get("best_for_target", {}).items():
        vals = ", ".join(f"{k}={spice_run.eng(v)}" for k, v in b["values"].items() if v is not None)
        print(f"  closest to {meas}={b['target']:.6g}: {b['value']:.6g} ({b['error_pct']:+.3f} %) "
              f"with {vals}")
    for chk in details.get("spec", []):
        mark = "pass" if chk["pass"] else "FAIL"
        print(f"  spec {chk['name']} in [{chk['min']:.6g}, {chk['max']:.6g}]: observed "
              f"{chk['observed_min']}..{chk['observed_max']} {mark}")
    for w in details.get("warnings", []):
        print(f"  warning: {w}")
    if details.get("csv"):
        print(f"  csv: {details['csv']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("netlist")
    ap.add_argument("--mode", choices=["corners", "sensitivity", "montecarlo", "sweep"],
                    default="corners")
    ap.add_argument("--tol", action="append", default=[], metavar="NAME=NOM:TOL")
    ap.add_argument("--param", action="append", default=[], metavar="NAME=VALUE",
                    help="fixed override applied to every run")
    ap.add_argument("--sweep", action="append", default=[], metavar="NAME=SPEC")
    ap.add_argument("--snap", metavar="SERIES", help="snap nominal and sweep values to E6..E192")
    ap.add_argument("--target", action="append", default=[], metavar="MEAS=VALUE",
                    help="report the run closest to this measure value")
    ap.add_argument("--spec", action="append", default=[], metavar="MEAS=MIN:MAX",
                    help="fail (exit 1) when any run is outside")
    ap.add_argument("--only", nargs="+", metavar="MEAS", help="report only these measures")
    ap.add_argument("--runs", type=int, default=200, help="Monte Carlo runs (default 200)")
    ap.add_argument("--seed", type=int, default=1, help="Monte Carlo seed (default 1)")
    ap.add_argument("--dist", choices=["gauss", "uniform"], default="gauss")
    ap.add_argument("--sensitivity-first", action="store_true",
                    help="corners: run a sensitivity pass and drop weak parameters")
    ap.add_argument("--sensitivity-threshold", type=float, default=1.0, metavar="PCT",
                    help="with --sensitivity-first: drop parameters below this share of "
                         "every measure's spread (default 1 %%)")
    ap.add_argument("--max-runs", type=int, default=5000)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--meas-line", action="append", default=[], metavar="LINE",
                    help="extra .meas line added to every run")
    ap.add_argument("--analysis", action="append", default=[], metavar="LINE")
    ap.add_argument("--line", action="append", default=[], metavar="LINE")
    ap.add_argument("--csv", help="write one row per run")
    ap.add_argument("--compat")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--ngspice")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.runs < 1:
            raise SpiceError("USAGE", "--runs must be at least 1")
        if args.mode == "montecarlo" and args.runs > args.max_runs:
            raise SpiceError("TOO_MANY_RUNS", f"--runs {args.runs} > --max-runs {args.max_runs}")
        status, summary, details, error = run_analysis(args)
    except SpiceError as exc:
        status, summary, details, error = "error", exc.message, {}, {"code": exc.code,
                                                                     "message": exc.message}
    if args.json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2, default=str))
    else:
        if error:
            print(f"[ERROR] {summary}\n  error {error['code']}: {error['message']}")
        else:
            print_human(status, summary, details)
    return {"ok": 0, "warn": 0, "fail": 1}.get(status, 2)


if __name__ == "__main__":
    sys.exit(main())
