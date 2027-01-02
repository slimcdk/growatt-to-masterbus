#!/usr/bin/env python3
"""bringup_plan: a first power-up plan and a measurement checklist for a new board, from its netlist.

Reads a KiCad netlist (the kicadxml export, or a .kicad_sch, which is exported with kicad-cli first) and works out:

  * the supply rails from the net names (+3V3 = 3.3 V, +5V, +12V, 1V8, VBUS = 5 V, ...) with a tolerance band,
    which connector feeds which rail, and the regulators between rails (ICs with pins on two rails and on GND);
  * where to probe each rail: test points (TP*) first, else the pads of a capacitor between the rail and GND;
  * the microcontroller or module (by its value) and how to program it, crystals, reset / enable lines, LEDs, keys
    and the parts on each I2C bus (for a scan).

and writes three files into the output folder (default: next to the netlist, folder bringup/):

  bringup_plan.md        the procedure, step by step, for the person at the bench
  bringup_checklist.csv  one row per measurement: step, check, where, min, max, unit, instrument, SCPI query,
                         measured, pass, note (fill it by hand, or with scpi.py run)
  bringup_plan.json      the same data for other tools

Rails whose voltage the name does not give (VSYS, +VM, VBAT) are listed with an empty band: fill in min / max from
the schematic. Override or add rails with --rail NAME=MIN:MAX (volts), and set the first power-up current limit
with --ilimit (default 0.1 A).

Usage examples:
  bringup_plan.py out/net.xml
  bringup_plan.py hardware/MyBoard/MyBoard.kicad_sch --out hardware/bringup --ilimit 0.2
  bringup_plan.py net.xml --rail VSYS=3.5:5.5 --rail VBAT=3.0:4.2 --json

Environment: KICAD_CLI (default kicad-cli) for a .kicad_sch input.
Exit codes: 0 plan written, 1 no supply rail found, 2 usage or runtime error. --json prints one result object
{"status", "action", "summary", "details", "error"}.
"""
import argparse
import csv
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

GROUND = re.compile(r'^(GND|AGND|DGND|PGND|GNDA|GNDD|VSS|0V|GND_\w+|\w+_GND)$', re.I)
CHIPS = [(r'ESP32-S3', 'esp32s3'), (r'ESP32-S2', 'esp32s2'), (r'ESP32-C3', 'esp32c3'), (r'ESP32-C6', 'esp32c6'),
         (r'ESP32-H2', 'esp32h2'), (r'ESP32', 'esp32'), (r'RP2350', 'rp2350'), (r'RP2040', 'rp2040'),
         (r'NRF52840|E73-2G4M08S1C|MDBT50Q', 'nrf52840'), (r'NRF52833', 'nrf52833'), (r'NRF52832', 'nrf52832'),
         (r'NRF54L', 'nrf54l'), (r'STM32', 'stm32'), (r'CH32V', 'ch32v'), (r'ATMEGA', 'avr'), (r'ATTINY', 'avr')]
PROGRAMMING = {
    'esp32': ('USB to UART or native USB (ESP32-S2 / S3 / C3 / C6 / H2)',
              'hold BOOT (GPIO0, on C3 / C6 / H2 GPIO9) low through a reset to enter the ROM download mode; '
              '`esptool.py --chip {chip} chip_id` then `idf.py flash monitor` (or the Arduino / PlatformIO upload)'),
    'rp': ('USB (ROM bootloader)', 'hold BOOTSEL (QSPI CS low) through a reset or power-up: the chip shows up as a USB '
           'drive (RPI-RP2 / RP2350) or as a picotool device; copy the UF2, or `picotool load -x firmware.uf2`; SWD '
           'with a Debug Probe and OpenOCD also works'),
    'nrf': ('SWD', 'J-Link or a CMSIS-DAP probe on SWDIO / SWDCLK / GND / VDD: `nrfutil device recover` (or '
            '`nrfjprog --recover`) once, then flash; or a UF2 / DFU bootloader once it is programmed'),
    'stm32': ('SWD (or USB DFU / UART with BOOT0 high on parts that have it)',
              'ST-LINK on SWDIO / SWCLK / NRST / GND: `STM32_Programmer_CLI -c port=SWD -e all` or `openocd`'),
    'ch32': ('WCH single-wire debug (SWIO)', 'WCH-LinkE on SWIO / GND / 3V3: `wlink flash firmware.bin` or '
             '`minichlink -w firmware.bin flash`'),
    'avr': ('ISP (SPI: MOSI / MISO / SCK / RESET) or a serial bootloader',
            '`avrdude -c usbasp -p m328p -U lfuse:r:-:h` to read the fuses first, then burn the bootloader or flash'),
}
FAMILY = {'esp32': 'esp32', 'esp32s2': 'esp32', 'esp32s3': 'esp32', 'esp32c3': 'esp32', 'esp32c6': 'esp32',
          'esp32h2': 'esp32', 'rp2040': 'rp', 'rp2350': 'rp', 'nrf52840': 'nrf', 'nrf52833': 'nrf', 'nrf52832': 'nrf',
          'nrf54l': 'nrf', 'stm32': 'stm32', 'ch32v': 'ch32', 'avr': 'avr'}


class UsageError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def result(status, summary, details, error=None):
    return {'status': status, 'action': 'bringup_plan', 'summary': summary, 'details': details, 'error': error}


def rail_volts(name):
    """nominal volts from a rail name, or None: +3V3 / 3V3 / 3.3V = 3.3, +5V = 5, +12V_IN = 12, 1V8, VBUS = 5"""
    n = name.upper().lstrip('+')
    if re.match(r'^VBUS(\b|_|$)', n):
        return 5.0
    m = re.match(r'^(?:V)?(\d+)V(\d*)(?:\b|_|$)', n) or re.match(r'^(\d+)\.(\d+)V(?:\b|_|$)', n)
    if m:
        return float('%s.%s' % (m.group(1), m.group(2) or '0'))
    m = re.match(r'^V(\d+)(?:_|$)', n)                          # V12, V5_IN
    if m:
        return float(m.group(1))
    return None


NOT_RAIL = re.compile(r'SENSE|_ADC|_MON|_DIV|_FB$|_EN$|_PG$|_SW$|_CB$|_ISET|_ILIM|_TS$|_STAT', re.I)


def is_rail(name):
    if GROUND.match(name) or NOT_RAIL.search(name):
        return False
    n = name.upper()
    return (name.startswith('+') or rail_volts(name) is not None or
            bool(re.match(r'^(VCC|VDD|VIN|VSYS|VBAT|VBUS|VMOT|VM|VOUT|VREG|VLED|VIO|VPP)(\b|_|\d|$)', n)))


def read_netlist(path):
    if path.endswith('.kicad_sch'):
        cli = shlex.split(os.environ.get('KICAD_CLI', 'kicad-cli'))
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, 'net.xml')
        try:
            r = subprocess.run(cli + ['sch', 'export', 'netlist', '--format', 'kicadxml', '-o', out, path],
                               capture_output=True, text=True)
        except FileNotFoundError:
            raise UsageError('NO_KICAD_CLI', 'kicad-cli not found (set KICAD_CLI) to export %s' % path)
        if r.returncode != 0 or not os.path.exists(out):
            raise UsageError('EXPORT_FAILED', 'kicad-cli could not export the netlist: %s' % (r.stderr or r.stdout)[-300:])
        path = out
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise UsageError('BAD_INPUT', 'cannot read %s as a KiCad XML netlist: %s' % (path, exc))
    if root.find('components') is None or root.find('nets') is None:
        raise UsageError('BAD_INPUT', '%s is not a KiCad XML netlist (no components / nets)' % path)
    title = root.findtext('design/sheet/title_block/title') or ''
    parts = {}
    for c in root.find('components').findall('comp'):
        lib = c.find('libsource')
        parts[c.get('ref')] = dict(value=(c.findtext('value') or '').strip(), footprint=c.findtext('footprint') or '',
                                   symbol=lib.get('part', '') if lib is not None else '', pins={})
    nets = {}
    for n in root.find('nets').findall('net'):
        name = n.get('name', '').lstrip('/')
        nodes = []
        for node in n.findall('node'):
            ref, pin = node.get('ref'), node.get('pin')
            func = node.get('pinfunction') or ''
            func = re.sub(r'_%s$' % re.escape(pin), '', func) if pin else func
            nodes.append((ref, pin, func))
            if ref in parts:
                parts[ref]['pins'][pin] = (name, func)
        nets[name] = nodes
    return title, parts, nets


def kind(ref, p):
    sym, val, fp = p['symbol'].upper(), p['value'].upper(), p['footprint'].upper()
    if re.match(r'^TP\d', ref) or 'TESTPOINT' in fp:
        return 'testpoint'
    if re.match(r'^(J|P|CN|X)\d', ref) and not re.match(r'^X\d', ref) or 'CONN' in sym:
        return 'connector'
    if re.match(r'^(Y|X)\d', ref) or 'CRYSTAL' in sym or re.search(r'\d(\.\d+)?\s*[MK]HZ', val):
        return 'crystal'
    if ref.startswith('LED') or sym.startswith('LED'):
        return 'led'
    if re.match(r'^SW\d', ref) or 'SWITCH' in sym or 'TACTILE' in sym:
        return 'switch'
    if re.match(r'^C\d', ref):
        return 'capacitor'
    if re.match(r'^F\d', ref) or 'FUSE' in sym or sym.startswith('PTC'):
        return 'fuse'
    if re.match(r'^(L|FB)\d', ref):
        return 'inductor'
    if re.match(r'^D\d', ref):
        return 'diode'
    if re.match(r'^Q\d', ref):
        return 'transistor'
    if re.match(r'^R\d', ref):
        return 'resistor'
    if re.match(r'^(U|IC|M|MOD|A)\d', ref):
        return 'ic'
    return 'other'


def chip_of(value):
    v = value.upper()
    for pat, chip in CHIPS:
        if re.search(pat, v):
            return chip
    return None


def plan(title, parts, nets, overrides, ilimit, tol):
    ground = sorted(n for n in nets if GROUND.match(n))
    rails = {}
    for name, nodes in nets.items():
        if not is_rail(name) or len(nodes) < 2:
            continue
        v = rail_volts(name)
        lo, hi = (round(v * (1 - tol), 3), round(v * (1 + tol), 3)) if v else (None, None)
        if name in overrides:
            lo, hi = overrides[name]
        rails[name] = dict(name=name, nominal=v, min=lo, max=hi, sources=[], connectors=[], loads=[], probe=[])
    for name in overrides:
        if name not in rails and name in nets:
            rails[name] = dict(name=name, nominal=None, min=overrides[name][0], max=overrides[name][1], sources=[],
                               connectors=[], loads=[], probe=[])
    gset = set(ground)
    # who feeds whom. Connectors on a rail feed it. An IC is a regulator when one of its output pins (OUT, VOUT, SW,
    # LX, BAT, SYS) is on a rail, directly or through an inductor; its input is the rail on an IN / VIN / VBUS pin (or
    # the other rail). Two-terminal parts between two rails (fuse, diode, inductor, resistor, a P-FET's source and
    # drain) pass a rail on; the direction comes from the walk out from the inputs. Every other IC is a load.
    OUT_PIN = re.compile(r'^(V?OUT\w*|SW\d*|LX\d*|BAT\w*|SYS\w*|PH)$', re.I)
    IN_PIN = re.compile(r'^(V?IN\w*|VBUS|PVIN\w*|VSUP|VS)$', re.I)
    regulators, passes = [], []
    # a regulator's input pin on a net with no rail name (VLIN after a filter, say) makes that net a rail too
    for ref, p in sorted(parts.items()):
        if kind(ref, p) != 'ic' or chip_of(p['value']):
            continue
        fs = {(func.split()[0] if func else ''): net for net, func in p['pins'].values()}
        if any(OUT_PIN.match(f) for f in fs):
            for f, net in fs.items():
                if IN_PIN.match(f) and net not in rails and not GROUND.match(net) and len(nets.get(net, [])) > 1:
                    rails[net] = dict(name=net, nominal=None, min=None, max=None, sources=[], connectors=[], loads=[], probe=[])
                    if net in overrides:
                        rails[net]['min'], rails[net]['max'] = overrides[net]
    for ref, p in sorted(parts.items()):
        k = kind(ref, p)
        on = sorted({net for net, _ in p['pins'].values() if net in rails})
        if k == 'connector':
            for r in on:
                rails[r]['connectors'].append('%s (%s)' % (ref, p['value']))
            continue
        if k in ('fuse', 'diode', 'inductor', 'resistor', 'transistor') and len(on) == 2:
            q = dict(ref=ref, value=p['value'], kind=k, rails=on)
            if k == 'diode':                              # current flows anode -> cathode only
                fn = {(f.split()[0].upper() if f else ''): net for net, f in p['pins'].values()}
                if fn.get('A') in on and fn.get('K') in on:
                    q['from'] = fn['A']
            passes.append(q)
            continue
        if k != 'ic':
            continue
        outs, ins = set(), set()
        for net, func in p['pins'].values():
            f = func.split()[0] if func else ''
            via = [net] if net in rails else []
            if not via and OUT_PIN.match(f):              # SW / LX node: through the inductor to the rail
                for r2, pin2, _ in nets.get(net, []):
                    q = parts.get(r2)
                    if q and kind(r2, q) == 'inductor':
                        via += [n for n, _ in q['pins'].values() if n in rails]
            for v in via:
                if OUT_PIN.match(f):
                    outs.add(v)
                elif IN_PIN.match(f):
                    ins.add(v)
        outs -= ins
        if outs and not chip_of(p['value']):
            vin = sorted(ins) or sorted(set(on) - outs)
            for o in sorted(outs):
                g = dict(ref=ref, value=p['value'], vin=vin[0] if vin else None, vout=o)
                regulators.append(g)
                rails[o]['sources'].append('%s (%s)%s' % (ref, p['value'], ' from %s' % g['vin'] if g['vin'] else ''))
            for r in vin[:1]:
                rails[r]['loads'].append('%s (%s)' % (ref, p['value']))
        else:
            for r in on:
                rails[r]['loads'].append('%s (%s)' % (ref, p['value']))
    # probe points: test points, then capacitor pads (rail side), largest-looking value first
    for name, r in rails.items():
        tps, caps = [], []
        for ref, pin, func in nets[name]:
            p = parts.get(ref)
            if not p:
                continue
            k = kind(ref, p)
            if k == 'testpoint':
                tps.append('%s' % ref)
            elif k == 'capacitor' and any(n in gset for n, _ in p['pins'].values()):
                caps.append((ref, pin, p['value']))
        caps.sort(key=lambda c: (-('U' in c[2].upper() or 'µ' in c[2]), c[0]))
        r['probe'] = tps[:2] + ['%s pad %s (%s)' % c for c in caps[:2 - min(2, len(tps))]]
        if not r['probe']:                                # no test point or capacitor: any pad on the rail
            pads = [(ref, pin) for ref, pin, _ in nets[name] if ref in parts and kind(ref, parts[ref]) != 'ic']
            r['probe'] = ['%s pad %s' % q for q in pads[:2]]
    # inputs: rails a connector feeds and nothing on the board makes
    made = {g['vout'] for g in regulators}
    fed = [r for r in rails.values() if r['name'] not in made and r['connectors']]
    # a rail named as an input (+12V_IN, VIN, VBUS) is walked first: a connector on a made rail often feeds a load
    named = [r for r in fed if re.search(r'(_IN$|_IN_|^\+?VIN|^VBUS)', r['name'].upper())]
    inputs = named + [r for r in fed if r not in named]
    order, seen = [], set()

    def walk(name, depth):
        if name in seen:
            return
        seen.add(name)
        order.append((depth, name))
        for q in passes:                                  # a fuse / diode / FET passes the rail on, one level down
            if name in q['rails'] and q.get('from', name) == name:
                other = [n for n in q['rails'] if n != name][0]
                if other not in seen and other not in made:
                    rails[other]['sources'].append('%s (%s) from %s' % (q['ref'], q['value'], name))
                    walk(other, depth + 1)
        for g in regulators:
            if g['vin'] == name:
                walk(g['vout'], depth + 1)
    for r in inputs:
        walk(r['name'], 0)
    inputs = [r for r in inputs if r in named] or inputs
    for name in sorted(rails, key=lambda n: -(rails[n]['nominal'] or 0)):
        walk(name, 0)
    mcus = []
    for ref, p in sorted(parts.items()):
        c = chip_of(p['value'])
        if c and kind(ref, p) in ('ic', 'other'):
            fam = FAMILY[c]
            how, steps = PROGRAMMING[fam]
            mcus.append(dict(ref=ref, value=p['value'], chip=c, family=fam, interface=how,
                             steps=steps.replace('{chip}', c)))
    crystals = [dict(ref=ref, value=p['value'], nets=sorted({n for n, _ in p['pins'].values() if n not in gset}))
                for ref, p in sorted(parts.items()) if kind(ref, p) == 'crystal']
    def enable_pin(n):
        return any(re.fullmatch(r'(EN|CHIP_EN|CHIP_PU|RUN|N?RESET|N?RST|NRST|~\{RESET\})', (f.split()[0] if f else ''),
                                re.I) for _, _, f in nets[n])
    resets = sorted(n for n in nets if re.search(r'(^|_)(N?RESET|N?RST|NRST|RUN)$', n.upper()) or
                    (re.search(r'(^|_)(EN|CHIP_EN)$', n.upper()) and enable_pin(n)))
    leds = [dict(ref=ref, value=p['value']) for ref, p in sorted(parts.items()) if kind(ref, p) == 'led']
    keys = [dict(ref=ref, value=p['value'], nets=sorted({n for n, _ in p['pins'].values() if n not in gset}))
            for ref, p in sorted(parts.items()) if kind(ref, p) == 'switch']
    buses = {}
    for name, nodes in nets.items():
        m = re.match(r'^(.*?)_?SDA$', name.upper())
        if m:
            devs = sorted({'%s (%s)' % (ref, parts[ref]['value']) for ref, _, _ in nodes
                           if ref in parts and kind(ref, parts[ref]) == 'ic' and not chip_of(parts[ref]['value'])})
            pull = any(kind(ref, parts[ref]) == 'resistor' for ref, _, _ in nodes if ref in parts)
            buses[name] = dict(devices=devs, pullup_on_board=pull)
    return dict(title=title, ground=ground, rails=[rails[n] for _, n in order], order=[[d, n] for d, n in order],
                regulators=regulators, passes=passes, inputs=[r['name'] for r in inputs], mcus=mcus, crystals=crystals,
                resets=resets, leds=leds, keys=keys, i2c=buses, ilimit=ilimit, tolerance=tol)


def checklist(p):
    rows = []
    step = [0]

    def add(check, where='', lo='', hi='', unit='', instrument='', scpi='', note=''):
        step[0] += 1
        rows.append(dict(step=step[0], check=check, where=where, min=lo, max=hi, unit=unit, instrument=instrument,
                         scpi=scpi, measured='', **{'pass': ''}, note=note))
    add('Visual: parts present, polarity of diodes / LEDs / electrolytics / ICs, solder bridges on fine-pitch pins',
        'whole board', instrument='eyes, magnifier')
    for r in p['rails']:
        add('Resistance %s to %s, unpowered (both probe polarities)' % (r['name'], p['ground'][0] if p['ground'] else
                                                                         'GND'),
            ', '.join(r['probe']) or r['name'], lo=10, unit='ohm', instrument='DMM', scpi='DMM:MEAS:RES?',
            note='rule of thumb: under about 10 ohm means a short or a reversed part; compare with a good board')
    for name in p['inputs']:
        r = next(x for x in p['rails'] if x['name'] == name)
        volts = ('%g V' % r['nominal']) if r['nominal'] else 'the input voltage from the schematic'
        add('Power %s from a lab supply: %s, current limit %.3g A; watch the current for 2 s' % (
            name, volts, p['ilimit']), ', '.join(r['connectors']), instrument='PSU',
            scpi=('PSU:SET %g %g' % (r['nominal'], p['ilimit'])) if r['nominal'] else '')
        add('Input current with no firmware (record it; it is the board\'s idle baseline)', name, hi=p['ilimit'],
            unit='A', instrument='PSU', scpi='PSU:MEAS:CURR?')
        break
    for d, name in p['order']:
        r = next(x for x in p['rails'] if x['name'] == name)
        add('Rail %s' % name, ', '.join(r['probe']) or name, lo=r['min'] if r['min'] is not None else '',
            hi=r['max'] if r['max'] is not None else '', unit='V', instrument='DMM', scpi='DMM:MEAS:VOLT:DC?',
            note='' if r['min'] is not None else 'band unknown from the name: fill in from the schematic')
    for n in p['resets']:
        add('Reset / enable line %s high (released) after power-up' % n, n, unit='V', instrument='DMM',
            scpi='DMM:MEAS:VOLT:DC?')
    for c in p['crystals']:
        add('Crystal %s (%s) oscillates' % (c['ref'], c['value']), ', '.join(c['nets']), instrument='scope, x10 probe',
            note='a probe can stop a weak crystal: check the output side, or check through firmware')
    for m in p['mcus']:
        add('Program %s (%s) over %s' % (m['ref'], m['value'], m['interface']), m['ref'], instrument='programmer',
            note=m['steps'])
        add('Firmware smoke test: blink the LEDs, read the keys, print on the console', m['ref'],
            instrument='serial console')
    for bus, b in sorted(p['i2c'].items()):
        add('I2C scan on %s: one answer per device (%s)' % (bus, ', '.join(b['devices']) or 'none on the board'),
            bus, instrument='firmware', note='' if b['pullup_on_board'] else 'no pull-up resistor on the board')
    add('Current in normal operation (radio on, outputs active) within the supply budget', '', unit='A',
        instrument='PSU', scpi='PSU:MEAS:CURR?')
    return rows


def write_md(p, rows, path):
    L = ['# Bring-up plan: %s' % (p['title'] or 'board'), '',
         'Made by `bringup_plan.py` from the netlist. Measure in this order; stop at the first wrong value. The '
         'checklist CSV next to this file has one row per measurement.', '', '## 1. Before power', '',
         '- Look over the board under a magnifier: missing or rotated parts, diode / LED / electrolytic polarity, '
         'bridges on fine-pitch pins, flux residue near high-impedance nodes.',
         '- Measure each rail to ground unpowered, both probe polarities (table below). A reading under about 10 Ω '
         'usually means a short or a part fitted backwards; compare with a good board when you have one.', '',
         '## 2. Supply rails', '', '| Rail | Expected | Fed by | Probe at |', '|---|---|---|---|']
    for d, name in p['order']:
        r = next(x for x in p['rails'] if x['name'] == name)
        band = ('%.3g–%.3g V' % (r['min'], r['max'])) if r['min'] is not None else 'see schematic'
        fed = '; '.join(r['sources']) or '; '.join(r['connectors']) or '—'
        L.append('| %s%s | %s | %s | %s |' % ('&nbsp;&nbsp;' * d, name, band, fed, ', '.join(r['probe']) or '—'))
    L += ['', '## 3. First power-up', '']
    if p['inputs']:
        L.append('- Use a lab supply on %s with the current limit at %.3g A. Switch on and watch the current for two '
                 'seconds: a current pinned at the limit means a short or a regulator in trouble; switch off and look '
                 'for the hot part (finger, thermal camera, or isopropyl alcohol that evaporates first).' % (
                     ' or '.join(p['inputs']), p['ilimit']))
    else:
        L.append('- No connector feeds a rail by name: find the input in the schematic and power it from a lab supply '
                 'with a low current limit (%.3g A).' % p['ilimit'])
    L.append('- Measure the rails in the order of the table (inputs first, then what each regulator makes).')
    if p['regulators']:
        L.append('- Regulators: %s.' % '; '.join('%s %s: %s → %s' % (g['ref'], g['value'], g['vin'], g['vout'])
                                                  for g in p['regulators']))
    if p['resets']:
        L.append('- Reset / enable lines released (high) once the rails are up: %s.' % ', '.join(p['resets']))
    if p['crystals']:
        L.append('- Crystals: %s. A x10 scope probe on the output side; a probe can stop a weak oscillator, so a firmware '
                 'clock check is the better proof.' % ', '.join('%s %s' % (c['ref'], c['value']) for c in p['crystals']))
    L += ['', '## 4. Programming and first firmware', '']
    for m in p['mcus']:
        L.append('- %s %s (%s), over %s: %s.' % (m['ref'], m['value'], m['chip'], m['interface'], m['steps']))
    if not p['mcus']:
        L.append('- No known microcontroller by value: program it the way its data sheet says.')
    L.append('- First firmware: a console print, then blink every LED (%s) and read every key (%s), then one bus at '
             'a time.' % (', '.join(l['ref'] for l in p['leds']) or 'none', ', '.join(k['ref'] for k in p['keys'])
                          or 'none'))
    for bus, b in sorted(p['i2c'].items()):
        L.append('- I2C scan on %s: expect one answer per device: %s%s.' % (
            bus, ', '.join(b['devices']) or 'no device on the board',
            '' if b['pullup_on_board'] else ' (no pull-up on the board: the bus needs one somewhere)'))
    L += ['', '## 5. Checklist', '', '| # | Check | Where | Min | Max | Unit |', '|---|---|---|---|---|---|']
    for r in rows:
        L.append('| %s | %s | %s | %s | %s | %s |' % (r['step'], r['check'], r['where'], r['min'], r['max'], r['unit']))
    L += ['', 'Bands: nominal ±%d %% from the rail name; check them against the regulator data sheet.' % round(
        p['tolerance'] * 100)]
    open(path, 'w', encoding='utf-8').write('\n'.join(L) + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('netlist', help='KiCad XML netlist (kicadxml export) or a .kicad_sch')
    ap.add_argument('--out', help='output folder (default: bringup/ next to the netlist)')
    ap.add_argument('--rail', action='append', default=[], metavar='NAME=MIN:MAX',
                    help='expected band of a rail in volts (repeatable)')
    ap.add_argument('--ilimit', type=float, default=0.1, help='current limit for the first power-up, A (default 0.1)')
    ap.add_argument('--tolerance', type=float, default=5.0, help='rail band in percent of the nominal (default 5)')
    ap.add_argument('--json', action='store_true', help='print one JSON result object')
    args = ap.parse_args(argv)
    try:
        overrides = {}
        for r in args.rail:
            m = re.match(r'^([^=]+)=([\d.]+):([\d.]+)$', r)
            if not m:
                raise UsageError('BAD_ARGUMENT', '--rail wants NAME=MIN:MAX in volts, got %r' % r)
            overrides[m.group(1)] = (float(m.group(2)), float(m.group(3)))
        if not os.path.exists(args.netlist):
            raise UsageError('NOT_FOUND', 'no such file: %s' % args.netlist)
        title, parts, nets = read_netlist(args.netlist)
        p = plan(title, parts, nets, overrides, args.ilimit, args.tolerance / 100.0)
        out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.netlist)), 'bringup')
        os.makedirs(out, exist_ok=True)
        rows = checklist(p)
        with open(os.path.join(out, 'bringup_checklist.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        json.dump(dict(p, checklist=rows), open(os.path.join(out, 'bringup_plan.json'), 'w', encoding='utf-8'),
                  indent=1)
        write_md(p, rows, os.path.join(out, 'bringup_plan.md'))
        status = 'ok' if p['rails'] else 'fail'
        summary = '%d rails (%d inputs, %d regulators), %d MCU, %d checklist rows -> %s' % (
            len(p['rails']), len(p['inputs']), len(p['regulators']), len(p['mcus']), len(rows), out)
        if args.json:
            print(json.dumps(result(status, summary, dict(out=out, rails=[r['name'] for r in p['rails']],
                                                          inputs=p['inputs'], regulators=p['regulators'],
                                                          mcus=[m['ref'] for m in p['mcus']]))))
        else:
            print('bringup_plan: ' + summary)
            for d, name in p['order']:
                r = next(x for x in p['rails'] if x['name'] == name)
                band = ('%.3g-%.3g V' % (r['min'], r['max'])) if r['min'] is not None else 'band unknown'
                print('  %s%-12s %-14s probe %s' % ('  ' * d, name, band, ', '.join(r['probe']) or '-'))
        return 0 if p['rails'] else 1
    except UsageError as exc:
        if args.json:
            print(json.dumps(result('error', exc.message, {}, {'code': exc.code, 'message': exc.message})))
        else:
            print('bringup_plan: error %s: %s' % (exc.code, exc.message), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
