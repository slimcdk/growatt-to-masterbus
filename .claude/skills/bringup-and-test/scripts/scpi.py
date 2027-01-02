#!/usr/bin/env python3
"""scpi: talk to bench instruments (power supply, multimeter, electronic load) over SCPI, and run a bring-up
checklist with them.

Connections (CONN):
  tcp://HOST[:PORT]            raw SCPI socket (LXI instruments; port 5025 when not given)
  usbtmc:///dev/usbtmc0        Linux USBTMC device file (the kernel usbtmc driver)
  serial:///dev/ttyUSB0?baud=9600   serial / USB-serial (needs pyserial)
  visa://RESOURCE              any VISA resource string, e.g. visa://USB0::0x1AB1::0x0E11::DP8C0000::INSTR
                               (needs pyvisa and a VISA backend such as pyvisa-py)
  sim://                       a simulated instrument for tests: answers *IDN? and MEAS queries from SCPI_SIM
                               (JSON, e.g. {"MEAS:VOLT:DC?": 3.31})

Commands:
  idn CONN                     *IDN? and SYST:ERR?
  query CONN CMD               send a query, print the answer
  write CONN CMD --yes         send a command that changes the instrument
  psu CONN [--channel N] [--volt V] [--curr A] [--on | --off] [--measure] [--yes]
                               set a supply (any change needs --yes), read back voltage and current
  dmm CONN volt|curr|res|vac   one multimeter reading
  run CHECKLIST.csv [--psu CONN] [--dmm CONN] [--out RESULTS.csv] [--yes] [--no-prompt]
                               walk a checklist from bringup_plan.py: rows with a DMM query are measured after the
                               operator places the probes (Enter), PSU:SET rows set and switch on the supply (with
                               --yes, or after a typed confirmation), PSU:MEAS rows read the supply; other rows ask
                               for a value or pass / fail. Each value is checked against min / max; the supply is
                               switched off at the end, on a failure that stops the run, and on Ctrl-C.

Command set: IEEE 488.2 common commands and SCPI-1999 (VOLT, CURR, OUTP ON|OFF, INST:NSEL n, MEAS:VOLT:DC?,
MEAS:CURR:DC?, MEAS:RES?). For an instrument with other commands pass --profile FILE: JSON with any of the keys
select, volt, curr, on, off, meas_volt, meas_curr (supply) and volt, curr, res, vac (multimeter, as "dmm_volt"
etc.), using {ch}, {v} and {a}; for example {"select": "", "volt": "CH{ch}:VOLT {v}", "curr": "CH{ch}:CURR {a}"}.
Check the commands in the instrument's programming manual.

Safety: nothing that changes an instrument is sent without --yes or a typed "yes" at the prompt; run mode never
raises the supply above the checklist's voltage and current limit.

Usage examples:
  scpi.py idn tcp://192.168.1.50
  scpi.py psu tcp://192.168.1.50 --channel 1 --volt 12 --curr 0.1 --on --yes
  scpi.py dmm usbtmc:///dev/usbtmc0 volt
  scpi.py run bringup/bringup_checklist.csv --psu tcp://192.168.1.50 --dmm usbtmc:///dev/usbtmc0

Exit codes: 0 done (run: every measured row passed), 1 a measurement out of its limits or an instrument error,
2 usage or connection error, or a change refused. --json prints one result object
{"status", "action", "summary", "details", "error"}.
"""
import argparse
import csv
import json
import os
import re
import socket
import sys
import time

OUT = sys.stdout                                         # progress lines (stderr with --json)
DEFAULT = dict(select='INST:NSEL {ch}', volt='VOLT {v}', curr='CURR {a}', on='OUTP ON', off='OUTP OFF',
               meas_volt='MEAS:VOLT:DC?', meas_curr='MEAS:CURR:DC?', dmm_volt='MEAS:VOLT:DC?',
               dmm_curr='MEAS:CURR:DC?', dmm_res='MEAS:RES?', dmm_vac='MEAS:VOLT:AC?')


class UsageError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def result(status, summary, details, error=None, action='scpi'):
    return {'status': status, 'action': action, 'summary': summary, 'details': details, 'error': error}


class Instrument:
    """one SCPI instrument; write() / query() with newline-terminated messages"""

    def __init__(self, conn, timeout=5.0):
        self.conn, self.timeout = conn, timeout
        self.kind = conn.split('://', 1)[0] if '://' in conn else ''
        rest = conn.split('://', 1)[1] if '://' in conn else conn
        try:
            if self.kind == 'tcp':
                host, _, port = rest.partition(':')
                self.sock = socket.create_connection((host, int(port or 5025)), timeout=timeout)
                self.buf = b''
            elif self.kind == 'usbtmc':
                self.fd = os.open(rest, os.O_RDWR)
            elif self.kind == 'serial':
                try:
                    import serial
                except ImportError:
                    raise UsageError('MISSING_MODULE', 'serial:// needs pyserial (pip install pyserial)')
                dev, _, q = rest.partition('?')
                baud = int(dict(x.split('=') for x in q.split('&') if '=' in x).get('baud', 9600))
                self.ser = serial.Serial(dev, baud, timeout=timeout)
            elif self.kind == 'visa':
                try:
                    import pyvisa
                except ImportError:
                    raise UsageError('MISSING_MODULE', 'visa:// needs pyvisa (pip install pyvisa pyvisa-py)')
                self.res = pyvisa.ResourceManager().open_resource(rest)
                self.res.timeout = int(timeout * 1000)
            elif self.kind == 'sim':
                self.sim = json.loads(os.environ.get('SCPI_SIM', '{}'))
                self.log = []
            else:
                raise UsageError('BAD_CONNECTION', 'unknown connection %r (tcp://, usbtmc://, serial://, visa://, sim://)'
                                 % conn)
        except UsageError:
            raise
        except Exception as exc:                                    # socket, OS and VISA errors
            raise UsageError('CONNECT_FAILED', 'cannot open %s: %s' % (conn, exc))

    def write(self, cmd):
        data = (cmd + '\n').encode('ascii')
        if self.kind == 'tcp':
            self.sock.sendall(data)
        elif self.kind == 'usbtmc':
            os.write(self.fd, data)
        elif self.kind == 'serial':
            self.ser.write(data)
        elif self.kind == 'visa':
            self.res.write(cmd)
        else:
            self.log.append(cmd)

    def read(self):
        if self.kind == 'tcp':
            end = time.time() + self.timeout
            while b'\n' not in self.buf:
                if time.time() > end:
                    raise UsageError('TIMEOUT', 'no answer from %s' % self.conn)
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise UsageError('CLOSED', '%s closed the connection' % self.conn)
                self.buf += chunk
            line, _, self.buf = self.buf.partition(b'\n')
            return line.decode('ascii', 'replace').strip()
        if self.kind == 'usbtmc':
            return os.read(self.fd, 65536).decode('ascii', 'replace').strip()
        if self.kind == 'serial':
            return self.ser.readline().decode('ascii', 'replace').strip()
        if self.kind == 'visa':
            return self.res.read().strip()
        q = self.log[-1] if self.log else ''
        if q == '*IDN?':
            return 'Boulder,SIM,0,1.0'
        if q.upper().startswith('SYST:ERR'):
            return '0,"No error"'
        return str(self.sim.get(q, self.sim.get(q.upper(), 0)))

    def query(self, cmd):
        if self.kind == 'visa':
            return self.res.query(cmd).strip()
        self.write(cmd)
        return self.read()

    def number(self, cmd):
        text = self.query(cmd)
        m = re.search(r'[-+]?\d+(\.\d*)?([eE][-+]?\d+)?', text)
        if not m:
            raise UsageError('BAD_ANSWER', '%s answered %r to %s' % (self.conn, text, cmd))
        return float(m.group(0))


def load_profile(path):
    prof = dict(DEFAULT)
    if path:
        try:
            prof.update(json.load(open(path)))
        except (OSError, ValueError) as exc:
            raise UsageError('BAD_PROFILE', 'cannot read the profile %s: %s' % (path, exc))
    return prof


def confirm(args, what):
    if getattr(args, 'yes', False):
        return
    if not sys.stdin.isatty():
        raise UsageError('NEEDS_YES', '%s changes the instrument: pass --yes' % what)
    if input('%s - type yes to go on: ' % what).strip().lower() != 'yes':
        raise UsageError('REFUSED', 'not confirmed: %s' % what)


def psu_select(inst, prof, ch):
    if ch and prof.get('select'):
        inst.write(prof['select'].format(ch=ch))


def check(value, lo, hi):
    ok = True
    if lo not in ('', None) and value < float(lo):
        ok = False
    if hi not in ('', None) and value > float(hi):
        ok = False
    return ok


def run_checklist(args, prof):
    rows = list(csv.DictReader(open(args.checklist, newline='', encoding='utf-8')))
    if not rows or 'scpi' not in rows[0]:
        raise UsageError('BAD_CHECKLIST', '%s is not a bringup_plan.py checklist (no scpi column)' % args.checklist)
    psu = Instrument(args.psu) if args.psu else None
    dmm = Instrument(args.dmm) if args.dmm else None
    interactive = sys.stdin.isatty() and not args.no_prompt
    powered, failed, measured = False, [], 0
    try:
        for r in rows:
            q = (r.get('scpi') or '').strip()
            label = 'step %s: %s @ %s' % (r['step'], r['check'], r['where'] or '-')
            value = None
            if q.startswith('PSU:SET'):
                if not psu:
                    print('%s: no --psu, set the supply by hand' % label, file=OUT)
                    continue
                v, a = (float(x) for x in q.split()[1:3])
                confirm(args, 'switch the supply on at %g V, %g A limit' % (v, a))
                psu_select(psu, prof, args.channel)
                psu.write(prof['volt'].format(ch=args.channel, v=v, a=a))
                psu.write(prof['curr'].format(ch=args.channel, v=v, a=a))
                psu.write(prof['on'].format(ch=args.channel))
                powered = True
                time.sleep(args.settle)
                r['measured'], r['pass'] = 'on', 'yes'
                print('%s: supply on' % label, file=OUT)
                continue
            if q.startswith('PSU:') and psu:
                psu_select(psu, prof, args.channel)
                value = psu.number(prof['meas_curr' if 'CURR' in q else 'meas_volt'])
            elif q.startswith('DMM:') and dmm:
                if interactive:
                    a = input('%s - place the probes, Enter to measure, s to skip: ' % label).strip().lower()
                    if a == 's':
                        continue
                key = {'VOLT:DC': 'dmm_volt', 'CURR': 'dmm_curr', 'RES': 'dmm_res', 'VOLT:AC': 'dmm_vac'}
                k = next((v for s, v in key.items() if s in q), 'dmm_volt')
                value = dmm.number(prof[k])
            elif interactive:
                a = input('%s - value, or p (pass) / f (fail), Enter to skip: ' % label).strip()
                if a.lower() in ('p', 'f'):
                    r['pass'] = 'yes' if a.lower() == 'p' else 'no'
                    if a.lower() == 'f':
                        failed.append(r['step'])
                    continue
                if not a:
                    continue
                value = float(a)
            else:
                continue
            measured += 1
            ok = check(value, r.get('min'), r.get('max'))
            r['measured'], r['pass'] = '%.6g' % value, 'yes' if ok else 'no'
            print('%s: %.6g %s %s' % (label, value, r.get('unit', ''), 'ok' if ok else 'OUT OF LIMITS'), file=OUT)
            if not ok:
                failed.append(r['step'])
                if powered and q.startswith('PSU:'):
                    break                                     # wrong current: stop and switch off
    finally:
        if powered and psu:
            psu_select(psu, prof, args.channel)
            psu.write(prof['off'].format(ch=args.channel))
            print('supply off', file=OUT)
    out = args.out or re.sub(r'\.csv$', '', args.checklist) + '_results.csv'
    with open(out, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return dict(out=out, measured=measured, failed=failed)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--json', action='store_true', help='print one JSON result object')
    ap.add_argument('--timeout', type=float, default=5.0, help='seconds to wait for an answer (default 5)')
    ap.add_argument('--profile', help='JSON file with the commands of an instrument that differs from SCPI-1999')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('idn')
    p.add_argument('conn')
    p = sub.add_parser('query')
    p.add_argument('conn')
    p.add_argument('command')
    p = sub.add_parser('write')
    p.add_argument('conn')
    p.add_argument('command')
    p.add_argument('--yes', action='store_true')
    p = sub.add_parser('psu')
    p.add_argument('conn')
    p.add_argument('--channel', type=int, default=0)
    p.add_argument('--volt', type=float)
    p.add_argument('--curr', type=float)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--on', action='store_true')
    g.add_argument('--off', action='store_true')
    p.add_argument('--measure', action='store_true')
    p.add_argument('--yes', action='store_true')
    p = sub.add_parser('dmm')
    p.add_argument('conn')
    p.add_argument('what', choices=('volt', 'curr', 'res', 'vac'))
    p = sub.add_parser('run')
    p.add_argument('checklist')
    p.add_argument('--psu')
    p.add_argument('--dmm')
    p.add_argument('--channel', type=int, default=0)
    p.add_argument('--settle', type=float, default=1.0, help='seconds after switching the supply on (default 1)')
    p.add_argument('--out')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--no-prompt', action='store_true', help='measure without waiting for Enter')
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = '--json' in argv                            # accepted before or after the command
    args = ap.parse_args([a for a in argv if a != '--json'])
    args.json = as_json
    global OUT
    OUT = sys.stderr if as_json else sys.stdout
    try:
        prof = load_profile(args.profile)
        details, status, code = {}, 'ok', 0
        if args.cmd == 'idn':
            inst = Instrument(args.conn, args.timeout)
            details = dict(idn=inst.query('*IDN?'), error=inst.query('SYST:ERR?'))
            summary = details['idn']
        elif args.cmd == 'query':
            inst = Instrument(args.conn, args.timeout)
            details = dict(answer=inst.query(args.command))
            summary = details['answer']
        elif args.cmd == 'write':
            confirm(args, 'send %r' % args.command)
            inst = Instrument(args.conn, args.timeout)
            inst.write(args.command)
            details = dict(error=inst.query('SYST:ERR?'))
            summary = 'sent %s (%s)' % (args.command, details['error'])
        elif args.cmd == 'psu':
            inst = Instrument(args.conn, args.timeout)
            change = args.volt is not None or args.curr is not None or args.on or args.off
            if change:
                confirm(args, 'change the supply (%s)' % ', '.join(x for x in (
                    args.volt is not None and '%g V' % args.volt, args.curr is not None and '%g A' % args.curr,
                    args.on and 'output on', args.off and 'output off') if x))
                psu_select(inst, prof, args.channel)
                if args.volt is not None:
                    inst.write(prof['volt'].format(ch=args.channel, v=args.volt, a=args.curr or 0))
                if args.curr is not None:
                    inst.write(prof['curr'].format(ch=args.channel, v=args.volt or 0, a=args.curr))
                if args.on:
                    inst.write(prof['on'].format(ch=args.channel))
                if args.off:
                    inst.write(prof['off'].format(ch=args.channel))
            if args.measure or not change:
                psu_select(inst, prof, args.channel)
                details = dict(volt=inst.number(prof['meas_volt']), curr=inst.number(prof['meas_curr']))
            summary = ', '.join('%s %.6g' % kv for kv in details.items()) or 'done'
        elif args.cmd == 'dmm':
            inst = Instrument(args.conn, args.timeout)
            details = dict(value=inst.number(prof['dmm_' + args.what]), what=args.what)
            summary = '%.6g' % details['value']
        else:
            details = run_checklist(args, prof)
            status, code = ('fail', 1) if details['failed'] else ('ok', 0)
            summary = '%d measured, %d out of limits -> %s' % (details['measured'], len(details['failed']),
                                                                details['out'])
        if args.json:
            print(json.dumps(result(status, summary, details)))
        else:
            print(summary)
        return code
    except UsageError as exc:
        if args.json:
            print(json.dumps(result('error', exc.message, {}, {'code': exc.code, 'message': exc.message})))
        else:
            print('scpi: error %s: %s' % (exc.code, exc.message), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('scpi: stopped', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
