#!/usr/bin/env python3
"""factory_test: run a production test sequence on one board and log the result.

The sequence is a JSON file (YAML too when PyYAML is installed) with a list of steps; each step does one thing:

  {"id": "power", "psu": {"volt": 12, "curr": 0.3, "on": true}}            set the supply (scpi.py, --psu)
  {"id": "idle", "measure": "psu.curr", "min": 0.005, "max": 0.08}          read the supply or the multimeter:
                                                                            psu.curr, psu.volt, dmm.volt,
                                                                            dmm.curr, dmm.res, dmm.vac
  {"id": "3v3", "measure": "dmm.volt", "min": 3.2, "max": 3.4,
   "prompt": "probe TP3"}                                                   asks the operator first (Enter)
  {"id": "flash", "run": "esptool.py --chip esp32s3 -p {port} write_flash 0x0 {firmware}", "timeout": 120}
                                                                            a command; exit code 0 passes
                                                                            ("expect_rc" for another code)
  {"id": "selftest", "serial": {"port": "{port}", "baud": 115200, "send": "selftest",
   "expect": "\\\\[PASS\\\\] selftest", "fail": "\\\\[FAIL\\\\]|\\\\[ERROR\\\\]", "timeout": 15}}
                                                                            serial console (needs pyserial)
  {"id": "mac", "serial": {..., "send": "mac", "expect": "MAC ([0-9A-F:]{17})"}, "record": "mac"}
  {"id": "label", "run": "python3 provision.py --serial {serial} --mac {mac}"}
  {"id": "look", "ask": "Both LEDs lit?"}                                   operator answers y / n
  {"id": "settle", "wait": 2}

"record": NAME stores a value for later steps and the log: the first group of "expect" (serial) or of "capture"
(a regex on the command's output), or the measured number. Strings may use {serial}, {date}, {time}, every
--var KEY=VALUE and every recorded value. The run stops at the first failed step (--keep-going runs the rest),
switches the supply off at the end, and writes <log>/<serial>.json plus one row in <log>/results.csv.

Usage examples:
  factory_test.py sequence.json --serial SN0001 --psu tcp://192.168.1.50 --dmm usbtmc:///dev/usbtmc0 \\
      --var port=/dev/ttyACM0 --var firmware=build/app.bin --yes
  factory_test.py sequence.json --serial-file counter.txt --prefix BH-2026- --log factory_logs
  factory_test.py sequence.json --check            # check the sequence file only

Safety: the supply is only switched on with --yes or a typed confirmation; commands come from the sequence file
you wrote, run with the shell. Keys and secrets for provisioning belong in environment variables or a file outside
the project, read by your provisioning command, never in the sequence or the log.

Exit codes: 0 board passed (or --check found the file valid), 1 board failed, 2 usage or runtime error.
--json prints one result object {"status", "action", "summary", "details", "error"}.
"""
import argparse
import csv
import datetime
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scpi  # noqa: E402

KINDS = ('psu', 'measure', 'run', 'serial', 'ask', 'wait')


class UsageError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def result(status, summary, details, error=None):
    return {'status': status, 'action': 'factory_test', 'summary': summary, 'details': details, 'error': error}


def load(path):
    try:
        text = open(path, encoding='utf-8').read()
    except OSError as exc:
        raise UsageError('NOT_FOUND', 'cannot read %s: %s' % (path, exc))
    if path.endswith(('.yml', '.yaml')):
        try:
            import yaml
        except ImportError:
            raise UsageError('MISSING_MODULE', 'a YAML sequence needs PyYAML (pip install pyyaml), or use JSON')
        seq = yaml.safe_load(text)
    else:
        try:
            seq = json.loads(text)
        except ValueError as exc:
            raise UsageError('BAD_SEQUENCE', '%s: %s' % (path, exc))
    steps = seq.get('steps') if isinstance(seq, dict) else seq
    if not isinstance(steps, list) or not steps:
        raise UsageError('BAD_SEQUENCE', '%s has no steps list' % path)
    ids = set()
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or not s.get('id'):
            raise UsageError('BAD_SEQUENCE', 'step %d has no id' % (i + 1))
        if s['id'] in ids:
            raise UsageError('BAD_SEQUENCE', 'step id %r used twice' % s['id'])
        ids.add(s['id'])
        k = [x for x in KINDS if x in s]
        if len(k) != 1:
            raise UsageError('BAD_SEQUENCE', 'step %r needs exactly one of %s' % (s['id'], ', '.join(KINDS)))
        if 'measure' in s and not re.match(r'^(psu\.(curr|volt)|dmm\.(volt|curr|res|vac))$', s['measure']):
            raise UsageError('BAD_SEQUENCE', 'step %r: measure must be psu.curr / psu.volt / dmm.volt / dmm.curr / '
                             'dmm.res / dmm.vac' % s['id'])
    return (seq if isinstance(seq, dict) else {}), steps


def fill(text, env):
    def sub(m):
        if m.group(1) not in env:
            raise UsageError('MISSING_VARIABLE', '{%s} is not set (--var %s=..., or record it in an earlier step)'
                             % (m.group(1), m.group(1)))
        return str(env[m.group(1)])
    return re.sub(r'\{(\w+)\}', sub, text) if isinstance(text, str) else text


def serial_step(cfg, env, interactive):
    try:
        import serial
    except ImportError:
        raise UsageError('MISSING_MODULE', 'serial steps need pyserial (pip install pyserial)')
    port, baud = fill(cfg.get('port', '{port}'), env), int(cfg.get('baud', 115200))
    end = time.time() + float(cfg.get('open_timeout', 5))
    while True:                                         # native USB ports come back a moment after a reset
        try:
            ser = serial.serial_for_url(port, baud, timeout=0.2)
            break
        except (serial.SerialException, OSError) as exc:
            if time.time() > end:
                raise UsageError('PORT', 'cannot open %s: %s' % (port, exc))
            time.sleep(0.3)
    try:
        if cfg.get('send') is not None:
            ser.write((fill(cfg['send'], env) + cfg.get('eol', '\n')).encode())
        expect = re.compile(fill(cfg.get('expect', r'\[READY\]'), env))
        fail = re.compile(fill(cfg['fail'], env)) if cfg.get('fail') else None
        lines, buf = [], b''
        end = time.time() + float(cfg.get('timeout', 10))
        while time.time() < end:
            buf += ser.read(256)
            while b'\n' in buf:
                raw, _, buf = buf.partition(b'\n')
                line = raw.decode('utf-8', 'replace').rstrip('\r')
                lines.append(line)
                if fail and fail.search(line):
                    return False, None, 'failure line: %s' % line
                m = expect.search(line)
                if m:
                    return True, (m.group(1) if m.groups() else line), line
        return False, None, 'no match for %s in %.0f s (%d lines)' % (expect.pattern, float(cfg.get('timeout', 10)),
                                                                     len(lines))
    finally:
        ser.close()


def run_steps(steps, args, env, prof):
    psu = scpi.Instrument(args.psu, args.timeout) if args.psu else None
    dmm = scpi.Instrument(args.dmm, args.timeout) if args.dmm else None
    interactive = sys.stdin.isatty() and not args.no_prompt
    log, powered, ok_all = [], False, True
    try:
        for s in steps:
            t0 = time.time()
            rec = dict(id=s['id'], ok=True, value=None, note='')
            try:
                if 'psu' in s:
                    if not psu:
                        raise UsageError('NO_INSTRUMENT', 'step %r needs --psu' % s['id'])
                    c = s['psu']
                    if c.get('on'):
                        if not args.yes:
                            if not interactive or input('switch the supply on at %s V, %s A - type yes: ' % (
                                    c.get('volt'), c.get('curr'))).strip().lower() != 'yes':
                                raise UsageError('NEEDS_YES', 'switching the supply on needs --yes')
                    scpi.psu_select(psu, prof, c.get('channel', args.channel))
                    ch = c.get('channel', args.channel)
                    if 'volt' in c:
                        psu.write(prof['volt'].format(ch=ch, v=c['volt'], a=c.get('curr', 0)))
                    if 'curr' in c:
                        psu.write(prof['curr'].format(ch=ch, v=c.get('volt', 0), a=c['curr']))
                    if c.get('on'):
                        psu.write(prof['on'].format(ch=ch))
                        powered = True
                    if c.get('off'):
                        psu.write(prof['off'].format(ch=ch))
                        powered = False
                elif 'measure' in s:
                    inst_name, what = s['measure'].split('.')
                    inst = psu if inst_name == 'psu' else dmm
                    if not inst:
                        raise UsageError('NO_INSTRUMENT', 'step %r needs --%s' % (s['id'], inst_name))
                    if s.get('prompt') and interactive:
                        input('%s - Enter to measure: ' % fill(s['prompt'], env))
                    key = ('meas_' + what) if inst_name == 'psu' else ('dmm_' + what)
                    if inst_name == 'psu':
                        scpi.psu_select(psu, prof, args.channel)
                    v = inst.number(prof[key])
                    rec['value'] = v
                    rec['ok'] = scpi.check(v, s.get('min'), s.get('max'))
                    if not rec['ok']:
                        rec['note'] = '%.6g outside %s..%s' % (v, s.get('min', ''), s.get('max', ''))
                elif 'run' in s:
                    cmd = fill(s['run'], env)
                    try:
                        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                           timeout=float(s.get('timeout', 60)))
                        out = r.stdout + r.stderr
                        rec['ok'] = r.returncode == int(s.get('expect_rc', 0))
                        rec['note'] = 'exit %d' % r.returncode + ('' if rec['ok'] else ': ' + out.strip()[-200:])
                        if s.get('capture'):
                            m = re.search(fill(s['capture'], env), out)
                            rec['value'] = (m.group(1) if m.groups() else m.group(0)) if m else None
                            if m is None:
                                rec['ok'], rec['note'] = False, 'capture %s not found' % s['capture']
                    except subprocess.TimeoutExpired:
                        rec['ok'], rec['note'] = False, 'timed out after %s s' % s.get('timeout', 60)
                elif 'serial' in s:
                    rec['ok'], rec['value'], rec['note'] = serial_step(s['serial'], env, interactive)
                elif 'ask' in s:
                    if not interactive:
                        rec['ok'], rec['note'] = False, 'needs an operator (no terminal)'
                    else:
                        a = input('%s [y/n]: ' % fill(s['ask'], env)).strip().lower()
                        rec['ok'], rec['value'] = a.startswith('y'), a
                elif 'wait' in s:
                    time.sleep(float(s['wait']))
            except scpi.UsageError as exc:
                rec['ok'], rec['note'] = False, exc.message
            if s.get('record') and rec['value'] is not None:
                env[s['record']] = rec['value']
            rec['seconds'] = round(time.time() - t0, 2)
            log.append(rec)
            print('%-14s %s %s %s' % (s['id'], 'PASS' if rec['ok'] else 'FAIL',
                                      '' if rec['value'] is None else rec['value'], rec['note']),
                  file=sys.stderr if args.json else sys.stdout)
            if not rec['ok']:
                ok_all = False
                if not args.keep_going:
                    break
    finally:
        if powered and psu:
            scpi.psu_select(psu, prof, args.channel)
            psu.write(prof['off'].format(ch=args.channel))
    return ok_all, log


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('sequence', help='JSON (or YAML) test sequence')
    ap.add_argument('--serial', help='serial number of this board')
    ap.add_argument('--serial-file', help='counter file: the next serial number is taken from it and stored back')
    ap.add_argument('--prefix', default='', help='text before the counter (with --serial-file)')
    ap.add_argument('--var', action='append', default=[], metavar='KEY=VALUE', help='a {KEY} for the steps')
    ap.add_argument('--psu')
    ap.add_argument('--dmm')
    ap.add_argument('--channel', type=int, default=0)
    ap.add_argument('--profile', help='scpi.py command profile (JSON) for instruments outside SCPI-1999')
    ap.add_argument('--timeout', type=float, default=5.0)
    ap.add_argument('--log', default='factory_logs', help='log folder (default factory_logs)')
    ap.add_argument('--operator', default=os.environ.get('USER', ''))
    ap.add_argument('--keep-going', action='store_true', help='run every step even after a failure')
    ap.add_argument('--no-prompt', action='store_true', help='never wait for the operator')
    ap.add_argument('--yes', action='store_true', help='allow switching the supply on')
    ap.add_argument('--check', action='store_true', help='check the sequence file only')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    try:
        meta, steps = load(args.sequence)
        if args.check:
            summary = '%s: %d steps, valid' % (args.sequence, len(steps))
            print(json.dumps(result('ok', summary, dict(steps=[s['id'] for s in steps]))) if args.json else summary)
            return 0
        if args.serial:
            serial_no = args.serial
        elif args.serial_file:
            n = int(open(args.serial_file).read().strip() or 0) if os.path.exists(args.serial_file) else 1
            serial_no = '%s%04d' % (args.prefix, n)
        else:
            raise UsageError('MISSING_PARAMETER', 'give --serial or --serial-file')
        now = datetime.datetime.now()
        env = dict(serial=serial_no, date=now.strftime('%Y-%m-%d'), time=now.strftime('%H:%M:%S'))
        for kv in args.var:
            k, sep, v = kv.partition('=')
            if not sep:
                raise UsageError('BAD_ARGUMENT', '--var wants KEY=VALUE, got %r' % kv)
            env[k] = v
        prof = scpi.load_profile(args.profile)
        ok, log = run_steps(steps, args, env, prof)
        os.makedirs(args.log, exist_ok=True)
        unit = dict(product=meta.get('product', ''), serial=serial_no, operator=args.operator,
                    started=now.isoformat(timespec='seconds'), result='pass' if ok else 'fail', steps=log,
                    records={k: v for k, v in env.items() if k not in ('date', 'time')})
        json.dump(unit, open(os.path.join(args.log, '%s.json' % re.sub(r'[^\w.-]', '_', serial_no)), 'w'), indent=1)
        table = os.path.join(args.log, 'results.csv')
        new = not os.path.exists(table)
        with open(table, 'a', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            if new:
                w.writerow(['serial', 'started', 'operator', 'result', 'failed_step'] + [s['id'] for s in steps])
            failed = next((r['id'] for r in log if not r['ok']), '')
            vals = {r['id']: ('' if r['value'] is None else r['value']) for r in log}
            w.writerow([serial_no, unit['started'], args.operator, unit['result'], failed] +
                       [vals.get(s['id'], '') for s in steps])
        if args.serial_file and not args.serial:
            n = int(open(args.serial_file).read().strip() or 0) if os.path.exists(args.serial_file) else 1
            open(args.serial_file, 'w').write('%d\n' % (n + 1))
        summary = '%s: %s (%d of %d steps run)' % (serial_no, unit['result'].upper(), len(log), len(steps))
        print(json.dumps(result('ok' if ok else 'fail', summary, unit)) if args.json else summary)
        return 0 if ok else 1
    except (UsageError, scpi.UsageError) as exc:
        if args.json:
            print(json.dumps(result('error', exc.message, {}, {'code': exc.code, 'message': exc.message})))
        else:
            print('factory_test: error %s: %s' % (exc.code, exc.message), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('factory_test: stopped', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
