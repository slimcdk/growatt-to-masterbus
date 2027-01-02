#!/usr/bin/env python3
"""Run the board's SPICE decks over their scenarios and print the results.

Usage: sim/run.py [deck ...]

Needs ngspice on PATH, or its path in the environment variable NGSPICE.
"""
import concurrent.futures
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NGSPICE = os.environ.get("NGSPICE") or shutil.which("ngspice") or "ngspice"

USB = dict(vsrc=5.6, rsrc=1.75, efuse=0, lsrc="10n", trise="2m")
# U12 at the unfavourable end of every tolerance: lowest limit, highest resistance, highest thresholds
FUSE_WORST = dict(ilim=0.475, ron=0.8, uvr=5.16, uvf=4.76)
NO_C28 = dict(c28="1p")

# deck -> list of (label, parameter overrides)
SCENARIOS = {
    "power_input": [
        ("MasterBus 12 V, cable plugged in", {}),
        ("MasterBus 6 V, cable plugged in", dict(vsrc=6)),
        ("MasterBus 20 V, cable plugged in", dict(vsrc=20)),
        ("MasterBus 20 V, threshold -0.5 V", dict(vsrc=20, vto=-0.5)),
        ("MasterBus 20 V, threshold -0.5 V, C28 at -20 %", dict(vsrc=20, vto=-0.5, c28="3.76u")),
        ("MasterBus 6 V, threshold -1.3 V", dict(vsrc=6, vto=-1.3)),
        ("MasterBus 12 V rising over 50 ms", dict(trise="50m")),
        ("MasterBus 12 V behind 5 ohm", dict(rsrc=5)),
        ("MasterBus 6 V behind 2 ohm", dict(vsrc=6, rsrc=2)),
        ("MasterBus 6 V behind 3 ohm", dict(vsrc=6, rsrc=3)),
        ("MasterBus 6 V behind 5 ohm", dict(vsrc=6, rsrc=5)),
        ("fuse at its worst: 12 V plugged in", FUSE_WORST),
        ("fuse at its worst: 20 V plugged in", dict(FUSE_WORST, vsrc=20)),
        ("fuse at its worst: 6 V behind 2 ohm", dict(FUSE_WORST, vsrc=6, rsrc=2)),
        ("fuse at its worst: 6 V behind 3 ohm", dict(FUSE_WORST, vsrc=6, rsrc=3)),
        ("overload: bursts of 8 W at 12 V", dict(ppeak=8)),
        ("USB converter, 5.6 V open, 1.75 ohm", USB),
        ("USB converter, threshold -1.3 V", dict(USB, vto=-1.3)),
        ("USB converter from a 4.75 V port", dict(USB, vsrc=5.3)),
        ("without C28: 12 V plugged in", NO_C28),
        ("without C28: 20 V plugged in", dict(NO_C28, vsrc=20)),
        ("without C28: USB converter", dict(NO_C28, **USB)),
    ],
    "power_replug": [
        ("12 V, plugged in again after 20 ms", dict(tgap="20m")),
        ("12 V, plugged in again after 100 ms", dict(tgap="100m")),
        ("12 V, plugged in again after 300 ms", dict(tgap="300m")),
        ("12 V, plugged in again after 1 s", dict(tgap=1)),
        ("20 V, plugged in again after 100 ms", dict(tgap="100m", vsrc=20)),
        ("20 V, plugged in again after 1 s", dict(tgap=1, vsrc=20)),
    ],
    "auto_program": [
        ("esptool reset, gain 200", {}),
        ("esptool reset, gain 100, weak isolator output", dict(bf=100, rout=200)),
        ("esptool reset, gain 300, strong isolator output", dict(bf=300, rout=25)),
        ("port opened, RTS 0.1 us before DTR", dict(mode=1, skew="0.1u")),
        ("port opened, RTS 1 us before DTR", dict(mode=1, skew="1u")),
        ("port opened, RTS 10 us before DTR", dict(mode=1, skew="10u")),
        ("port opened, RTS 100 us before DTR", dict(mode=1, skew="100u")),
        ("port opened, RTS 300 us before DTR", dict(mode=1, skew="300u")),
        ("port opened, RTS 500 us before DTR", dict(mode=1, skew="500u")),
        ("port opened, RTS 1 ms before DTR", dict(mode=1, skew="1m")),
        ("without R43: esptool reset, gain 200", dict(r43="1m")),
        ("without R43: esptool reset, gain 300, strong isolator output", dict(r43="1m", bf=300, rout=25)),
    ],
    "can_levels": [
        (f"{n} terminator(s), {kind} driver", dict(rload=round(120 / n, 1), rdrv=r))
        for n in (1, 2, 3, 4)
        for kind, r in (("weakest", 30), ("typical", 18))
    ],
    "sense_channel": [
        (f"pull-down {rpd}, photocurrent {iph}A", dict(rpd=rpd, iph=iph))
        for rpd in ("10k", "47k", "100k")
        for iph in ("0", "5u", "20u", "50u", "200u")
    ]
    + [
        ("pull-down 100k, dark, 0.2 uA leakage", dict(rpd="100k", iph="0", ileak="0.2u")),
    ],
    "usb_hotplug": [
        ("1 m cable, fuse typical", dict(rfuse=0.3)),
        ("1 m cable, fuse at minimum", {}),
        ("0.3 m thick cable, fuse at minimum", dict(lcable="0.3u", rcable=0.1)),
        ("2 m cable, fuse at minimum", dict(lcable="2u", rcable=0.6)),
        ("1 m cable, 3 uF effective capacitance", dict(cin="3u")),
    ],
}


def run(deck, overrides):
    """Run one deck with parameter overrides and return its measurements."""
    with tempfile.TemporaryDirectory() as tmp:
        for src in HERE.iterdir():
            if src.suffix in (".cir", ".inc", ".lib"):
                shutil.copy(src, tmp)
        left = dict(overrides)
        for path in [Path(tmp) / f"{deck}.cir", *sorted(Path(tmp).glob("*.inc")), Path(tmp) / "models.lib"]:
            text = path.read_text()
            for key in list(left):
                text, hits = re.subn(
                    rf"(?im)^(\.param\s+{key}\s*=\s*)\S+", lambda m: m.group(1) + str(left[key]), text
                )
                if hits:
                    del left[key]
            path.write_text(text)
        if left:
            raise SystemExit(f"{deck}: no parameter named {', '.join(left)}")
        out = subprocess.run(
            [NGSPICE, "-b", f"{deck}.cir"], cwd=tmp, capture_output=True, text=True, timeout=120
        ).stdout
    values = {}
    for line in out.splitlines():
        m = re.match(r"\s*([a-z][\w()\-]*)\s*=\s*([-+0-9.eE]+)", line)
        if m:
            values[m.group(1)] = float(m.group(2))
    return values


def buck():
    """AP63200 with the fitted 6.8 uH: inductor ripple and peak, by the datasheet's equations."""
    print("\n## buck (calculated, not simulated)\n")
    print("| input | ripple | peak at 0.5 A | peak at 2 A | output ripple |")
    print("|---|---|---|---|---|")
    vout, fsw, cout = 3.3, 500e3, 40e-6
    for vin in (4.5, 6, 12, 20):
        cells = []
        for inductance in (6.8e-6 * 0.8, 6.8e-6):
            ripple = vout * (vin - vout) / (vin * fsw * inductance)
            cells.append(ripple)
        worst, nominal = cells
        v_ripple = nominal / (8 * fsw * cout)
        print(
            f"| {vin} V | {nominal:.2f} A ({worst:.2f} A at -20 %) | {0.5 + nominal / 2:.2f} A "
            f"| {2 + worst / 2:.2f} A | {v_ripple * 1000:.0f} mV |"
        )
    print("\nThe inductor is rated for 2.88 A before it saturates, 4.0 A typical.")
    print("The regulator limits at 2.5 to 3.1 A.")
    print(f"EN reaches 75 % of the rail {10e3 * 1e-6 * math.log(4) * 1000:.1f} ms after the rail.")


def main():
    decks = sys.argv[1:] or list(SCENARIOS)
    jobs = [(deck, label, over) for deck in decks for label, over in SCENARIOS[deck]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        results = list(pool.map(lambda job: run(job[0], job[2]), jobs))
    for deck in decks:
        rows = [(label, res) for (d, label, _), res in zip(jobs, results) if d == deck]
        keys = []
        for _, res in rows:
            keys += [k for k in res if k not in keys]
        print(f"\n## {deck}\n")
        print("| scenario | " + " | ".join(keys) + " |")
        print("|---|" + "---|" * len(keys))
        for label, res in rows:
            print(f"| {label} | " + " | ".join(f"{res[k]:.4g}" if k in res else "-" for k in keys) + " |")
    if not sys.argv[1:]:
        buck()


if __name__ == "__main__":
    main()
