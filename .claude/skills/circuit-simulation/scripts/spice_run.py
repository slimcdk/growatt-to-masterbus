#!/usr/bin/env python3
"""Run an ngspice netlist in batch mode and collect .meas results and vectors.

The netlist is copied to a temporary folder, parameter overrides and extra lines
are applied, relative .include / .lib paths are made absolute, and (unless the
netlist has its own .control block) a control block is added that runs the
analyses, writes the requested vectors with wrdata and quits. The output is
parsed for .meas results, failed measures, warnings and convergence trouble.

Examples:
  spice_run.py ../examples/rc_lowpass_ac.cir
  spice_run.py rc.cir --vec "vdb(out)" --vec "vp(out)" --csv rc.csv --png rc.png
  spice_run.py divider.cir --param R1V=39k --param R2V=10.2k --json
  spice_run.py kicad.cir --analysis ".ac dec 20 10 1meg" \\
      --meas ".meas ac f3db when vdb(/out)=-3.0103"
  spice_run.py vendor_model_test.cir --compat ltpsa
  spice_run.py rc.cir --expect fc=1500:1700          # exit 1 when outside

--param NAME=VALUE changes the value of an existing top-level ".param NAME=..."
in place. If there is none but an R, C, L, V or I element is named NAME, the
element value is replaced by {NAME} and ".param NAME=VALUE" is added. Otherwise
".param NAME=VALUE" is appended with a warning. Numeric values may use SPICE
suffixes (10k, 4.7u, 1meg) or RKM codes (4k7, 4R7); they are written to the
netlist as plain numbers, because ngspice reads "4k7" as 4k without a warning.

Configuration, highest priority first: command-line flags; section
[spice_run] in boulder.toml in the current or a parent directory (keys:
ngspice, timeout_s, compat); environment variable BOULDER_NGSPICE (path of
the ngspice binary); built-in defaults (ngspice on PATH, 120 s, no
compatibility mode).

Exit codes: 0 ok or warn, 1 an --expect check failed, 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ACTION = "spice_run"
OP_START = "@@SPICE_RUN_OP_START@@"
OP_END = "@@SPICE_RUN_OP_END@@"
DEFAULT_TIMEOUT = 120.0

_SUFFIX = {
    "t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "mil": 25.4e-6,
    "u": 1e-6, "µ": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
}
_RKM = {"r": 1.0, "k": 1e3, "m": 1e6, "g": 1e9, "p": 1e-12, "n": 1e-9,
        "u": 1e-6, "µ": 1e-6}
_NUM_RE = re.compile(
    r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(meg|mil|[tgkmunpfµ])?([a-zΩ]*)\s*$",
    re.IGNORECASE)
_RKM_RE = re.compile(r"^\s*([-+]?)(\d*)([rkmgpnuµ])(\d+)\s*$", re.IGNORECASE)

CONVERGENCE_PATTERNS = [
    r"timestep too small", r"singular matrix", r"gmin stepping failed",
    r"source stepping failed", r"iteration limit", r"no convergence",
    r"trouble with", r"transient op failed", r"too many iterations",
]
ERROR_PATTERNS = [
    r"^\s*error\b", r"fatal error", r"simulation interrupted due to error",
    r"could not find a valid modelname", r"unknown subckt", r"run simulation\(s\) aborted",
    r"can't find model", r"no such vector",
]
# ngspice 42 prints these when .meas lines use vdb()/vm()/vp() or when ".save all"
# meets the automatic .meas save list; the measures still work.
BENIGN_PATTERNS = [r"warning: can't parse '[^']*': ignored"]


class SpiceError(Exception):
    """Error with a machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ----------------------------------------------------------------------------
# numbers
# ----------------------------------------------------------------------------
def parse_spice_number(text: str) -> float:
    """Parse '10k', '4.7u', '1meg', '2.2e-9', '4k7' or '4R7' to a float.

    SPICE rule: 'm' and 'M' mean milli, 'meg' means mega. Trailing unit letters
    ('10kOhm', '22uF') are ignored, as ngspice does. RKM codes are accepted here
    (ngspice itself only accepts them in LTspice compatibility mode).
    """
    s = str(text).strip()
    m = _RKM_RE.match(s)
    if m and m.group(2) + m.group(4):
        sign, whole, letter, frac = m.groups()
        value = float(f"{whole or '0'}.{frac}") * _RKM[letter.lower()]
        return -value if sign == "-" else value
    m = _NUM_RE.match(s)
    if not m:
        raise ValueError(f"not a number: {text!r}")
    value = float(m.group(1))
    suffix = (m.group(2) or "").lower()
    if suffix:
        value *= _SUFFIX[suffix]
    return value


def format_number(value: float) -> str:
    """Plain number text for a netlist (no suffix, 12 significant digits)."""
    return f"{value:.12g}"


def eng(value: float, unit: str = "", digits: int = 4) -> str:
    """Engineering notation for human output: 1591.5 -> '1.592k'."""
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
        return str(value)
    if value == 0:
        return f"0{unit}"
    prefixes = [(1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"),
                (1e-6, "u"), (1e-9, "n"), (1e-12, "p"), (1e-15, "f")]
    for scale, prefix in prefixes:
        if abs(value) >= scale:
            return f"{value / scale:.{digits}g}{prefix}{unit}"
    return f"{value:.{digits}g}{unit}"


# ----------------------------------------------------------------------------
# configuration
# ----------------------------------------------------------------------------
def load_project_config(section: str, start: Path | None = None) -> dict:
    """Return the [section] table of the nearest boulder.toml, or {}."""
    try:
        import tomllib  # Python 3.11+
    except ImportError:  # pragma: no cover - Python 3.9/3.10
        try:
            import tomli as tomllib  # type: ignore
        except ImportError:
            return {}
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        cfg = folder / "boulder.toml"
        if cfg.is_file():
            try:
                with cfg.open("rb") as fh:
                    data = tomllib.load(fh)
            except (OSError, ValueError):
                return {}
            value = data.get(section, {})
            return value if isinstance(value, dict) else {}
    return {}


def resolve_settings(ngspice: str | None = None, timeout: float | None = None,
                     compat: str | None = None) -> dict:
    """Apply the precedence flag > boulder.toml > environment > default."""
    cfg = load_project_config("spice_run")
    out = {
        "ngspice": ngspice or cfg.get("ngspice") or os.environ.get("BOULDER_NGSPICE") or "ngspice",
        "timeout_s": float(timeout if timeout is not None else cfg.get("timeout_s", DEFAULT_TIMEOUT)),
        "compat": compat if compat is not None else cfg.get("compat"),
    }
    return out


def find_ngspice(name: str) -> str:
    path = shutil.which(name) if os.sep not in name else (name if os.path.isfile(name) else None)
    if not path:
        raise SpiceError("NGSPICE_NOT_FOUND",
                         f"ngspice not found ({name!r}). Install it (apt install ngspice, "
                         "brew install ngspice, or the Windows build from "
                         "ngspice.sourceforge.io) or set BOULDER_NGSPICE.")
    return path


_VERSION_CACHE: dict = {}


def ngspice_version(binary: str) -> str:
    if binary in _VERSION_CACHE:
        return _VERSION_CACHE[binary]
    try:
        out = subprocess.run([binary, "-v"], capture_output=True, text=True, timeout=20).stdout
        m = re.search(r"ngspice-(\S+)", out)
        version = m.group(1) if m else "unknown"
    except (OSError, subprocess.SubprocessError):
        version = "unknown"
    _VERSION_CACHE[binary] = version
    return version


# ----------------------------------------------------------------------------
# netlist handling
# ----------------------------------------------------------------------------
def logical_lines(text: str) -> list[str]:
    """Split a netlist into logical lines, joining '+' continuation lines."""
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if line.lstrip().startswith("+") and out:
            out[-1] = out[-1] + " " + line.lstrip()[1:].strip()
        else:
            out.append(line)
    return out


def _first_token(line: str) -> str:
    parts = line.strip().split()
    return parts[0].lower() if parts else ""


def meas_names(lines: list[str]) -> list[str]:
    """Names of all measurements (.meas in the netlist, meas in control blocks)."""
    names = []
    in_control = False
    for line in lines:
        tok = _first_token(line)
        if tok == ".control":
            in_control = True
            continue
        if tok == ".endc":
            in_control = False
            continue
        parts = line.strip().split()
        if tok in (".meas", ".measure") or (in_control and tok in ("meas", "measure")):
            if len(parts) >= 3:
                names.append(parts[2].lower())
    return names


def has_control_block(lines: list[str]) -> bool:
    return any(_first_token(l) == ".control" for l in lines)


def control_block_has_quit(lines: list[str]) -> bool:
    in_control = False
    for line in lines:
        tok = _first_token(line)
        if tok == ".control":
            in_control = True
        elif tok == ".endc":
            in_control = False
        elif in_control and tok in ("quit", "exit"):
            return True
    return False


def absolutize_includes(lines: list[str], src_dir: Path) -> list[str]:
    """Make relative .include/.inc/.lib file paths absolute when the file exists."""
    out = []
    pat = re.compile(r"^(\s*\.(?:include|inc|lib)\s+)(\"[^\"]+\"|'[^']+'|\S+)(.*)$", re.IGNORECASE)
    for line in lines:
        m = pat.match(line)
        if m:
            head, target, tail = m.groups()
            bare = target.strip("\"'")
            candidate = Path(bare).expanduser()
            if not candidate.is_absolute():
                resolved = (src_dir / candidate)
                if resolved.exists():
                    line = f'{head}"{resolved.resolve()}"{tail}'
        out.append(line)
    return out


def _split_assignments(body: str) -> list[tuple[int, int, str]]:
    """Find NAME=VALUE spans in a .param body. Returns (start, end, name)."""
    spans = []
    pat = re.compile(r"([A-Za-z_][\w]*)\s*=\s*(\{[^}]*\}|'[^']*'|\"[^\"]*\"|[^\s,]+)")
    for m in pat.finditer(body):
        spans.append((m.start(2), m.end(2), m.group(1)))
    return spans


def _value_text(value: str) -> str:
    """Numeric values become plain numbers; expressions pass through unchanged."""
    v = value.strip()
    try:
        return format_number(parse_spice_number(v))
    except ValueError:
        if v.startswith("{") or v.startswith("'"):
            return v
        return "{" + v + "}"


def apply_params(lines: list[str], params: dict[str, str]) -> tuple[list[str], list[dict], list[str]]:
    """Apply parameter overrides. Returns (lines, applied, warnings)."""
    lines = list(lines)
    applied: list[dict] = []
    warnings: list[str] = []
    for name, raw_value in params.items():
        value = _value_text(raw_value)
        lname = name.lower()
        done = False
        depth = 0
        in_control = False
        # 1. top-level .param definition, edited in place
        for i, line in enumerate(lines):
            tok = _first_token(line)
            if tok == ".subckt":
                depth += 1
            elif tok == ".ends":
                depth = max(0, depth - 1)
            elif tok == ".control":
                in_control = True
            elif tok == ".endc":
                in_control = False
            if depth or in_control or tok != ".param":
                continue
            for start, end, pname in reversed(_split_assignments(line)):
                if pname.lower() == lname:
                    lines[i] = line[:start] + value + line[end:]
                    line = lines[i]
                    done = True
            if done:
                applied.append({"name": name, "value": value, "how": "param"})
                break
        if done:
            continue
        # 2. an element with that name: parameterize its value
        depth = 0
        for i, line in enumerate(lines):
            tok = _first_token(line)
            if tok == ".subckt":
                depth += 1
            elif tok == ".ends":
                depth = max(0, depth - 1)
            if depth or tok != lname or not tok or tok[0] not in "rclvi":
                continue
            parts = line.split()
            idx = None
            if tok[0] in "rcl" and len(parts) >= 4:
                idx = 3
                if parts[3].lower() in ("r=", "c=", "l="):
                    idx = 4
                elif re.match(r"^[rcl]=", parts[3], re.IGNORECASE):
                    parts[3] = parts[3].split("=", 1)[1]
            elif tok[0] in "vi" and len(parts) >= 4:
                if parts[3].lower() == "dc" and len(parts) >= 5:
                    idx = 4
                else:
                    try:
                        parse_spice_number(parts[3])
                        idx = 3
                    except ValueError:
                        idx = None
            if idx is None:
                continue
            parts[idx] = "{" + name + "}"
            lines[i] = " ".join(parts)
            lines.insert(1, f".param {name}={value}")
            applied.append({"name": name, "value": value, "how": "element"})
            done = True
            break
        if done:
            continue
        # 3. append and warn
        lines.append(f".param {name}={value}")
        applied.append({"name": name, "value": value, "how": "appended"})
        warnings.append(f"parameter {name!r} is not defined by a top-level .param or an R/C/L/V/I "
                        f"element in the netlist; appended '.param {name}={value}' (effective only if "
                        "an included file or an expression uses it)")
    return lines, applied, warnings


def prepare_netlist(text: str, src_dir: Path, params: dict[str, str] | None = None,
                    vectors: list[str] | None = None, extra_lines: list[str] | None = None,
                    data_file: Path | None = None, op: bool = False) -> tuple[str, dict]:
    """Return the netlist text to run and information about what was changed."""
    lines = logical_lines(text)
    if not lines:
        raise SpiceError("EMPTY_NETLIST", "the netlist is empty")
    info: dict = {"warnings": [], "params_applied": [], "control_block": "added"}
    # drop the final .end and anything after it
    end_idx = None
    for i in range(len(lines) - 1, 0, -1):
        if _first_token(lines[i]) == ".end":
            end_idx = i
            break
    if end_idx is not None:
        lines = lines[:end_idx]
    lines = absolutize_includes(lines, src_dir)
    if params:
        lines, applied, warns = apply_params(lines, params)
        info["params_applied"] = applied
        info["warnings"].extend(warns)
    user_control = has_control_block(lines)
    # extra lines go before any user control block
    if extra_lines:
        insert_at = len(lines)
        for i, line in enumerate(lines):
            if _first_token(line) == ".control":
                insert_at = i
                break
        lines[insert_at:insert_at] = list(extra_lines)
    info["meas_names"] = meas_names(lines)
    if user_control:
        info["control_block"] = "user"
        if vectors:
            info["warnings"].append("the netlist has its own .control block: --vec ignored "
                                    "(add wrdata to that block)")
        if op:
            info["warnings"].append("the netlist has its own .control block: --op ignored")
        if not control_block_has_quit(lines):
            info["warnings"].append("the .control block has no 'quit': in batch mode ngspice 42 "
                                    "then runs the netlist analyses a second time")
    else:
        block = [".control", "set wr_singlescale", "set wr_vecnames", "option numdgt=10"]
        if op:
            block += ["op", f"echo {OP_START}", "print all", f"echo {OP_END}"]
        block.append("run")
        if vectors and data_file is not None:
            block.append(f"wrdata {data_file} " + " ".join(vectors))
        block += ["quit", ".endc"]
        lines += block
    lines.append(".end")
    return "\n".join(lines) + "\n", info


# ----------------------------------------------------------------------------
# output parsing
# ----------------------------------------------------------------------------
def _float_or_none(text: str):
    try:
        return float(text)
    except ValueError:
        return None


def parse_output(output: str, names: list[str]) -> dict:
    """Extract measures, failures, warnings and errors from ngspice output."""
    wanted = set(n.lower() for n in names)
    measures: dict = {}
    extra: dict = {}
    failed: dict = {}
    warnings: list[str] = []
    convergence: list[str] = []
    errors: list[str] = []
    notes: list[str] = []
    last_meas_error = ""
    analysis_time = None
    op: dict = {}
    in_op = False
    for line in output.splitlines():
        s = line.strip()
        if not s:
            continue
        if s == OP_START:
            in_op = True
            continue
        if s == OP_END:
            in_op = False
            continue
        if in_op:
            mo = re.match(r"^(\S+)\s*=\s*(\S+)$", s)
            if mo and _float_or_none(mo.group(2)) is not None:
                op[mo.group(1)] = float(mo.group(2))
                continue
        low = s.lower()
        m = re.match(r"^([A-Za-z_][\w.]*)\s*=\s*(\S+)(.*)$", s)
        if m and m.group(1).lower() in wanted:
            name = m.group(1).lower()
            value = _float_or_none(m.group(2))
            if value is None:
                failed.setdefault(name, last_meas_error or f"measure {name} failed")
            else:
                measures[name] = value
                rest = m.group(3)
                kv = dict((k.lower(), _float_or_none(v)) for k, v in
                          re.findall(r"(\w+)\s*=\s*(\S+)", rest))
                if kv:
                    extra[name] = kv
            continue
        mf = re.search(r"\.meas\w*\s+\w+\s+(\S+).*failed!", s, re.IGNORECASE)
        if mf:
            failed[mf.group(1).lower()] = last_meas_error or s
            continue
        if low.startswith("error: measure"):
            last_meas_error = s
            continue
        mt = re.match(r"total analysis time \(seconds\)\s*=\s*(\S+)", low)
        if mt:
            analysis_time = _float_or_none(mt.group(1))
            continue
        if any(re.search(p, low) for p in BENIGN_PATTERNS):
            if s not in notes:
                notes.append(s)
            continue
        if any(re.search(p, low) for p in CONVERGENCE_PATTERNS):
            convergence.append(s)
            if "aborted" in low or "too small" in low:
                errors.append(s)
            continue
        if any(re.search(p, low) for p in ERROR_PATTERNS):
            errors.append(s)
            continue
        if low.startswith("warning") or "ignored!" in low:
            warnings.append(s)
    for name in list(failed):
        measures.pop(name, None)
    return {"measures": measures, "measure_extra": extra, "failed_measures": failed,
            "warnings": warnings, "convergence": convergence, "errors": errors,
            "notes": notes, "analysis_time_s": analysis_time, "op": op}


def read_wrdata(path: Path) -> tuple[list[str], list[list[float]]]:
    """Read a wrdata file written with wr_singlescale and wr_vecnames."""
    if not path.is_file():
        return [], []
    with path.open() as fh:
        header = fh.readline().split()
        rows = []
        for line in fh:
            parts = line.split()
            if not parts:
                continue
            try:
                rows.append([float(p) for p in parts])
            except ValueError:
                continue
    # complex vectors appear twice (real, imaginary)
    names: list[str] = []
    counts: dict = {}
    for h in header:
        counts[h] = counts.get(h, 0) + 1
    seen: dict = {}
    for h in header:
        if counts[h] == 2:
            k = seen.get(h, 0)
            names.append(f"{h}.{'re' if k == 0 else 'im'}")
            seen[h] = k + 1
        else:
            names.append(h)
    return names, rows


def write_csv(path: Path, names: list[str], rows: list[list[float]]) -> None:
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(names)
        for r in rows:
            w.writerow([f"{v:.10g}" for v in r])


def write_png(path: Path, names: list[str], rows: list[list[float]], title: str) -> None:
    """One panel per vector, shared x axis (log for AC frequency)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - depends on the machine
        raise SpiceError("MISSING_DEPENDENCY", "matplotlib is needed for --png: "
                         "pip install matplotlib") from exc
    if len(names) < 2 or not rows:
        raise SpiceError("NO_DATA", "no vector data to plot")
    cols = list(zip(*rows))
    x = cols[0]
    n = len(names) - 1
    surface, ink, muted, series = "#fcfcfb", "#0b0b0b", "#52514e", "#2a78d6"
    fig, axes = plt.subplots(n, 1, sharex=True, figsize=(7.5, 1.9 + 1.7 * n), squeeze=False)
    fig.patch.set_facecolor(surface)
    xlog = names[0].lower() == "frequency" and min(x) > 0
    for i in range(n):
        ax = axes[i][0]
        ax.set_facecolor(surface)
        ax.plot(x, cols[i + 1], color=series, linewidth=1.6)
        ax.set_ylabel(names[i + 1], color=ink, fontsize=9)
        ax.grid(True, color="#e4e3df", linewidth=0.6)
        ax.tick_params(colors=muted, labelsize=8)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#c9c8c2")
        if xlog:
            ax.set_xscale("log")
    unit = {"frequency": "Hz", "time": "s"}.get(names[0].lower(), "")
    axes[-1][0].set_xlabel(f"{names[0]} ({unit})" if unit else names[0], color=ink, fontsize=9)
    axes[0][0].set_title(title, color=ink, fontsize=10, loc="left")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120, facecolor=surface)
    plt.close(fig)


# ----------------------------------------------------------------------------
# main API
# ----------------------------------------------------------------------------
def simulate(netlist: str | Path, params: dict[str, str] | None = None,
             vectors: list[str] | None = None, extra_lines: list[str] | None = None,
             compat: str | None = None, timeout: float | None = None,
             ngspice: str | None = None, keep: bool = False,
             workdir: str | Path | None = None, op: bool = False) -> dict:
    """Run one simulation and return a result dict (never raises SpiceError for
    simulation problems; raises it for missing files or tools)."""
    settings = resolve_settings(ngspice, timeout, compat)
    binary = find_ngspice(settings["ngspice"])
    src = Path(netlist).expanduser()
    if not src.is_file():
        raise SpiceError("FILE_NOT_FOUND", f"netlist not found: {src}")
    text = src.read_text(encoding="utf-8", errors="replace")
    base = Path(workdir) if workdir else None
    if base:
        base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="spice_run_", dir=str(base) if base else None))
    data_file = tmp / "vectors.data"
    try:
        run_text, info = prepare_netlist(text, src.resolve().parent, params, vectors,
                                         extra_lines, data_file, op=op)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    run_path = tmp / src.name
    run_path.write_text(run_text, encoding="utf-8")
    if settings["compat"]:
        (tmp / ".spiceinit").write_text(f"set ngbehavior={settings['compat']}\n", encoding="utf-8")
    t0 = time.monotonic()
    try:
        proc = subprocess.run([binary, "-b", str(run_path)], cwd=str(tmp), capture_output=True,
                              text=True, errors="replace", timeout=settings["timeout_s"],
                              stdin=subprocess.DEVNULL)
        output = proc.stdout + "\n" + proc.stderr
        returncode = proc.returncode
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or ""
        output = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        returncode = None
        timed_out = True
    runtime = time.monotonic() - t0
    parsed = parse_output(output, info["meas_names"])
    names, rows = read_wrdata(data_file) if vectors and info["control_block"] == "added" else ([], [])
    result = {
        "netlist": str(src),
        "ngspice": binary,
        "ngspice_version": ngspice_version(binary),
        "compat": settings["compat"],
        "returncode": returncode,
        "timed_out": timed_out,
        "runtime_s": round(runtime, 4),
        "control_block": info["control_block"],
        "params_applied": info["params_applied"],
        "prepare_warnings": info["warnings"],
        "meas_names": info["meas_names"],
        "vector_names": names,
        "vector_rows": rows,
        "workdir": str(tmp) if keep else None,
        "output_tail": output.splitlines()[-40:],
    }
    result.update(parsed)
    if vectors and info["control_block"] == "added" and not rows and not timed_out:
        result["warnings"].append("no vector data written: check the --vec names "
                                  "(e.g. v(out), i(V1), vdb(out))")
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return result


def classify(result: dict, expects: list[dict] | None = None) -> tuple[str, dict | None, list[dict]]:
    """Return (status, error, expect_results) for a simulate() result."""
    checks = []
    if result["timed_out"]:
        return "error", {"code": "TIMEOUT", "message": "ngspice did not finish within the timeout"}, checks
    if result["errors"] or (result["returncode"] not in (0, None)):
        msg = "; ".join(result["errors"][:3]) or f"ngspice exit code {result['returncode']}"
        code = "SIMULATION_ABORTED" if any("aborted" in e.lower() or "too small" in e.lower()
                                           for e in result["errors"]) else "SIMULATION_FAILED"
        return "error", {"code": code, "message": msg}, checks
    failed_check = False
    for exp in expects or []:
        value = result["measures"].get(exp["name"].lower())
        ok = value is not None and exp["min"] <= value <= exp["max"]
        checks.append({**exp, "value": value, "pass": ok})
        failed_check |= not ok
    if failed_check:
        return "fail", None, checks
    if (result["failed_measures"] or result["convergence"] or result["warnings"]
            or result["prepare_warnings"]):
        return "warn", None, checks
    if not result["measures"] and not result["vector_rows"]:
        return "warn", None, checks
    return "ok", None, checks


def parse_keyvals(items: list[str] | None, what: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise SpiceError("USAGE", f"{what} must be NAME=VALUE, got {item!r}")
        k, v = item.split("=", 1)
        k = k.strip()
        if not re.match(r"^[A-Za-z_]\w*$", k):
            raise SpiceError("USAGE", f"bad {what} name {k!r}")
        out[k] = v.strip()
    return out


def parse_expects(items: list[str] | None) -> list[dict]:
    out = []
    for item in items or []:
        m = re.match(r"^\s*([A-Za-z_][\w.]*)\s*=\s*([^:]+):(.+)$", item)
        if not m:
            raise SpiceError("USAGE", f"--expect must be NAME=MIN:MAX, got {item!r}")
        try:
            lo, hi = parse_spice_number(m.group(2)), parse_spice_number(m.group(3))
        except ValueError as exc:
            raise SpiceError("USAGE", str(exc)) from exc
        out.append({"name": m.group(1), "min": min(lo, hi), "max": max(lo, hi)})
    return out


def emit(args, status: str, summary: str, details: dict, error: dict | None) -> int:
    code = {"ok": 0, "warn": 0, "fail": 1}.get(status, 2)
    if args.json:
        print(json.dumps({"status": status, "action": ACTION, "summary": summary,
                          "details": details, "error": error}, indent=2, default=str))
        return code
    print(f"[{status.upper()}] {summary}")
    if error:
        print(f"  error {error['code']}: {error['message']}")
    if details.get("op"):
        print("  operating point:")
        for name, value in details["op"].items():
            print(f"    {name:<28} {value:.6g}")
    for name, value in details.get("measures", {}).items():
        print(f"  {name:<24} = {value:.6g}   ({eng(value)})")
    for name, msg in details.get("failed_measures", {}).items():
        print(f"  {name:<24}   FAILED: {msg}")
    for chk in details.get("expect", []):
        mark = "pass" if chk["pass"] else "FAIL"
        print(f"  expect {chk['name']} in [{chk['min']:.6g}, {chk['max']:.6g}]: {chk['value']} {mark}")
    for w in details.get("prepare_warnings", []) + details.get("warnings", []):
        print(f"  warning: {w}")
    for c in details.get("convergence", []):
        print(f"  convergence: {c}")
    for key in ("csv", "png", "workdir"):
        if details.get(key):
            print(f"  {key}: {details[key]}")
    if status == "error" and details.get("output_tail"):
        print("  last ngspice output:")
        for line in details["output_tail"][-15:]:
            print("    " + line)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("netlist", help="SPICE netlist (.cir, .sp, .net)")
    ap.add_argument("--vec", action="append", default=[], metavar="EXPR",
                    help="vector to export, e.g. v(out), i(V1), vdb(out); repeatable")
    ap.add_argument("--param", action="append", default=[], metavar="NAME=VALUE",
                    help="parameter override (see above); repeatable")
    ap.add_argument("--meas", action="append", default=[], metavar="LINE",
                    help="extra .meas line to add, e.g. '.meas tran vmax max v(out)'")
    ap.add_argument("--analysis", action="append", default=[], metavar="LINE",
                    help="extra analysis line, e.g. '.tran 1u 10m' (for netlists without one)")
    ap.add_argument("--line", action="append", default=[], metavar="LINE",
                    help="any other extra netlist line, e.g. '.options reltol=1e-4'")
    ap.add_argument("--op", action="store_true",
                    help="also compute and print the DC operating point (all node voltages "
                         "and source currents) before the analyses")
    ap.add_argument("--expect", action="append", default=[], metavar="NAME=MIN:MAX",
                    help="check a measure; exit 1 when outside")
    ap.add_argument("--csv", help="write the exported vectors to this CSV file")
    ap.add_argument("--png", help="write a plot of the exported vectors (matplotlib)")
    ap.add_argument("--compat", help="ngspice compatibility mode written to .spiceinit "
                                     "(e.g. ltpsa, lt, ps, psa, ki)")
    ap.add_argument("--timeout", type=float, help=f"seconds (default {DEFAULT_TIMEOUT:g})")
    ap.add_argument("--ngspice", help="ngspice binary (default: BOULDER_NGSPICE or PATH)")
    ap.add_argument("--keep", action="store_true", help="keep the temporary run folder")
    ap.add_argument("--json", action="store_true", help="print one JSON object")
    args = ap.parse_args(argv)
    details: dict = {"netlist": args.netlist}
    try:
        params = parse_keyvals(args.param, "--param")
        expects = parse_expects(args.expect)
        if (args.csv or args.png) and not args.vec:
            raise SpiceError("USAGE", "--csv and --png need at least one --vec")
        extra = list(args.analysis) + list(args.line) + list(args.meas)
        res = simulate(args.netlist, params=params, vectors=args.vec, extra_lines=extra,
                       compat=args.compat, timeout=args.timeout, ngspice=args.ngspice,
                       keep=args.keep, op=args.op)
        status, error, checks = classify(res, expects)
        details = {k: v for k, v in res.items() if k not in ("vector_rows",)}
        details["rows"] = len(res["vector_rows"])
        details["expect"] = checks
        if status == "ok":
            details.pop("output_tail", None)
        if res["vector_rows"] and args.csv:
            write_csv(Path(args.csv), res["vector_names"], res["vector_rows"])
            details["csv"] = str(Path(args.csv).resolve())
        if res["vector_rows"] and args.png:
            title = Path(args.netlist).name
            write_png(Path(args.png), res["vector_names"], res["vector_rows"], title)
            details["png"] = str(Path(args.png).resolve())
        n_m, n_f = len(res["measures"]), len(res["failed_measures"])
        summary = (f"{Path(args.netlist).name}: {n_m} measure(s)"
                   + (f", {n_f} failed" if n_f else "")
                   + (f", {len(res['convergence'])} convergence message(s)" if res["convergence"] else "")
                   + (f", {details['rows']} vector rows" if details["rows"] else "")
                   + f", {res['runtime_s']:.2f} s")
        if error:
            summary = f"{Path(args.netlist).name}: simulation did not complete"
        return emit(args, status, summary, details, error)
    except SpiceError as exc:
        return emit(args, "error", exc.message, details, {"code": exc.code, "message": exc.message})


if __name__ == "__main__":
    sys.exit(main())
