"""Render the board, the closed enclosure, the exploded view and the unit with its cables plugged in, for
the README and the web page.

Needs Blender as a Python module, "pip install bpy", and a board model exported by KiCad:

    kicad-cli pcb export glb -f --subst-models --no-dnp --include-tracks --include-pads \\
        --include-zones --include-silkscreen --include-soldermask \\
        -D "VERSION=$(git log -1 --abbrev=7 --format='%h %cs' -- kicad/masterbus-to-inverter.kicad_pcb)" \\
        -o board.glb kicad/masterbus-to-inverter.kicad_pcb
    python enclosure/render_images.py board.glb docs/images

VERSION is printed on the board: here the commit that last changed the board file. Without it the board
says "VER dev".

Name pcb, enclosure, exploded or connected to render only those images, or none for all four. Add
--draft for a quick look. Coordinates are those of build_enclosure.py, in millimetres. The sensor
terminal and the two converters are also drawn here, as simplified bodies with the outer sizes from
board_envelope.json, and the inductor with the size from its datasheet, over their models in the board
export. The cables are drawn here too: plugs to the sizes of their standards, and a cable that runs down
the panel and out of the picture.
The labels on the lid are shown in black, as printed in a second colour from lid_text.stl, and the field
that marks the MasterBus ports in the teal of their cables, as printed in a third from lid_mark.stl.
The house of ESPHome's logo is shown in the logo's blue, as printed in a fourth from lid_logo.stl.
"""
import json
import math
import os
import re
import sys

import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, "build_enclosure.py")).read()
PARTS = json.load(open(os.path.join(HERE, "board_envelope.json")))


def constant(name):
    return float(re.search(rf"^{name} = ([\d.]+)", SOURCE, re.M)[1])


BOARD_W, BOARD_H, BOARD_T = 100.0, 72.0, 1.6
Z_TOP_OF_BOARD = constant("FLOOR") + constant("STANDOFF") + BOARD_T
Z_LID = Z_TOP_OF_BOARD + constant("HEADROOM") + constant("TOP")
HOLES = [(4.0, 4.0), (96.0, 4.0), (3.7, 68.3), (96.3, 68.3)]
WALL_POINTS = [(-9.5, 60.0), (109.5, 60.0), (-9.5, 10.0), (109.5, 10.0)]


# Materials

def material(name, colour, metal=0.0, rough=0.5, coat=0.0, bevel=0.0):
    """A plain material. bevel rounds the edges in the shading only."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*colour, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = rough
    shader.inputs["Coat Weight"].default_value = coat
    if bevel:
        node = nodes.new("ShaderNodeBevel")
        node.inputs["Radius"].default_value = bevel
        links.new(node.outputs[0], shader.inputs["Normal"])
    return m


def position(m):
    return m.node_tree.nodes.new("ShaderNodeNewGeometry").outputs["Position"]


def printed_plastic(name, colour):
    """Matte filament with faint 0.2 mm layer lines."""
    m = material(name, colour, rough=0.55, bevel=0.35)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    shader, bevel = nodes["Principled BSDF"], nodes["Bevel"]
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(nodes.new("ShaderNodeTexCoord").outputs["Object"], split.inputs[0])
    wave = nodes.new("ShaderNodeMath")
    wave.operation = "SINE"
    scale = nodes.new("ShaderNodeMath")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = 2 * math.pi / 0.2
    links.new(split.outputs["Z"], scale.inputs[0])
    links.new(scale.outputs[0], wave.inputs[0])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.02
    links.new(wave.outputs[0], bump.inputs["Height"])
    links.new(bevel.outputs[0], bump.inputs["Normal"])
    links.new(bump.outputs[0], shader.inputs["Normal"])
    return m


def solder_mask():
    """Clear green lacquer: tints what lies beneath it, and reflects like varnish."""
    m = bpy.data.materials.new("solder mask")
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.remove(nodes["Principled BSDF"])
    tint = nodes.new("ShaderNodeBsdfTransparent")
    tint.inputs[0].default_value = (0.1, 0.5, 0.2, 1)
    body = nodes.new("ShaderNodeBsdfDiffuse")
    body.inputs[0].default_value = (0.004, 0.075, 0.028, 1)
    gloss = nodes.new("ShaderNodeBsdfAnisotropic")
    gloss.inputs["Roughness"].default_value = 0.22
    fresnel = nodes.new("ShaderNodeFresnel")
    fresnel.inputs[0].default_value = 1.5
    inner, outer = nodes.new("ShaderNodeMixShader"), nodes.new("ShaderNodeMixShader")
    inner.inputs[0].default_value = 0.3
    links.new(tint.outputs[0], inner.inputs[1])
    links.new(body.outputs[0], inner.inputs[2])
    links.new(fresnel.outputs[0], outer.inputs[0])
    links.new(inner.outputs[0], outer.inputs[1])
    links.new(gloss.outputs[0], outer.inputs[2])
    links.new(outer.outputs[0], nodes["Material Output"].inputs[0])
    return m


def wood():
    """Oiled pine, with the grain running up the panel."""
    m = material("wood", (0.5, 0.3, 0.15), rough=0.5)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    shader = nodes["Principled BSDF"]
    where = position(m)

    def noise(scale, detail, source):
        stretch = nodes.new("ShaderNodeVectorMath")
        stretch.operation = "MULTIPLY"
        stretch.inputs[1].default_value = scale
        links.new(source, stretch.inputs[0])
        n = nodes.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = 1
        n.inputs["Detail"].default_value = detail
        links.new(stretch.outputs[0], n.inputs["Vector"])
        return n.outputs["Fac"] if "Fac" in n.outputs else n.outputs[0]

    def maths(kind, a, b):
        n = nodes.new("ShaderNodeMath")
        n.operation = kind
        links.new(a, n.inputs[0])
        if isinstance(b, (int, float)):
            n.inputs[1].default_value = b
        else:
            links.new(b, n.inputs[1])
        return n.outputs[0]

    # Growth rings are contour lines of a slow noise; fibres are a fast, strongly stretched one.
    rings = maths("PINGPONG", maths("MULTIPLY", noise((0.011, 0.0013, 0.011), 1.0, where), 42), 0.5)
    fibres = noise((2.6, 0.035, 2.6), 5, where)
    grain = maths("ADD", maths("MULTIPLY", rings, 0.75), maths("MULTIPLY", fibres, 0.75))
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.2, 0.75
    ramp.color_ramp.elements[0].color = (0.2, 0.082, 0.028, 1)
    ramp.color_ramp.elements[1].color = (0.46, 0.25, 0.105, 1)
    links.new(grain, ramp.inputs[0])
    links.new(ramp.outputs[0], shader.inputs["Base Color"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.1
    links.new(fibres, bump.inputs["Height"])
    links.new(bump.outputs[0], shader.inputs["Normal"])
    return m


class Palette:
    def __init__(self):
        self.tin = material("tin", (0.74, 0.74, 0.73), metal=1, rough=0.3)
        self.gold = material("gold", (0.85, 0.58, 0.25), metal=1, rough=0.3)
        self.copper = material("copper", (0.85, 0.6, 0.35), metal=0.0, rough=0.5)
        self.nickel = material("nickel", (0.66, 0.65, 0.62), metal=1, rough=0.32, bevel=0.2)
        self.steel = material("steel", (0.55, 0.55, 0.56), metal=1, rough=0.28, bevel=0.15)
        self.epoxy = material("epoxy", (0.016, 0.016, 0.018), rough=0.5)
        self.black = material("black plastic", (0.013, 0.013, 0.014), rough=0.42, bevel=0.15)
        self.ferrite = material("ferrite", (0.055, 0.055, 0.06), rough=0.65)
        self.ceramic = material("ceramic", (0.23, 0.13, 0.075), rough=0.45)
        self.terminal = material("terminal green", (0.015, 0.22, 0.075), rough=0.4)
        self.ink = material("silkscreen", (0.8, 0.8, 0.77), rough=0.7)
        self.laminate = material("laminate", (0.3, 0.27, 0.12), rough=0.6)
        self.mask = solder_mask()
        self.amber = material("amber lens", (0.75, 0.36, 0.02), rough=0.25)
        self.green_lens = material("green lens", (0.1, 0.42, 0.04), rough=0.25)
        self.lens = material("LED lens", (0.75, 0.74, 0.62), rough=0.3)
        self.clear = material("clear plastic", (0.86, 0.9, 0.92), rough=0.15, bevel=0.2)
        self.clear.node_tree.nodes["Principled BSDF"].inputs["Transmission Weight"].default_value = 0.85
        self.clear.node_tree.nodes["Principled BSDF"].inputs["IOR"].default_value = 1.58


# Geometry

def obj_from_active(m, bevel=0.0):
    o = bpy.context.object
    o.data.materials.append(m)
    if bevel:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments = bevel, 3
    return o


def box(u0, v0, u1, v1, z0, z1, m, bevel=0.0):
    """A box in board coordinates, v measured from the top edge, z from the top of the board."""
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object
    o.data.transform(Matrix.Diagonal((u1 - u0, v1 - v0, z1 - z0, 1)))
    o.location = ((u0 + u1) / 2, BOARD_H - (v0 + v1) / 2, Z_TOP_OF_BOARD + (z0 + z1) / 2)
    return obj_from_active(m, bevel)


def cylinder(x, y, z0, z1, r, m, sides=64, top=None, bevel=0.0):
    bpy.ops.mesh.primitive_cone_add(vertices=sides, radius1=r, radius2=r if top is None else top, depth=z1 - z0,
                                    location=(x, y, (z0 + z1) / 2))
    o = obj_from_active(m, bevel)
    if sides > 12:
        o.data.shade_smooth()
        o.data.set_sharp_from_angle(angle=math.radians(35))
    return o


def cut(target, tools):
    """Cut tools out of target. The cut faces take the tool's material."""
    for tool in tools:
        mod = target.modifiers.new("cut", "BOOLEAN")
        mod.operation, mod.object, mod.solver = "DIFFERENCE", tool, "EXACT"
        mod.material_mode = "TRANSFER"
    bpy.context.view_layer.objects.active = target
    for mod in list(target.modifiers):
        bpy.ops.object.modifier_apply(modifier=mod.name)
    for tool in tools:
        bpy.data.objects.remove(tool)
    return target


def label(text, u, v, z, size, m):
    bpy.ops.object.text_add(location=(u, BOARD_H - v, Z_TOP_OF_BOARD + z))
    o = bpy.context.object
    o.data.body, o.data.size, o.data.align_x, o.data.align_y = text, size, "CENTER", "CENTER"
    o.data.extrude = 0.01
    o.data.materials.append(m)
    return o


def simplified_parts(c):
    u0, v0, u1, v1, h = PARTS["J2"]
    u0, u1, v0, v1 = u0 + 0.25, u1 - 0.25, v0 + 0.25, v1 - 0.25
    body = box(u0, v0, u1, v1, 0, h, c.terminal)
    out, tools = [], []
    for i in range(9):
        u = (u0 + u1) / 2 + 3.81 * (i - 4)
        tools.append(cylinder(u, BOARD_H - 5.0, Z_TOP_OF_BOARD + h - 1.2, Z_TOP_OF_BOARD + h + 1, 1.55, c.terminal))
        tools.append(box(u - 1.35, v0 - 1, u + 1.35, v0 + 3, 2.0, 5.4, c.black))
        if i:
            tools.append(box(u - 2.03, v0 - 1, u - 1.78, v1 + 1, h - 0.35, h + 1, c.terminal))
        head = cylinder(u, BOARD_H - 5.0, Z_TOP_OF_BOARD + h - 1.3, Z_TOP_OF_BOARD + h - 0.5, 1.4, c.steel)
        slot = box(u - 2, 4.8, u + 2, 5.2, h - 0.95, h, c.black)
        slot.rotation_euler.z = 0.5 * math.sin(7 * i)
        out.append(cut(head, [slot]))
    out.append(cut(body, tools))
    for ref, name in (("U7", "B0505S-2WR3"), ("U10", "B0305S-1WR3")):
        u0, v0, u1, v1, h = PARTS[ref]
        out.append(box(u0 + 0.25, v0 + 0.25, u1 - 0.25, v1 - 0.25, 0.3, h, c.epoxy, 0.25))
        out.append(label(name, (u0 + u1) / 2, (v0 + v1) / 2, h + 0.01, (u1 - u0) / 8.5, c.ink))
    u0, v0, u1, v1, _ = PARTS["L1"]
    um, vm = (u0 + u1) / 2, (v0 + v1) / 2  # a moulded body of 5.4 x 5.2 x 3.0, smaller than its envelope
    out.append(box(um - 2.7, vm - 2.6, um + 2.7, vm + 2.6, 0.1, 3.0, c.ferrite, 0.4))
    return out


def rj45(o, c):
    """The model has one colour: give it a metal shell with a black plastic insert."""
    shell = list(o.data.materials).index(c.nickel)
    o.data.materials.append(c.black)
    insert = len(o.data.materials) - 1
    points = [o.matrix_world @ v.co for v in o.data.vertices]
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    turn = o.matrix_world.to_3x3().normalized()
    for face in o.data.polygons:
        if face.material_index != shell:
            continue
        p, n = o.matrix_world @ face.center, turn @ face.normal
        inside = low[0] + 0.4 < p.x < high[0] - 0.4 and p.z < high[2] - 0.4 and p.z > Z_TOP_OF_BOARD
        front = n.y < -0.9 and p.y < low[1] + 1.5
        if front or (inside and p.y < high[1] - 0.4):
            face.material_index = insert


def board(path, c):
    """The board as exported by KiCad, moved into the enclosure's coordinates."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    names = {}
    for o in new:
        top = o
        while top.parent and top.parent.parent:
            top = top.parent
        names[o] = top.name.split(".")[0]
    meshes = [o for o in new if o.type == "MESH"]

    def extent(o):
        xs, ys, _ = zip(*[o.matrix_world @ Vector(k) for k in o.bound_box])
        return (max(xs) - min(xs)) * (max(ys) - min(ys)), min(xs), max(ys)

    _, left, back = max(extent(o) for o in meshes)
    move = (Matrix.Translation((-left * 1000, BOARD_H - back * 1000, Z_TOP_OF_BOARD - BOARD_T))
            @ Matrix.Diagonal((1000, 1000, 1000, 1)))
    placed = {o: move @ o.matrix_world for o in meshes}
    for o in meshes:
        o.parent = None
        o.matrix_world = placed[o]
    for o in new:
        if o.type != "MESH":
            bpy.data.objects.remove(o)
    bpy.context.view_layer.update()
    done = {}
    for o in meshes:
        for slot in o.material_slots:
            old = slot.material
            if old and old.name not in done:
                done[old.name] = replacement(old, c)
            slot.material = done.get(old.name) if old else c.epoxy
        if names[o] in ("J1", "J5", "J6") and len(o.data.polygons) > 60 and c.nickel in list(o.data.materials):
            rj45(o, c)
        elif names[o] == "J4":
            o.data.materials.clear()
            o.data.materials.append(c.nickel)
    return meshes


def replacement(old, c):
    """A realistic material for one of the plain colours in KiCad's export."""
    shader = old.node_tree.nodes.get("Principled BSDF")
    r, g, b, _ = shader.inputs["Base Color"].default_value
    alpha = shader.inputs["Alpha"].default_value
    metal = shader.inputs["Metallic"].default_value

    def near(*rgb):
        return max(abs(x - y) for x, y in zip((r, g, b), rgb)) < 0.025

    if alpha < 0.99 or old.name.startswith("mat_31"):
        for rgb, m in (((0.08, 0.2, 0.14), c.mask), ((1, 1, 1), c.ink), ((0.42, 0.45, 0.29), c.laminate),
                       ((0.96, 0.67, 0.01), c.amber), ((0.13, 0.45, 0.02), c.green_lens)):
            if near(*rgb):
                return m
    if near(0.7, 0.61, 0.0) and metal > 0.5:
        return c.copper
    if near(0.5, 0.5, 0.5) and metal > 0.5:
        return c.tin
    for rgb, m in (((0.65, 0.64, 0.57), c.nickel if "11" in old.name else c.tin), ((0.12, 0.06, 0.04), c.ceramic),
                   ((0.65, 0.43, 0.04), c.gold), ((0.38, 0.23, 0.0), c.gold), ((0.78, 0.77, 0.63), c.lens),
                   ((0.44, 0.4, 0.32), c.ink), ((0.78, 0.78, 0.78), c.tin), ((0.38, 0.34, 0.3), c.tin),
                   ((0.59, 0.64, 0.85), c.tin), ((0.4, 0.4, 0.4), c.tin), ((0.35, 0.35, 0.35), c.nickel)):
        if near(*rgb):
            return m
    if max(r, g, b) < 0.06:
        return c.epoxy
    return material("kept " + old.name, (r, g, b), rough=0.45)


def printed(name, m):
    bpy.ops.wm.stl_import(filepath=os.path.join(HERE, name))
    o = bpy.context.object
    o.data.materials.append(m)
    o.data.shade_smooth()
    o.data.set_sharp_from_angle(angle=math.radians(25))
    if name.startswith("lid"):  # stored upside down for printing
        o.rotation_euler = (math.pi, 0, 0)
        o.location = (0, 0, Z_LID)
    return [o]


def lid(plastic, ink, mark, logo):
    """The lid, with the text, the MasterBus field and the logo's house that three more colours print into
    its recesses."""
    return (printed("lid.stl", plastic) + printed("lid_text.stl", ink) + printed("lid_mark.stl", mark)
            + printed("lid_logo.stl", logo))


def lid_screws(c, dz=0.0):
    out = []
    for u, v in HOLES:
        x, y, z = u, BOARD_H - v, Z_LID - 4.0 + dz
        out.append(cylinder(x, y, z - 25, z, 1.5, c.steel))
        head = cylinder(x, y, z, z + 3, 2.75, c.steel)
        out.append(cut(head, [cylinder(x, y, z + 1.4, z + 4, 1.44, c.epoxy, sides=6)]))
        for turn in range(48):  # a ring per thread pitch is enough at this size
            out.append(cylinder(x, y, z - 24.5 + turn * 0.5, z - 24.25 + turn * 0.5, 1.5, c.steel, 32, top=1.3))
    return out


def wall_screws(c):
    out = []
    for x, y in WALL_POINTS:
        head = cylinder(x, y, 1.8, 4.0, 2.0, c.steel, top=4.2)
        slots = [box(x - 2.2, BOARD_H - y - 0.4, x + 2.2, BOARD_H - y + 0.4, 2.6 - Z_TOP_OF_BOARD, 5 - Z_TOP_OF_BOARD, c.epoxy)
                 for _ in range(2)]
        slots[0].rotation_euler.z, slots[1].rotation_euler.z = 0.4 + x, 0.4 + x + math.pi / 2
        out += [cut(head, slots), cylinder(x, y, -10, 1.8, 2.0, c.steel)]
    return out


# Cables. Positions are board coordinates like those of box(): v from the top edge, z from the top of the board.

def along(x, v0, v1, z, r0, r1, m):
    """A round body that points out of a port: radius r0 at v0 and r1 at v1."""
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=r0, radius2=r1, depth=v1 - v0,
                                    location=(x, BOARD_H - (v0 + v1) / 2, Z_TOP_OF_BOARD + z),
                                    rotation=(math.pi / 2, 0, 0))
    o = obj_from_active(m)
    o.data.shade_smooth()
    o.data.set_sharp_from_angle(angle=math.radians(35))
    return o


def cable(points, radius, m):
    """A round cable through the points (x, v, z), bent as smoothly as a cable bends."""
    at = [Vector((x, BOARD_H - v, Z_TOP_OF_BOARD + z)) for x, v, z in points]
    data = bpy.data.curves.new("cable", "CURVE")
    data.dimensions, data.bevel_depth, data.bevel_resolution, data.resolution_u = "3D", radius, 8, 32
    data.use_fill_caps = True
    spline = data.splines.new("BEZIER")
    spline.bezier_points.add(len(at) - 1)
    for i, point in enumerate(spline.bezier_points):
        tangent = (at[min(i + 1, len(at) - 1)] - at[max(i - 1, 0)]) / 6
        point.handle_left_type = point.handle_right_type = "FREE"
        point.co, point.handle_left, point.handle_right = at[i], at[i] - tangent, at[i] + tangent
    data.materials.append(m)
    o = bpy.data.objects.new("cable", data)
    bpy.context.collection.objects.link(o)
    return o


def hanging(x, v, z, radius, drift):
    """The way of a cable from the end of its plug: straight out, then down to the panel and along it."""
    panel = radius - Z_TOP_OF_BOARD
    return [(x, v - 1, z), (x, v + 14, z), (x + 0.15 * drift, v + 40, z + 0.75 * (panel - z) * 0.25),
            (x + 0.5 * drift, v + 75, z + 0.7 * (panel - z)), (x + 0.85 * drift, v + 110, panel + 0.6),
            (x + drift, v + 150, panel), (x + 1.2 * drift, v + 260, panel), (x + 1.3 * drift, v + 520, panel)]


def patch_cable(c, ref, sheath, drift):
    """An RJ45 plug with a boot in the jack ref, latch up, on a 5.5 mm cable."""
    u0, _, u1, face, _ = PARTS[ref]
    x = (u0 + u1) / 2
    return [box(x - 5.8, face - 13.0, x + 5.8, face + 8.5, 1.9, 8.3, c.clear, 0.3),
            box(x - 1.6, face - 6.0, x + 1.6, face + 6.0, 8.3, 10.2, c.clear, 0.2),
            box(x - 6.5, face + 4.5, x + 6.5, face + 11.5, 1.3, 8.9, sheath, 0.8),
            box(x - 3.2, face + 4.5, x + 3.2, face + 12.5, 8.2, 10.8, sheath, 0.8),
            along(x, face + 11.0, face + 25.0, 5.1, 3.9, 3.05, sheath),
            cable(hanging(x, face + 25.0, 5.1, 2.75, drift), 2.75, sheath)]


def usb_cable(c, sheath, drift):
    """A USB-C plug in J4: an 8.34 x 2.56 shell, a 12.2 x 6.4 grip, and a 3.8 mm cable."""
    u0, _, u1, face, h = PARTS["J4"]
    x, z = (u0 + u1) / 2, h / 2
    return [box(x - 4.17, face - 5.5, x + 4.17, face + 1.2, z - 1.28, z + 1.28, c.nickel, 1.1),
            box(x - 6.1, face + 0.7, x + 6.1, face + 21.0, z - 3.2, z + 3.2, sheath, 1.6),
            along(x, face + 20.5, face + 33.0, z, 2.9, 2.2, sheath),
            cable(hanging(x, face + 33.0, z, 1.9, drift), 1.9, sheath)]


def lift(objects, dz):
    for o in objects:
        o.location.z += dz
    return objects


# Camera and light

def bounds(objects):
    bpy.context.view_layer.update()
    points = [o.matrix_world @ Vector(k) for o in objects for k in o.bound_box]
    return [min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]


def softbox(centre, direction, up, right, azimuth, elevation, distance, size, power, mirrored=True):
    """A square light, placed relative to the camera's view. mirrored: glossy surfaces reflect it."""
    a, e = math.radians(azimuth), math.radians(elevation)
    way = direction * math.cos(e) * math.cos(a) + right * math.cos(e) * math.sin(a) + up * math.sin(e)
    data = bpy.data.lights.new("softbox", "AREA")
    data.size, data.energy = size, power
    o = bpy.data.objects.new("softbox", data)
    bpy.context.collection.objects.link(o)
    o.location = centre + way * distance
    o.visible_glossy = mirrored
    o.rotation_euler = way.to_track_quat("Z", "Y").to_euler()


def shoot(path, size, frame, direction, up, zoom, draft, exposure=0.0):
    scene = bpy.context.scene
    low, high = Vector(frame[0]), Vector(frame[1])
    centre, direction, up = (low + high) / 2, Vector(direction).normalized(), Vector(up)
    right = up.cross(direction).normalized()
    up = direction.cross(right)
    data = bpy.data.cameras.new("camera")
    camera = bpy.data.objects.new("camera", data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    distance = (high - low).length / 2 / math.sin(math.radians(9))
    camera.matrix_world = Matrix.Translation(centre + direction * distance) @ Matrix((right, up, direction)).transposed().to_4x4()
    data.sensor_fit = "VERTICAL"
    data.angle = math.radians(18 / zoom)
    data.clip_end = 5000
    softbox(centre, direction, up, right, -62, 34, 420, 200, 3.6e6)
    softbox(centre, direction, up, right, 70, 15, 460, 300, 0.7e6)
    softbox(centre, direction, up, right, 170, 60, 420, 220, 1.1e6, mirrored=False)
    world = scene.world or bpy.data.worlds.new("world")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.86, 0.92, 1.0, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.4

    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = kind
        except TypeError:
            continue
        prefs.get_devices()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            break
    scene.cycles.samples = 48 if draft else 160
    scene.cycles.use_denoising = True
    scene.cycles.transparent_max_bounces = 24
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = exposure
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 60 if draft else 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.quality = 90
    scene.render.filepath = os.path.abspath(path)
    bpy.ops.render.render(write_still=True)


def table(z, m):
    bpy.ops.mesh.primitive_plane_add(size=6000, location=(50, 36, z))
    return obj_from_active(m)


def main():
    draft = "--draft" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--draft"]
    glb, out = args[0], args[1]
    os.makedirs(out, exist_ok=True)
    for name in args[2:] or ["pcb", "enclosure", "exploded", "connected"]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        c = Palette()
        paper = material("paper", (0.62, 0.64, 0.66), rough=0.9)
        base_plastic = printed_plastic("base", (0.035, 0.04, 0.046))
        lid_plastic = printed_plastic("lid", (0.56, 0.56, 0.54))
        # Plain, without the rounded edges of the printed parts, which would light up strokes this thin,
        # and matte, so the lamps do not turn a black label grey where the flat lid mirrors them.
        text_plastic = material("lid text", (0.006, 0.006, 0.007), rough=0.95)
        text_plastic.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.08
        # Mastervolt sells the MasterBus cable as green. In the product photo its sheath is a teal with
        # hue 178: about #088383 on average and #0BA8A2 where it is lit. The values here are linear and
        # darker than the lit colour, and the gloss is low, because the view transform pales bright
        # saturated colours. The field on the lid has the same colour and is plain and matte like the text.
        teal_rgb = (0.002, 0.27, 0.25)
        mark_plastic = material("lid mark", teal_rgb, rough=0.9)
        mark_plastic.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.15
        # The house in ESPHome's logo is #18BCF2 in its file. Linear, and darker than that for the same
        # reason as the teal.
        logo_plastic = material("lid logo", (0.0, 0.27, 0.5), rough=0.9)
        logo_plastic.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.15
        pcb = board(glb, c) + simplified_parts(c)
        if name == "pcb":
            frame = bounds(pcb)
            table(frame[0][2], paper)
            shoot(f"{out}/pcb.jpg", (1600, 1100), frame, (0.2, -0.75, 1.0), (0, 1, 0), 1.4, draft)
        elif name == "enclosure":
            printed("base.stl", base_plastic)
            lid(lid_plastic, text_plastic, mark_plastic, logo_plastic)
            lid_screws(c)
            wall_screws(c)
            table(-0.02, wood())
            shoot(f"{out}/enclosure.jpg", (1600, 1200), ((-34, -28, -12), (134, 116, Z_LID)), (0.35, -0.75, 1.1), (0, 1, 0),
                  1.35, draft)
        elif name == "connected":
            printed("base.stl", base_plastic)
            lid(lid_plastic, text_plastic, mark_plastic, logo_plastic)
            lid_screws(c)
            wall_screws(c)
            table(-0.02, wood())
            teal = material("teal sheath", teal_rgb, rough=0.5)
            teal.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.25
            grey = material("grey sheath", (0.2, 0.205, 0.21), rough=0.45)
            black = material("black sheath", (0.012, 0.012, 0.014), rough=0.4, bevel=0.3)
            usb_cable(c, black, -10)
            patch_cable(c, "J1", teal, -7)  # MasterBus
            patch_cable(c, "J6", teal, 5)  # MasterBus
            patch_cable(c, "J5", grey, 12)  # inverter
            shoot(f"{out}/connected.jpg", (1600, 1500), ((-34, -112, -12), (134, 112, Z_LID)), (0.35, -0.75, 1.1),
                  (0, 1, 0), 1.3, draft)
        else:
            shown = printed("base.stl", base_plastic) + lift(pcb, 38) + lift(lid(lid_plastic, text_plastic, mark_plastic, logo_plastic), 78)
            shown += lid_screws(c, 118)
            frame = bounds(shown)
            table(-0.02, paper)
            shoot(f"{out}/exploded.jpg", (1400, 1700), frame, (0.7, -1.25, 0.62), (0, 0, 1), 1.1, draft)


main()
