"""Build the enclosure for the bridge board. It is screwed to a wooden panel.

Run with FreeCAD's command line interpreter:

    freecadcmd enclosure/build_enclosure.py

Model axes: X along the board's long edge, Y up the wall, Z out of the wall. The board's connector
edge points down. All dimensions are millimetres.

The antenna sits at the top edge, in a notch in the board. The enclosure keeps about 15 mm of air
around it: a bay above the board, and depth in front of and behind it. The wall screws sit at the
sides, away from it.

The labels on the lid are recesses. A third part, the lid text, fills them exactly, so a printer with
several colours prints the labels in a second colour in the same job as the lid. A fourth part, the
lid mark, is a field in a third colour around the name of the two MasterBus ports, with a tab that
ends above each of them. The lid also carries ESPHome's logo with its name: the name is part of the lid
text, and the house is a fifth part, the lid logo, so it can be printed in the logo's own blue. None of
them has clearance, and none is meant to be printed on its own.
"""
import json
import math
import os
import re
from xml.etree import ElementTree

import FreeCAD as App
import Mesh
import MeshPart
import Part

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.path.expanduser(
    "~/Projects/mb-growatt-bridge-hw/enclosure")
V = App.Vector

# Board
BOARD_W, BOARD_H, BOARD_T = 100.0, 72.0, 1.6
HOLES = [(4.0, 4.0), (96.0, 4.0), (3.7, 68.3), (96.3, 68.3)]  # board coordinates, v measured from the top
NOTCH = (8.0, 54.0, 6.0)  # antenna notch in the top edge: from u, to u, depth
ANTENNA = (21.0, 39.0, 0.1, 6.1)  # u0, u1, v0, v1 on the module
LEDS = [("PWR", 44.0, 13.0), ("STAT", 48.0, 13.0), ("MB", 52.0, 13.0), ("INV", 56.0, 13.0)]

RJ45_X = (35.0, 56.0, 84.0)  # MasterBus, MasterBus, inverter
USB_X, USB_HALF = 13.5, 6.8

# Enclosure
CLEARANCE = 0.6
WALL = 2.4
FLOOR = 3.0
STANDOFF = 10.4  # puts the antenna 15 mm in front of the panel
TOP = 2.4
HEADROOM = 16.0  # board top to the inside of the lid: 15 mm in front of the antenna
BAY_H = 15.0  # air above the board, over the antenna
BAY_RIGHT = 53.4  # outer face; the sensor plug starts at 53.7
TONGUE = 1.2
TONGUE_H = 1.5
FIT = 0.25  # per side, between the base's tongue and the lid: a printed lid that comes off again
RIM_GAP = 0.25  # the lid stops this far above the base's rim, so its posts meet the board first
CORNER = 3.0
LABEL_DEPTH = 0.6  # three layers of 0.2 mm
LABEL_SIZE = 3.5
LED_BLOCK_WALL = 1.0  # around the four light channels, which are one block
RJ45_HALF = 8.6  # half the width of a jack's opening
SENSOR_X = (53.7, 90.3)  # the opening for the sensor plug
MARK_Y = (1.5, 8.5)  # the field around the name of the MasterBus ports
MARK_EDGE = 0.8  # lid left between a tab and the lid's edge: two lines
MARK_CORNER = 1.0
# ESPHome's logo with its name, unchanged from esphome.io/images/logo-text.svg. It is a trademark of the
# Open Home Foundation.
LOGO_FILE = "esphome-logo.svg"
LOGO_W = 60.0  # the lines inside the house are 12 of the logo's 1194 units wide: 0.6 mm at this width
LOGO_XY = (50.0, 26.0)  # its centre: mid lid, between the MasterBus field and the names of the lights

# Fasteners
LID_SCREW_CLEAR = 3.4
LID_SCREW_HEAD = 6.2  # M3 socket head, 5.5 mm, in a printed hole
LID_SCREW_SEAT = 4.0
SEAT_SKIN = 0.2  # one layer left across the screw hole under the head, so the seat prints on a closed layer
POST_D = 6.4
BOSS_D = 8.0  # around the screw head
POST_H = 13.8  # the posts stay narrow beside the connectors: the inverter jack is 0.95 mm from its post
PILOT = 2.5
WALL_SCREW = 4.5
WALL_HEAD = 9.0
EAR_T = 4.0
EAR_R = 7.0
WALL_POINTS = [(-9.5, 60.0), (109.5, 60.0), (-9.5, 10.0), (109.5, 10.0)]

Z_PCB_BOTTOM = FLOOR + STANDOFF
Z_PCB_TOP = Z_PCB_BOTTOM + BOARD_T
Z_SPLIT = Z_PCB_TOP - TONGUE_H
Z_INNER_TOP = Z_PCB_TOP + HEADROOM
Z_TOP = Z_INNER_TOP + TOP
X0, Y0 = -(CLEARANCE + WALL), -(CLEARANCE + WALL)
X1, Y1 = BOARD_W + CLEARANCE + WALL, BOARD_H + CLEARANCE + WALL
Y_BAY = BOARD_H + BAY_H + WALL


def board_xy(u, v):
    return u, BOARD_H - v


def block(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cylinder(x, y, z0, z1, d):
    return Part.makeCylinder(d / 2, z1 - z0, V(x, y, z0))


def rounded(inset, z0, z1):
    """The outline with the antenna bay, moved inwards by inset. The inner corner stays sharp."""
    right, step, bay = X1 - inset, Y1 - inset, BAY_RIGHT - inset
    left, low, high = X0 + inset, Y0 + inset, Y_BAY - inset
    points = [(left, low), (right, low), (right, step), (bay, step), (bay, high), (left, high)]
    wire = Part.makePolygon([V(x, y, z0) for x, y in points + points[:1]])
    shape = Part.Face(wire).extrude(V(0, 0, z1 - z0))
    edges = []
    for e in shape.Edges:
        p, q = e.Vertexes[0].Point, e.Vertexes[1].Point
        upright = abs(p.z - q.z) > 1e-6
        if upright and not (abs(p.x - bay) < 1e-6 and abs(p.y - step) < 1e-6):
            edges.append(e)
    return shape.makeFillet(max(0.4, CORNER - inset), edges)


def union(shapes):
    result = shapes[0]
    for s in shapes[1:]:
        result = result.fuse(s)
    return result.removeSplitter()


def cut_all(shape, tools):
    for tool in tools:
        shape = shape.cut(tool)
    return shape.removeSplitter()


def text_solid(text, x, y, z, size, depth, upright=False):
    """Text centred on x, y. Upright text reads from the bottom up and ends at y."""
    font = "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"
    glyphs = Part.makeWireString(text, os.path.dirname(font) + "/", os.path.basename(font), size, 0.0)
    faces = []
    for wires in glyphs:
        if wires:
            faces.append(Part.makeFace(wires, "Part::FaceMakerBullseye"))
    compound = Part.makeCompound(faces)
    if upright:
        compound.rotate(V(0, 0, 0), V(0, 0, 1), 90)
    box = compound.BoundBox
    compound.translate(V(x - box.Center.x, y - (box.YMax if upright else box.Center.y), z))
    return compound.extrude(V(0, 0, depth))


def svg_face(d, scale, height):
    """The face of one SVG path of absolute M, L, H, V, C and Z commands, in millimetres with y up."""
    tokens = re.findall(r"[A-Za-z]|-?\d*\.?\d+", d)
    arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Z": 0}

    def point(x, y):
        return V(x * scale, (height - y) * scale, 0)

    wires, edges, here, start, i = [], [], None, None, 0
    while i < len(tokens):
        command = tokens[i]
        assert command in arity, "SVG command %s is not handled" % command
        i += 1
        while True:
            n = [float(t) for t in tokens[i:i + arity[command]]]
            assert len(n) == arity[command], command
            i += len(n)
            if command == "M":
                assert not edges, "a path part that is not closed"
                here = start = (n[0], n[1])
                command = "L"  # further pairs after a move are lines
            elif command == "Z":
                if here != start:
                    edges.append(Part.LineSegment(point(*here), point(*start)).toShape())
                wire = Part.Wire(edges)
                assert wire.isClosed()
                wires.append(wire)
                edges, here = [], start
            elif command == "C":
                curve = Part.BezierCurve()
                curve.setPoles([point(*here), point(n[0], n[1]), point(n[2], n[3]), point(n[4], n[5])])
                edges.append(curve.toShape())
                here = (n[4], n[5])
            else:
                to = {"L": (n[0], n[1]) if command == "L" else None, "H": (n[0], here[1]) if command == "H" else None,
                      "V": (here[0], n[0]) if command == "V" else None}[command]
                if to != here:
                    edges.append(Part.LineSegment(point(*here), point(*to)).toShape())
                here = to
            if command == "Z" or i >= len(tokens) or tokens[i] in arity:
                break
    assert not edges, "a path part that is not closed"
    return Part.makeFace(wires, "Part::FaceMakerBullseye")


def logo_solids(z, depth):
    """ESPHome's logo from its file, centred on LOGO_XY: the house, and the letters of the name."""
    root = ElementTree.parse(os.path.join(HERE, LOGO_FILE)).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    x0, y0, width, height = (float(v) for v in root.get("viewBox").split())
    assert (x0, y0) == (0, 0)
    scale = LOGO_W / width
    groups = {g.get("class"): g.findall(ns + "path") for g in root.findall(ns + "g")}
    assert sorted(groups) == ["casita", "text"] and len(groups["text"]) == 7, "the logo file has changed"
    house, sign = groups["casita"]
    # The sign inside the house is drawn in white over it, so on the lid it is the lid's own plastic.
    assert house.get("fill") is None and sign.get("fill") == "#FFF", "the logo file has changed"
    faces = [svg_face(house.get("d"), scale, height).cut(svg_face(sign.get("d"), scale, height))]
    faces += [svg_face(path.get("d"), scale, height) for path in groups["text"]]
    solids = []
    for face in faces:
        face.translate(V(LOGO_XY[0] - LOGO_W / 2, LOGO_XY[1] - height * scale / 2, z))
        solids.append(face.extrude(V(0, 0, depth)))
    return solids[0], solids[1:]


def ear(x, y):
    towards = X0 + 1.0 if x < 0 else X1 - 1.0
    tab = block(min(x, towards), y - EAR_R, 0, max(x, towards), y + EAR_R, EAR_T)
    return tab.fuse(cylinder(x, y, 0, EAR_T, EAR_R * 2)).removeSplitter()


def ear_hole(x, y):
    shaft = cylinder(x, y, -1, EAR_T + 1, WALL_SCREW)
    sink_h = (WALL_HEAD - WALL_SCREW) / 2
    sink = Part.makeCone(WALL_SCREW / 2, WALL_HEAD / 2, sink_h, V(x, y, EAR_T - sink_h))
    return shaft.fuse(sink)


def build_base():
    shell = rounded(0, 0, Z_SPLIT).fuse(rounded(TONGUE, Z_SPLIT, Z_PCB_TOP)).removeSplitter()
    cavity = rounded(WALL, FLOOR, Z_PCB_TOP + 1)
    base = shell.cut(cavity)
    posts = [cylinder(*board_xy(u, v), FLOOR - 0.2, Z_PCB_BOTTOM, 6.4) for u, v in HOLES]
    ears = [ear(x, y) for x, y in WALL_POINTS]
    base = union([base] + posts + ears)
    tools = [cylinder(*board_xy(u, v), 1.0, Z_PCB_BOTTOM + 1, PILOT) for u, v in HOLES]
    tools += [ear_hole(x, y) for x, y in WALL_POINTS]
    # The USB-C plug's housing reaches below the board's top face, so the rim is lowered there.
    tools.append(block(USB_X - USB_HALF, Y0 - 1, Z_PCB_TOP - 2.2, USB_X + USB_HALF, -CLEARANCE + 0.3, Z_PCB_TOP + 2))
    # The sensor plug hangs over the board's edge at the height of its top face. No drawing gives how far it
    # reaches down, so the tongue is taken away across its opening.
    tools.append(block(SENSOR_X[0], BOARD_H + CLEARANCE - 0.3, Z_SPLIT, SENSOR_X[1], Y1 + 1, Z_PCB_TOP + 2))
    return cut_all(base, tools)


def mark_outline(z0, z1):
    """The field on the lid that marks the MasterBus ports: a band around their name and a tab above each."""
    left, right = RJ45_X[0] - RJ45_HALF, RJ45_X[1] + RJ45_HALF
    shapes = [block(left, MARK_Y[0], z0, right, MARK_Y[1], z1)]
    for x in RJ45_X[:2]:
        shapes.append(block(x - RJ45_HALF, Y0 + MARK_EDGE, z0, x + RJ45_HALF, MARK_Y[0] + 1, z1))
    shape = union(shapes)
    upright = [e for e in shape.Edges if abs(e.Vertexes[0].Point.z - e.Vertexes[-1].Point.z) > 1e-6]
    return shape.makeFillet(MARK_CORNER, upright)


def build_lid():
    shell = rounded(0, Z_SPLIT + RIM_GAP, Z_TOP)
    lid = shell.cut(rounded(TONGUE - FIT, Z_SPLIT - 1, Z_PCB_TOP + 0.2)).cut(rounded(WALL, Z_PCB_TOP, Z_INNER_TOP))

    adds = []
    for u, v in HOLES:
        x, y = board_xy(u, v)
        adds.append(cylinder(x, y, Z_PCB_TOP, Z_PCB_TOP + POST_H, POST_D))
        adds.append(cylinder(x, y, Z_PCB_TOP + POST_H, Z_INNER_TOP + 0.5, BOSS_D))
    # One block for the four light channels: tubes of their own would have walls of a single line.
    half = 2.5 / 2 + LED_BLOCK_WALL
    led_x, led_y = [u for _, u, _ in LEDS], BOARD_H - LEDS[0][2]
    adds.append(block(min(led_x) - half, led_y - half, Z_PCB_TOP + 1.6, max(led_x) + half, led_y + half,
                      Z_INNER_TOP + 0.5))
    lid = union([lid] + adds)

    tools = []
    for u, v in HOLES:
        x, y = board_xy(u, v)
        tools.append(cylinder(x, y, Z_PCB_TOP - 1, Z_TOP - LID_SCREW_SEAT - SEAT_SKIN, LID_SCREW_CLEAR))
        tools.append(cylinder(x, y, Z_TOP - LID_SCREW_SEAT, Z_TOP + 1, LID_SCREW_HEAD))
    for _, u, v in LEDS:
        x, y = board_xy(u, v)
        tools.append(cylinder(x, y, Z_PCB_TOP, Z_INNER_TOP + 0.01, 2.5))
        tools.append(cylinder(x, y, Z_INNER_TOP - 0.01, Z_TOP + 1, 1.8))

    low = Z_SPLIT - 1
    openings = [(x, RJ45_HALF, Z_PCB_TOP + 13.6) for x in RJ45_X] + [(USB_X, USB_HALF, Z_PCB_TOP + 5.6)]
    for x_mid, half, z_top in openings:
        tools.append(block(x_mid - half, Y0 - 1, low, x_mid + half, -CLEARANCE + 0.3, z_top))
    tools.append(block(SENSOR_X[0], BOARD_H + CLEARANCE - 0.3, low, SENSOR_X[1], Y1 + 1, Z_PCB_TOP + 12.0))
    for y in range(20, 53, 8):
        for x0, x1 in ((X0 - 1, -CLEARANCE + 0.3), (BOARD_W + CLEARANCE - 0.3, X1 + 1)):
            tools.append(block(x0, y, Z_PCB_TOP + 4.0, x1, y + 1.6, Z_PCB_TOP + 12.0))

    label_z = Z_TOP - LABEL_DEPTH
    labels = []
    for text, x, y, size in (("USB", USB_X, 5.0, LABEL_SIZE), ("MASTERBUS", 45.5, 5.0, LABEL_SIZE),
                             ("INVERTER", 80.0, 5.0, 3.4), ("SENSORS", 72.0, 67.0, LABEL_SIZE)):
        labels.append(text_solid(text, x, y, label_z, size, 1.0))
    # The lights are 4 mm apart, so their names stand upright under them, in the size of the other labels.
    for text, u, v in LEDS:
        x, y = board_xy(u, v)
        labels.append(text_solid(text, x, y - 3.0, label_z, LABEL_SIZE, 1.0, upright=True))
    house, name = logo_solids(label_z, 1.0)
    # The lid text is what the labels and the logo's name take out of the lid, so it fills the recesses and
    # ends flush. The lid mark is its field less the letters that stand in it, and the lid logo is the house.
    plain = cut_all(lid, tools)

    def inlay(shapes):
        return Part.makeCompound([solid for shape in shapes for solid in plain.common(shape).Solids])

    field = mark_outline(label_z, Z_TOP + 1)
    return {"plain": plain, "lid": cut_all(lid, tools + labels + name + [field, house]),
            "lid_text": inlay(labels + name),
            "lid_mark": Part.makeCompound(cut_all(plain.common(field), labels).Solids),
            "lid_logo": inlay([house]), "labels": inlay(labels), "logo_name": inlay(name)}


def envelopes():
    data = json.load(open(os.path.join(HERE, "board_envelope.json")))
    out = {}
    for ref, (u0, v0, u1, v1, height) in data.items():
        out[ref] = block(u0, BOARD_H - v1, Z_PCB_TOP, u1, BOARD_H - v0, Z_PCB_TOP + height)
    return out


def export_mesh(shape, path):
    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.1, AngularDeflection=math.radians(20), Relative=False)
    mesh.write(path)
    return mesh


def main():
    base = build_base()
    lid_parts = build_lid()
    lid, lid_text, lid_mark, lid_logo, plain_lid = (
        lid_parts[k] for k in ("lid", "lid_text", "lid_mark", "lid_logo", "plain"))
    pcb = block(0, 0, Z_PCB_BOTTOM, BOARD_W, BOARD_H, Z_PCB_TOP)
    for u, v in HOLES:
        pcb = pcb.cut(cylinder(*board_xy(u, v), Z_PCB_BOTTOM - 1, Z_PCB_TOP + 1, 3.2))
    pcb = pcb.cut(block(NOTCH[0], BOARD_H - NOTCH[2], Z_PCB_BOTTOM - 1, NOTCH[1], BOARD_H + 1, Z_PCB_TOP + 1))
    parts = envelopes()

    report = {"base_valid": base.isValid(), "lid_valid": lid.isValid(), "base_solids": len(base.Solids),
              "lid_solids": len(lid.Solids), "base_cm3": round(base.Volume / 1000, 1), "lid_cm3": round(lid.Volume / 1000, 1),
              "outer_mm": [round(X1 - X0, 1), round(Y_BAY - Y0, 1), round(Z_TOP, 1)],
              "wall_points_mm": WALL_POINTS, "base_lid_overlap_mm3": round(base.common(lid).Volume, 3),
              "pcb_base_overlap_mm3": round(pcb.common(base).Volume, 3), "pcb_lid_overlap_mm3": round(pcb.common(lid).Volume, 3)}
    u0, u1, v0, v1 = ANTENNA
    antenna = block(u0, BOARD_H - v1, Z_PCB_TOP, u1, BOARD_H - v0, Z_PCB_TOP + 0.8)
    report["antenna_clearance_mm"] = {
        "above": round(Y_BAY - WALL - antenna.BoundBox.YMax, 1),
        "right_wall_of_bay": round(BAY_RIGHT - WALL - antenna.BoundBox.XMax, 1),
        "in_front": round(Z_INNER_TOP - antenna.BoundBox.ZMax, 1),
        "nearest_light_tube": round(antenna.distToShape(lid)[0], 1),
        "panel": round(antenna.BoundBox.ZMin, 1),
        "nearest_wall_screw": round(min(antenna.distToShape(cylinder(x, y, 0, EAR_T, WALL_HEAD))[0] for x, y in WALL_POINTS), 1),
        "nearest_lid_screw": round(min(antenna.distToShape(cylinder(*board_xy(u, v), 0, Z_TOP, 3.0))[0] for u, v in HOLES), 1)}
    hits = {}
    connector_refs = {"J1", "J2", "J4", "J5", "J6"}
    for ref, solid in parts.items():
        for name, body in (("base", base), ("lid", lid)):
            volume = solid.common(body).Volume
            if volume > 0.001:
                hits[f"{ref}/{name}"] = round(volume, 2)
    report["part_overlaps_mm3"] = hits
    report["lid_text"] = {
        "valid": lid_text.isValid(), "solids": len(lid_text.Solids), "mm3": round(lid_text.Volume, 1),
        "overlap_with_lid_mm3": round(lid_text.common(lid).Volume, 3),
        "recess_left_unfilled_mm3": round(
            plain_lid.Volume - lid.Volume - lid_text.Volume - lid_mark.Volume - lid_logo.Volume, 3) + 0.0,
        "depth_mm": round(lid_text.BoundBox.ZLength, 3), "below_lid_top_mm": round(Z_TOP - lid_text.BoundBox.ZMax, 3) + 0.0}
    box = lid_mark.BoundBox
    report["lid_mark"] = {
        "valid": lid_mark.isValid(), "solids": len(lid_mark.Solids), "mm3": round(lid_mark.Volume, 1),
        "overlap_with_lid_mm3": round(lid_mark.common(lid).Volume, 3),
        "overlap_with_lid_text_mm3": round(lid_mark.common(lid_text).Volume, 3),
        "x_mm": [round(box.XMin, 2), round(box.XMax, 2)], "y_mm": [round(box.YMin, 2), round(box.YMax, 2)],
        "depth_mm": round(box.ZLength, 3), "below_lid_top_mm": round(Z_TOP - box.ZMax, 3) + 0.0}
    whole = Part.makeCompound([lid_logo, lid_parts["logo_name"]])
    box, house_box = whole.BoundBox, lid_logo.BoundBox
    seats = Part.makeCompound([cylinder(*board_xy(u, v), Z_TOP - 1, Z_TOP, LID_SCREW_HEAD) for u, v in HOLES]
                              + [cylinder(*board_xy(u, v), Z_TOP - 1, Z_TOP, 1.8) for _, u, v in LEDS])
    report["lid_logo"] = {
        "valid": lid_logo.isValid(), "solids": len(lid_logo.Solids), "mm3": round(lid_logo.Volume, 1),
        "overlap_with_lid_mm3": round(lid_logo.common(lid).Volume, 3),
        "overlap_with_lid_text_mm3": round(lid_logo.common(lid_text).Volume, 3),
        "overlap_with_lid_mark_mm3": round(lid_logo.common(lid_mark).Volume, 3),
        "house_x_mm": [round(house_box.XMin, 2), round(house_box.XMax, 2)],
        "house_y_mm": [round(house_box.YMin, 2), round(house_box.YMax, 2)],
        "with_name_x_mm": [round(box.XMin, 2), round(box.XMax, 2)],
        "with_name_y_mm": [round(box.YMin, 2), round(box.YMax, 2)],
        "name_solids": len(lid_parts["logo_name"].Solids),
        "line_in_house_mm": round(12 * LOGO_W / 1194, 2),
        "to_nearest_label_mm": round(whole.distToShape(lid_parts["labels"])[0], 2),
        "to_masterbus_field_mm": round(whole.distToShape(lid_mark)[0], 2),
        "to_nearest_screw_or_light_mm": round(whole.distToShape(seats)[0], 2),
        "depth_mm": round(house_box.ZLength, 3), "below_lid_top_mm": round(Z_TOP - house_box.ZMax, 3) + 0.0}
    wall = base.common(block(SENSOR_X[0] + 0.5, BOARD_H, 0, SENSOR_X[1] - 0.5, Y1, Z_TOP))
    report["base_below_board_top_at_sensor_opening_mm"] = round(Z_PCB_TOP - wall.BoundBox.ZMax, 3)
    report["connectors_checked"] = sorted(connector_refs & set(parts))

    doc = App.newDocument("mb_growatt_enclosure")
    for name, shape in (("Base", base), ("Lid", lid), ("LidText", lid_text), ("LidMark", lid_mark),
                        ("LidLogo", lid_logo), ("BoardPreview", pcb)):
        doc.addObject("Part::Feature", name).Shape = shape
    doc.addObject("Part::Feature", "ComponentEnvelopes").Shape = Part.makeCompound(list(parts.values()))
    doc.recompute()
    doc.saveAs(os.path.join(HERE, "masterbus-to-inverter-enclosure.FCStd"))
    base.exportStep(os.path.join(HERE, "base.step"))
    lid.exportStep(os.path.join(HERE, "lid.step"))
    lid_text.exportStep(os.path.join(HERE, "lid_text.step"))
    lid_mark.exportStep(os.path.join(HERE, "lid_mark.step"))
    lid_logo.exportStep(os.path.join(HERE, "lid_logo.step"))
    meshes = {}
    meshes["base"] = export_mesh(base, os.path.join(HERE, "base.stl"))
    printed_lid = lid.copy()
    printed_lid.rotate(V(0, 0, 0), V(1, 0, 0), 180)
    drop = -printed_lid.BoundBox.ZMin
    printed_lid.translate(V(0, 0, drop))
    meshes["lid"] = export_mesh(printed_lid, os.path.join(HERE, "lid.stl"))
    # Turned and moved exactly like the lid, so a slicer that loads all four as one object keeps them together.
    for name, shape in (("lid_text", lid_text), ("lid_mark", lid_mark), ("lid_logo", lid_logo)):
        printed = shape.copy()
        printed.rotate(V(0, 0, 0), V(1, 0, 0), 180)
        printed.translate(V(0, 0, drop))
        meshes[name] = export_mesh(printed, os.path.join(HERE, name + ".stl"))
        report[name]["on_the_print_bed_mm"] = [round(printed.BoundBox.ZMin, 3), round(printed.BoundBox.ZMax, 3)]
    for name, mesh in meshes.items():
        report[f"{name}_mesh"] = dict(facets=mesh.CountFacets, solid=mesh.isSolid(), non_manifold=mesh.hasNonManifolds(),
                                      self_intersections=mesh.hasSelfIntersections())
    with open(os.path.join(HERE, "enclosure_report.json"), "w") as stream:
        json.dump(report, stream, indent=1)


main()
