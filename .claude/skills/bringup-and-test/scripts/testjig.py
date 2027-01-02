#!/usr/bin/env python3
"""testjig: drawings for a pogo-pin test jig (bed of nails) from a KiCad board.

Reads a .kicad_pcb (KiCad 6 to 10, no KiCad needed) and collects the probe points: every test point footprint
(reference TP..., or a footprint whose name contains TestPoint) and any pad named with --pad REF.PAD, plus the
mounting holes as alignment pins. It writes into the output folder (default: jig/ next to the board):

  jig_points.csv   name, net, side, x / y in KiCad coordinates and in jig coordinates (mm, origin at the lower
                   left corner of the board outline, y up, seen from the top), pad size, warnings
  jig.svg          board outline, probe points (labelled with the net) and alignment holes, top view
  jig.dxf          the same as circles and lines (DXF R12, mm) for a CNC or laser cutter
  jig_plate.scad   an OpenSCAD plate: probe holes for the pogo receptacles and holes for the alignment pins;
                   set probe_hole / align_hole from the pogo pin's data sheet before printing or milling

Checks (warnings in the CSV and the summary): a probe pad smaller than --min-pad (default 1.0 mm), two probes
closer than --min-pitch (default 2.54 mm, the usual 100-mil probe), a probe closer than --edge (default 3 mm) to
the board edge, probes on the other side than --side.

Usage examples:
  testjig.py hardware/MyBoard/MyBoard.kicad_pcb
  testjig.py board.kicad_pcb --side bottom --pad J1.1 --pad J1.2 --probe-hole 1.7 --out jig
  testjig.py board.kicad_pcb --json

Exit codes: 0 drawings written, 1 no probe point found, 2 usage or runtime error. --json prints one result object.
"""
import argparse
import csv
import json
import math
import os
import re
import sys


class UsageError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def result(status, summary, details, error=None):
    return {'status': status, 'action': 'testjig', 'summary': summary, 'details': details, 'error': error}


def parse(text):
    """S-expression to nested lists of str (quoted strings unquoted)"""
    tok = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
    stack, cur = [], []
    for m in tok.finditer(text):
        t = m.group(0)
        if t == '(':
            stack.append(cur)
            cur = []
        elif t == ')':
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t.startswith('"') else t)
    return cur[0] if cur else []


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    k = kids(node, name)
    return k[0] if k else None


def xy(node, name='at'):
    k = kid(node, name)
    return (float(k[1]), float(k[2]), float(k[3]) if len(k) > 3 and re.match(r'^-?[\d.]+$', str(k[3])) else 0.0) \
        if k else (0.0, 0.0, 0.0)


def board(path):
    try:
        root = parse(open(path, encoding='utf-8').read())
    except OSError as exc:
        raise UsageError('NOT_FOUND', 'cannot read %s: %s' % (path, exc))
    if not root or root[0] != 'kicad_pcb':
        raise UsageError('BAD_INPUT', '%s is not a KiCad board file' % path)
    fps = []
    for fp in kids(root, 'footprint'):
        lib = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else ''
        fx, fy, frot = xy(fp)
        layer = (kid(fp, 'layer') or ['', 'F.Cu'])[1]
        ref = ''
        for prop in kids(fp, 'property'):
            if len(prop) > 2 and prop[1] == 'Reference':
                ref = prop[2]
        for t in kids(fp, 'fp_text'):                     # KiCad 6 / 7 files
            if len(t) > 2 and t[1] == 'reference':
                ref = t[2]
        pads = []
        a = math.radians(frot)
        for p in kids(fp, 'pad'):
            px, py, _ = xy(p)
            bx = fx + px * math.cos(a) + py * math.sin(a)
            by = fy - px * math.sin(a) + py * math.cos(a)
            size = kid(p, 'size')
            drill = kid(p, 'drill')
            net = kid(p, 'net')
            netname = (net[2] if len(net) > 2 else net[1]) if net else ''
            pads.append(dict(num=p[1] if len(p) > 1 else '', type=p[2] if len(p) > 2 else '', x=bx, y=by,
                             w=float(size[1]) if size else 0.0, h=float(size[2]) if size and len(size) > 2 else 0.0,
                             drill=float(drill[-1]) if drill and re.match(r'^[\d.]+$', str(drill[-1])) else 0.0,
                             net=netname))
        fps.append(dict(ref=ref, lib=lib, x=fx, y=fy, side='bottom' if layer.startswith('B.') else 'top', pads=pads))
    outline = []
    for kind in ('gr_line', 'gr_arc', 'gr_rect', 'gr_circle', 'gr_poly'):
        for g in kids(root, kind):
            if (kid(g, 'layer') or ['', ''])[1] != 'Edge.Cuts':
                continue
            if kind == 'gr_line':
                outline.append([xy(g, 'start')[:2], xy(g, 'end')[:2]])
            elif kind == 'gr_rect':
                (x0, y0), (x1, y1) = xy(g, 'start')[:2], xy(g, 'end')[:2]
                outline.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
            elif kind == 'gr_arc':
                outline.append(arc(xy(g, 'start')[:2], xy(g, 'mid')[:2], xy(g, 'end')[:2]))
            elif kind == 'gr_circle':
                (cx, cy), (ex, ey) = xy(g, 'center')[:2], xy(g, 'end')[:2]
                r = math.hypot(ex - cx, ey - cy)
                outline.append([(cx + r * math.cos(t * math.pi / 24), cy + r * math.sin(t * math.pi / 24))
                                for t in range(49)])
            else:
                pts = [(float(q[1]), float(q[2])) for q in kids(kid(g, 'pts') or [], 'xy')]
                outline.append(pts + pts[:1])
    if not outline:
        raise UsageError('NO_OUTLINE', '%s has no Edge.Cuts outline' % path)
    return fps, outline


def arc(s, m, e, n=16):
    """three-point arc as a polyline"""
    ax, ay = s
    bx, by = m
    cx, cy = e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return [s, e]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(p[1] - uy, p[0] - ux) for p in (s, m, e))

    def between(a, b, c):                                # is b on the way from a to c counter-clockwise
        return (b - a) % (2 * math.pi) < (c - a) % (2 * math.pi)
    span = (t1 - t0) % (2 * math.pi)
    if not between(t0, tm, t1):
        span -= 2 * math.pi
    return [(ux + r * math.cos(t0 + span * i / n), uy + r * math.sin(t0 + span * i / n)) for i in range(n + 1)]


def seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def collect(fps, outline, extra, side, min_pad, min_pitch, edge):
    probes, holes = [], []
    want = {}
    for e in extra:
        if '.' not in e:
            raise UsageError('BAD_ARGUMENT', '--pad wants REF.PAD (e.g. J1.1), got %r' % e)
        r, p = e.split('.', 1)
        want.setdefault(r, set()).add(p)
    found = set()
    for fp in fps:
        is_tp = re.match(r'^TP\d', fp['ref']) or 'TESTPOINT' in fp['lib'].upper().replace('_', '')
        if 'MOUNTINGHOLE' in fp['lib'].upper().replace('_', ''):
            d = max([p['drill'] or p['w'] for p in fp['pads']] or [0])
            holes.append(dict(ref=fp['ref'], x=fp['x'], y=fp['y'], d=round(d, 3)))
            continue
        for p in fp['pads']:
            if is_tp or p['num'] in want.get(fp['ref'], ()):
                if fp['ref'] in want and p['num'] in want[fp['ref']]:
                    found.add('%s.%s' % (fp['ref'], p['num']))
                # a through-hole pad can be probed from either side
                pside = 'both' if p['drill'] else fp['side']
                probes.append(dict(name='%s.%s' % (fp['ref'], p['num']) if not is_tp else fp['ref'], net=p['net'],
                                   side=pside, x=p['x'], y=p['y'], size=round(min(p['w'], p['h'] or p['w']), 3),
                                   warn=[]))
    missing = sorted('%s.%s' % (r, p) for r, ps in want.items() for p in ps if '%s.%s' % (r, p) not in found)
    if missing:
        raise UsageError('NO_PAD', 'no such pad: %s' % ', '.join(missing))
    segs = [(a, b) for poly in outline for a, b in zip(poly, poly[1:])]
    for i, p in enumerate(probes):
        if p['size'] < min_pad:
            p['warn'].append('pad %.2f mm < %.2f mm' % (p['size'], min_pad))
        if p['side'] not in (side, 'both'):
            p['warn'].append('pad on the %s side' % p['side'])
        e = min(seg_dist((p['x'], p['y']), a, b) for a, b in segs)
        if e < edge:
            p['warn'].append('%.2f mm from the board edge' % e)
        for q in probes[:i]:
            d = math.hypot(p['x'] - q['x'], p['y'] - q['y'])
            if d < min_pitch:
                p['warn'].append('%.2f mm from %s' % (d, q['name']))
    return probes, holes


def write(out, probes, holes, outline, args):
    xs = [x for poly in outline for x, _ in poly]
    ys = [y for poly in outline for _, y in poly]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    J = lambda x, y: (round(x - x0, 3), round(y1 - y, 3))          # jig: origin lower left, y up
    with open(os.path.join(out, 'jig_points.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['name', 'net', 'side', 'kicad_x', 'kicad_y', 'jig_x', 'jig_y', 'pad_mm', 'kind', 'warnings'])
        for p in probes:
            w.writerow([p['name'], p['net'], p['side'], round(p['x'], 3), round(p['y'], 3), *J(p['x'], p['y']),
                        p['size'], 'probe', '; '.join(p['warn'])])
        for h in holes:
            w.writerow([h['ref'], '', 'both', round(h['x'], 3), round(h['y'], 3), *J(h['x'], h['y']), h['d'],
                        'alignment', ''])
    m = 4.0
    W, H = x1 - x0 + 2 * m, y1 - y0 + 2 * m
    S = lambda x, y: (round(x - x0 + m, 3), round(y - y0 + m, 3))  # SVG: KiCad orientation (top view, y down)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" viewBox="0 0 %g %g">' % (W, H, W, H),
           '<rect width="100%" height="100%" fill="white"/>']
    for poly in outline:
        svg.append('<polyline fill="none" stroke="black" stroke-width="0.15" points="%s"/>' % ' '.join(
            '%g,%g' % S(x, y) for x, y in poly))
    for h in holes:
        svg.append('<circle cx="%g" cy="%g" r="%g" fill="none" stroke="#1565c0" stroke-width="0.2"/>' % (
            *S(h['x'], h['y']), args.align_hole / 2 if args.align_hole else h['d'] / 2))
    for p in probes:
        c = '#c62828' if p['warn'] else '#2e7d32'
        sx, sy = S(p['x'], p['y'])
        svg.append('<circle cx="%g" cy="%g" r="%g" fill="none" stroke="%s" stroke-width="0.2"/>' % (
            sx, sy, args.probe_hole / 2, c))
        svg.append('<text x="%g" y="%g" font-size="1.2" font-family="sans-serif" fill="%s">%s</text>' % (
            sx + args.probe_hole / 2 + 0.3, sy + 0.4, c, (p['net'] or p['name']).replace('&', '&amp;').replace('<', '')))
    svg.append('</svg>')
    open(os.path.join(out, 'jig.svg'), 'w').write('\n'.join(svg) + '\n')
    dxf = ['0', 'SECTION', '2', 'ENTITIES']
    for poly in outline:
        for a, b in zip(poly, poly[1:]):
            dxf += ['0', 'LINE', '8', 'OUTLINE', '10', '%g' % J(*a)[0], '20', '%g' % J(*a)[1], '30', '0',
                    '11', '%g' % J(*b)[0], '21', '%g' % J(*b)[1], '31', '0']
    for p in probes:
        dxf += ['0', 'CIRCLE', '8', 'PROBES', '10', '%g' % J(p['x'], p['y'])[0], '20', '%g' % J(p['x'], p['y'])[1],
                '30', '0', '40', '%g' % (args.probe_hole / 2)]
    for h in holes:
        dxf += ['0', 'CIRCLE', '8', 'ALIGNMENT', '10', '%g' % J(h['x'], h['y'])[0], '20', '%g' % J(h['x'], h['y'])[1],
                '30', '0', '40', '%g' % ((args.align_hole or h['d']) / 2)]
    dxf += ['0', 'ENDSEC', '0', 'EOF']
    open(os.path.join(out, 'jig.dxf'), 'w').write('\n'.join(dxf) + '\n')
    scad = ['// Test jig plate from testjig.py: probe holes for the pogo receptacles, holes for the alignment pins.',
            '// Coordinates: mm from the lower left corner of the board outline, seen from the top.',
            '// Set probe_hole and align_hole from the pogo pin / receptacle data sheet before making it.',
            'probe_hole = %g;   // receptacle hole' % args.probe_hole,
            'align_hole = %g;   // alignment pin hole (board mounting holes)' % (args.align_hole or 0),
            'plate = %g;        // plate thickness' % args.plate, 'margin = %g;       // plate beyond the board' % args.margin,
            'board = [%g, %g];' % (round(x1 - x0, 3), round(y1 - y0, 3)),
            'probes = [%s];' % ', '.join('[%g, %g]' % J(p['x'], p['y']) for p in probes),
            'holes = [%s];' % ', '.join('[%g, %g, %g]' % (*J(h['x'], h['y']), h['d']) for h in holes),
            'difference() {', '    translate([-margin, -margin, 0]) cube([board[0] + 2 * margin, board[1] + 2 * margin, plate]);',
            '    for (p = probes) translate([p[0], p[1], -1]) cylinder(d = probe_hole, h = plate + 2, $fn = 32);',
            '    for (h = holes) translate([h[0], h[1], -1]) cylinder(d = align_hole > 0 ? align_hole : h[2], h = plate + 2, $fn = 48);',
            '}']
    open(os.path.join(out, 'jig_plate.scad'), 'w').write('\n'.join(scad) + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pcb', help='KiCad board file (.kicad_pcb)')
    ap.add_argument('--out', help='output folder (default: jig/ next to the board)')
    ap.add_argument('--side', choices=('top', 'bottom'), default='bottom', help='side the probes touch (default bottom)')
    ap.add_argument('--pad', action='append', default=[], metavar='REF.PAD', help='probe this pad too (repeatable)')
    ap.add_argument('--probe-hole', type=float, default=1.7, help='hole for a pogo receptacle, mm (default 1.7)')
    ap.add_argument('--align-hole', type=float, default=0.0, help='alignment pin hole, mm (default: the mounting hole)')
    ap.add_argument('--plate', type=float, default=6.0, help='plate thickness, mm (default 6)')
    ap.add_argument('--margin', type=float, default=5.0, help='plate margin around the board, mm (default 5)')
    ap.add_argument('--min-pad', type=float, default=1.0, help='smallest probe pad, mm (default 1.0)')
    ap.add_argument('--min-pitch', type=float, default=2.54, help='closest probe spacing, mm (default 2.54)')
    ap.add_argument('--edge', type=float, default=3.0, help='closest probe to the board edge, mm (default 3)')
    ap.add_argument('--json', action='store_true', help='print one JSON result object')
    args = ap.parse_args(argv)
    try:
        fps, outline = board(args.pcb)
        probes, holes = collect(fps, outline, args.pad, args.side, args.min_pad, args.min_pitch, args.edge)
        out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.pcb)), 'jig')
        os.makedirs(out, exist_ok=True)
        if probes:
            write(out, probes, holes, outline, args)
        warns = sum(len(p['warn']) for p in probes)
        summary = '%d probes, %d alignment holes, %d warnings -> %s' % (len(probes), len(holes), warns, out)
        status = 'fail' if not probes else ('warn' if warns else 'ok')
        if not probes:
            summary = 'no test point (TP... or a TestPoint footprint) and no --pad: nothing to probe'
        if args.json:
            print(json.dumps(result(status, summary, dict(out=out, probes=probes, holes=holes))))
        else:
            print('testjig: ' + summary)
            for p in probes:
                if p['warn']:
                    print('  %s (%s): %s' % (p['name'], p['net'], '; '.join(p['warn'])))
        return 1 if not probes else 0
    except UsageError as exc:
        if args.json:
            print(json.dumps(result('error', exc.message, {}, {'code': exc.code, 'message': exc.message})))
        else:
            print('testjig: error %s: %s' % (exc.code, exc.message), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
