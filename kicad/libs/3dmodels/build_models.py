"""Build the 3D models that neither KiCad's library nor the makers provide.

Run with FreeCAD's command line interpreter:

    freecadcmd kicad/libs/3dmodels/build_models.py

Each model is drawn from the outline drawing in the part's datasheet and written to
mb_bridge.3dshapes/ as a STEP file with colours. The outer sizes, the pin positions and the heights
follow the drawings. Details inside the outline, such as the contact shapes, are simplified.

Model axes are KiCad's: the origin is the footprint's origin, X is the footprint's X, Y is the
footprint's Y mirrored, and Z points up from the board's top side. All dimensions are millimetres.
"""
import os
import re

import FreeCAD
import Part

V = FreeCAD.Vector
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "mb_bridge.3dshapes")

BLACK = (0.08, 0.08, 0.09)
GREEN = (0.16, 0.52, 0.24)
TIN = (0.80, 0.80, 0.78)
NICKEL = (0.72, 0.73, 0.75)
BRASS = (0.80, 0.63, 0.26)
WHITE = (0.92, 0.92, 0.90)
FERRITE = (0.20, 0.20, 0.22)
RESIN = (0.12, 0.12, 0.13)
GOLD = (0.85, 0.68, 0.22)
YELLOW = (0.95, 0.78, 0.10)
LED_GREEN = (0.25, 0.80, 0.25)


def box(x0, y0, z0, x1, y1, z1):
    (x0, x1), (y0, y1), (z0, z1) = sorted((x0, x1)), sorted((y0, y1)), sorted((z0, z1))
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cylinder(x, y, z0, z1, diameter):
    return Part.makeCylinder(diameter / 2, z1 - z0, V(x, y, z0))


def octagon(size, corner, z0, z1):
    """A square of the given size around the origin with its corners cut off."""
    h = size / 2
    points = [(h - corner, -h), (h, -h + corner), (h, h - corner), (h - corner, h),
              (-h + corner, h), (-h, h - corner), (-h, -h + corner), (-h + corner, -h)]
    wire = Part.makePolygon([V(x, y, z0) for x, y in points + points[:1]])
    return Part.Face(wire).extrude(V(0, 0, z1 - z0))


def fuse(shapes):
    result = shapes[0]
    for shape in shapes[1:]:
        result = result.fuse(shape)
    return result.removeSplitter()


def terminal_block():
    """Dorabo DB2ERC-3.81-9P: header for a pluggable terminal, nine poles, right angle, closed ends.

    Drawing: length N x 3.81 + 1.00, depth 9.20, height 7.00 and 7.30, pins 0.80 square, 1.20 from the
    rear face and 3.50 below the housing. The footprint's origin is pin 5.
    """
    poles, pitch = 9, 3.81
    half = (poles * pitch + 1.0) / 2
    rear, front = 1.2, 1.2 - 9.2
    housing = box(-half, front, 0, half, rear, 7.0).fuse(box(-half, rear - 4.5, 7.0, half, rear, 7.3))
    housing = housing.removeSplitter().cut(box(-half + 0.9, front - 1, 1.1, half - 0.9, front + 7.6, 6.1))
    pins = []
    for n in range(poles):
        x = (n - (poles - 1) / 2) * pitch
        pins.append(fuse([box(x - 0.4, -0.4, -3.5, x + 0.4, 0.4, 3.9),
                          box(x - 0.4, front + 1.4, 3.1, x + 0.4, 0.4, 3.9)]))
    return [(housing, GREEN)] + [(pin, TIN) for pin in pins]


def converter(length, width, height, left, row, pins):
    """An isolated DC/DC converter in a SIP housing.

    left is the distance from the housing's left end to the footprint's origin, row the distance from
    the face nearest the pins to the pin row, pins the pin positions along X. The drawings give a 0.5
    stand-off and pins of 0.50 x 0.30 that reach 4.1 below the housing.
    """
    body = box(-left, -row, 0.5, length - left, width - row, 0.5 + height)
    body = body.makeChamfer(0.25, body.Edges)
    feet = [box(x - 0.6, -row + 0.8, 0, x + 0.6, width - row - 0.8, 0.5)
            for x in (-left + 1.0, length - left - 1.0)]
    dot = cylinder(pins[0], 0, 0, 0.04, 0.9)
    dot.rotate(V(pins[0], 0, 0), V(1, 0, 0), 90)
    dot.translate(V(0, -row, 2.0))
    legs = [box(x - 0.25, -0.15, 0.5 - 4.1, x + 0.25, 0.15, 0.6) for x in pins]
    return [(body, BLACK), (dot, WHITE)] + [(foot, BLACK) for foot in feet] + [(leg, TIN) for leg in legs]


def converter_1w():
    """YLPTEC B_S-1WR3: 11.5 x 6.0 x 10.0, four pins on 2.54, the row 0.7 from the marked face.

    The footprint's origin is the middle of the pin row. The footprint has the marked face at +Y,
    which is -Y in the model.
    """
    return converter(11.5, 6.0, 10.0, 5.75, 0.7, [-3.81, -1.27, 1.27, 3.81])


def converter_2w():
    """B_S-2WR3: 19.65 x 7.00 x 10.16, pin 1 at 2.21 from the end, the row 0.9 from the face.

    Pins 1, 2, 4 and 6 of the single-output version. The footprint's origin is 6.35 right of pin 1 and
    has the face nearest the pins at -Y, which is +Y in the model.
    """
    parts = converter(19.65, 7.0, 10.16, 6.35 + 2.21, 0.9, [-6.35, -3.81, 1.27, 6.35])
    return [(shape.mirror(V(0, 0, 0), V(0, 1, 0)), colour) for shape, colour in parts]


def tactile_switch():
    """XKB TS-1187A-B-A-B: 5.1 x 5.1, 1.5 high, brass button of 2.0, terminals 6.5 across.

    Drawing: cover at 0.9, raised ring at 1.2, button at H = 1.5, terminals 0.5 wide and 0.30 thick on
    3.7 centres.
    """
    base = octagon(5.1, 0.9, 0, 0.5)
    cover = fuse([octagon(5.1, 0.9, 0.5, 0.9), octagon(3.7, 1.0, 0.9, 1.2)])
    button = cylinder(0, 0, 1.2, 1.5, 2.0)
    terminals = [box(sx * 2.2, sy * 1.85 - 0.25, 0, sx * 3.25, sy * 1.85 + 0.25, 0.3)
                 for sx in (-1, 1) for sy in (-1, 1)]
    return [(base, BLACK), (cover, NICKEL), (button, BRASS)] + [(t.removeSplitter(), TIN) for t in terminals]


def inductor():
    """Taiyo Yuden NRS5040: 4.9 x 4.9 x 4.0, wound on a drum core and coated with resin.

    The catalogue gives the outline and electrodes of about 1.5 at each end. The coil is not drawn.
    """
    core = fuse([octagon(4.9, 0.7, 0.05, 0.9), cylinder(0, 0, 0.9, 3.1, 2.6), octagon(4.9, 0.7, 3.1, 4.0)])
    resin = octagon(4.7, 0.7, 0.9, 3.1).cut(cylinder(0, 0, 0.8, 3.2, 2.6))
    electrodes = [box(sx * 2.45, -2.0, 0, sx * 0.95, 2.0, 0.05).removeSplitter() for sx in (-1, 1)]
    return [(core, FERRITE), (resin, RESIN)] + [(e, TIN) for e in electrodes]


def rj45_jack():
    """Kinghelm KH-RJ45-56-8P8C-D: shielded jack with two LEDs, latch up, 16.3 x 15.9 x 13.2.

    Drawing: the front face is 5.25 ahead of the two posts, the pins reach 3.0 below the board, and
    the yellow LED is on the left seen from the front. The footprint's origin is between the posts'
    row and the contacts, so the front face is at 11.08 and the rear at -4.82 on the footprint's Y.
    """
    front, rear = -11.08, 4.82
    opening = [box(-5.9, front - 1, 1.8, 5.9, front + 13.0, 8.4),
               box(-3.05, front - 1, 8.4, 3.05, front + 13.0, 9.9),
               box(-1.65, front - 1, 9.9, 1.65, front + 13.0, 10.5)]
    windows = [box(sx * 4.5, front - 1, 10.9, sx * 7.3, front + 2.0, 12.5) for sx in (-1, 1)]
    inside = box(-7.9, front + 0.25, 0, 7.9, rear - 0.25, 12.95)
    shield = box(-8.15, front, 0.4, 8.15, rear, 13.2).cut(box(-7.9, front + 0.25, -1, 7.9, rear - 0.25, 12.95))
    housing = inside
    for tool in opening + windows:
        shield, housing = shield.cut(tool), housing.cut(tool)
    tabs = [box(sx * 8.13 - 0.15, -2.27 - 0.6, -3.0, sx * 8.13 + 0.15, -2.27 + 0.6, 0.4) for sx in (-1, 1)]
    shield = fuse([shield] + tabs)
    posts = [cylinder(sx * 6.35, -5.83, -2.5, 0, 3.0) for sx in (-1, 1)]
    leds = [box(sx * 4.5, front + 0.1, 10.9, sx * 7.3, front + 2.0, 12.5) for sx in (-1, 1)]
    contacts = [box((n - 3.5) * 1.02 - 0.23, front + 1.0, 1.8, (n - 3.5) * 1.02 + 0.23, front + 9.0, 2.1)
                for n in range(8)]
    pins = [cylinder(3.57 - n * 1.02, -3.3 if n % 2 == 0 else -1.51, -3.0, 0, 0.46) for n in range(8)]
    led_pins = [box(x - 0.25, 3.3 - 0.25, -3.0, x + 0.25, 3.3 + 0.25, 0) for x in (-6.86, -4.57, 4.57, 6.86)]
    return ([(shield, NICKEL), (housing.removeSplitter(), BLACK), (leds[0], YELLOW), (leds[1], LED_GREEN)]
            + [(post, BLACK) for post in posts] + [(c, GOLD) for c in contacts]
            + [(pin, GOLD) for pin in pins] + [(pin, TIN) for pin in led_pins])


MODELS = {
    "KH-RJ45-56-8P8C-D": rj45_jack,
    "DB2ERC-3.81-9P": terminal_block,
    "BxxxxS-1WR3": converter_1w,
    "BxxxxS-2WR3": converter_2w,
    "TS-1187A": tactile_switch,
    "NRS5040": inductor,
}


# STEP colours. FreeCAD writes colours only with its window open, so they are added to the file here.

def vertex_key(points):
    return tuple(sorted((round(x, 3) + 0.0, round(y, 3) + 0.0, round(z, 3) + 0.0) for x, y, z in points))


def add_colours(path, parts):
    """Give every solid in the STEP file the colour of the part with the same corner points."""
    text = open(path).read()
    head, data = text.split("DATA;", 1)
    data, tail = data.rsplit("ENDSEC;", 1)
    entities = {int(n): body for n, body in re.findall(r"#(\d+)\s*=\s*(.*?);\s*\n", data, re.S)}
    refs = {n: [int(r) for r in re.findall(r"#(\d+)", body)] for n, body in entities.items()}

    def vertices(start):
        seen, stack, found = set(), [start], []
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            if entities[n].startswith("VERTEX_POINT"):
                point = entities[refs[n][0]]
                found.append(tuple(float(v) for v in re.search(r"\(([^()]*)\)\s*\)$", point)[1].split(",")))
            else:
                stack.extend(refs[n])
        return found

    colour_of = {}
    for shape, colour in parts:
        for solid in shape.Solids:
            colour_of[vertex_key((v.X, v.Y, v.Z) for v in solid.Vertexes)] = colour
    solids = [n for n, body in entities.items() if body.startswith("MANIFOLD_SOLID_BREP")]
    context = next(refs[n][-1] for n, body in entities.items()
                   if re.match(r"\w*SHAPE_REPRESENTATION\b", body) and solids[0] in refs[n])
    number = max(entities) + 1
    lines, styled = [], []
    for solid in solids:
        colour = colour_of[vertex_key(vertices(solid))]
        n = number
        number += 9
        styled.append(n)
        lines += [
            f"#{n}=STYLED_ITEM('color',(#{n + 1}),#{solid});",
            f"#{n + 1}=PRESENTATION_STYLE_ASSIGNMENT((#{n + 2},#{n + 7}));",
            f"#{n + 2}=SURFACE_STYLE_USAGE(.BOTH.,#{n + 3});",
            f"#{n + 3}=SURFACE_SIDE_STYLE('',(#{n + 4}));",
            f"#{n + 4}=SURFACE_STYLE_FILL_AREA(#{n + 5});",
            f"#{n + 5}=FILL_AREA_STYLE('',(#{n + 6}));",
            f"#{n + 6}=FILL_AREA_STYLE_COLOUR('',#{n + 8});",
            f"#{n + 7}=CURVE_STYLE('',#{number},POSITIVE_LENGTH_MEASURE(0.1),#{n + 8});",
            "#%d=COLOUR_RGB('',%.3f,%.3f,%.3f);" % (n + 8, *colour),
        ]
    lines.append(f"#{number}=DRAUGHTING_PRE_DEFINED_CURVE_FONT('continuous');")
    lines.append("#%d=MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(%s),#%d);"
                 % (number + 1, ",".join(f"#{n}" for n in styled), context))
    # no timestamp, so that a rebuild without changes gives the same file
    head = re.sub(r"(FILE_NAME\('[^']*',')[^']*'", r"\g<1>1970-01-01T00:00:00'", head)
    open(path, "w").write(head + "DATA;" + data + "\n".join(lines) + "\nENDSEC;" + tail)
    return len(solids)


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, build in MODELS.items():
        parts = build()
        for shape, _ in parts:
            if not shape.isValid() or not shape.Solids:
                raise SystemExit(f"{name}: invalid shape")
        path = os.path.join(OUT, name + ".step")
        compound = Part.makeCompound([shape for shape, _ in parts])
        compound.exportStep(path)
        count = add_colours(path, parts)
        b = compound.BoundBox
        print("%-16s %2d solids  x %.2f..%.2f  y %.2f..%.2f  z %.2f..%.2f" % (
            name, count, b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax))


main()
