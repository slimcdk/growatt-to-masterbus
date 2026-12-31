"""Render the board, the closed enclosure and the exploded view for the README and the web page.

Needs the packages vtk and numpy, and a coloured board model exported by KiCad:

    kicad-cli pcb export glb -f --subst-models --no-dnp --include-tracks --include-pads \\
        --include-zones --include-silkscreen --include-soldermask -o board.glb \\
        kicad/mb-growatt-bridge.kicad_pcb
    python enclosure/render_images.py board.glb docs/images

Add pcb, enclosure or exploded to render only that image. Coordinates are those of
build_enclosure.py. The sensor terminal, the two converters and the inductor have no 3D model and are
drawn as simplified bodies with the outer sizes from board_envelope.json.
"""
import json
import os
import re
import sys

import vtk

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

BLACK, DARK, STEEL = (0.09, 0.09, 0.1), (0.2, 0.2, 0.22), (0.75, 0.76, 0.78)
GREEN = (0.13, 0.5, 0.27)
BASE_COLOUR, LID_COLOUR, WOOD = (0.27, 0.31, 0.36), (0.9, 0.91, 0.92), (0.72, 0.54, 0.35)


def actor(source, colour, metal=0.0, rough=0.5):
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(source.GetOutputPort())
    mapper.ScalarVisibilityOff()
    a = vtk.vtkActor()
    a.SetMapper(mapper)
    p = a.GetProperty()
    p.SetInterpolationToPBR()
    p.SetColor(*colour)
    p.SetMetallic(metal)
    p.SetRoughness(rough)
    return a


def box(u0, v0, u1, v1, z0, z1, colour, **kw):
    """A box in board coordinates, v measured from the top edge, z from the top of the board."""
    s = vtk.vtkCubeSource()
    s.SetBounds(u0, u1, BOARD_H - v1, BOARD_H - v0, Z_TOP_OF_BOARD + z0, Z_TOP_OF_BOARD + z1)
    return actor(s, colour, **kw)


def terminal():
    u0, v0, u1, v1, h = PARTS["J2"]
    u0, u1, v0, v1 = u0 + 0.25, u1 - 0.25, v0 + 0.25, v1 - 0.25
    out = [box(u0, v0 + 0.4, u1, v1, 0, h, GREEN, rough=0.6)]
    for i in range(9):
        u = (u0 + u1) / 2 + 3.81 * (i - 4)
        out.append(box(u - 1.4, v0 + 0.35, u + 1.4, v0 + 0.6, 2.2, 5.6, BLACK))
        screw = vtk.vtkCylinderSource()
        screw.SetRadius(1.3)
        screw.SetHeight(0.3)
        screw.SetResolution(32)
        a = actor(screw, STEEL, metal=0.3, rough=0.4)
        a.RotateX(90)
        a.SetPosition(u, BOARD_H - 5.0, Z_TOP_OF_BOARD + h)
        out.append(a)
    return out


def simplified_parts():
    out = terminal()
    for ref in ("U7", "U10"):
        u0, v0, u1, v1, h = PARTS[ref]
        out.append(box(u0 + 0.25, v0 + 0.25, u1 - 0.25, v1 - 0.25, 0.3, h, BLACK))
    u0, v0, u1, v1, h = PARTS["L1"]
    out.append(box(u0 + 0.4, v0 + 0.4, u1 - 0.4, v1 - 0.4, 0.1, h, DARK))
    return out


def board(path):
    """The board as exported by KiCad, moved into the enclosure's coordinates."""
    importer = vtk.vtkGLTFImporter()
    importer.SetFileName(path)
    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    importer.SetRenderWindow(window)
    importer.Update()
    found = importer.GetRenderer().GetActors()
    found.InitTraversal()
    actors = [found.GetNextActor() for _ in range(found.GetNumberOfItems())]
    # KiCad writes metres with Y up: x is the board's x, z its y downwards, y the height.
    move = vtk.vtkTransform()
    move.PostMultiply()
    move.RotateX(90)
    move.Scale(1000, 1000, 1000)
    slab = max(actors, key=lambda a: (a.GetBounds()[1] - a.GetBounds()[0]) * (a.GetBounds()[5] - a.GetBounds()[4]))
    b = slab.GetBounds()
    move.Translate(-b[0] * 1000, BOARD_H + b[4] * 1000, Z_TOP_OF_BOARD - BOARD_T)
    for a in actors:
        t = vtk.vtkTransform()
        t.PostMultiply()
        t.SetMatrix(a.GetMatrix())
        t.Concatenate(move)
        a.SetPosition(0, 0, 0)
        a.SetOrientation(0, 0, 0)
        a.SetScale(1, 1, 1)
        a.SetUserTransform(t)
    return actors


def printed(name, colour):
    reader = vtk.vtkSTLReader()
    reader.SetFileName(os.path.join(HERE, name))
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputConnection(reader.GetOutputPort())
    normals.SetFeatureAngle(25)
    normals.SplittingOn()
    a = actor(normals, colour, rough=0.65)
    if name == "lid.stl":  # stored upside down for printing
        a.RotateX(180)
        a.SetPosition(0, 0, Z_LID)
    return [a]


def screw(x, y, head_z, length, head_d, d, countersunk=False):
    shaft = vtk.vtkCylinderSource()
    shaft.SetRadius(d / 2)
    shaft.SetHeight(length)
    shaft.SetResolution(40)
    head = vtk.vtkConeSource() if countersunk else vtk.vtkCylinderSource()
    height = (head_d - d) / 2 + 1 if countersunk else 3.0
    head.SetResolution(48)
    head.SetHeight(height)
    head.SetRadius(head_d / 2)
    a, b = actor(shaft, STEEL, metal=0.3, rough=0.4), actor(head, STEEL, metal=0.3, rough=0.4)
    a.RotateX(90)
    a.SetPosition(x, y, head_z - length / 2)
    if countersunk:
        b.RotateY(90)
        b.SetPosition(x, y, head_z - height / 2)
        out = [a, b]
    else:
        b.RotateX(90)
        b.SetPosition(x, y, head_z + height / 2)
        socket = vtk.vtkCylinderSource()
        socket.SetRadius(1.4)
        socket.SetHeight(0.1)
        socket.SetResolution(6)
        c = actor(socket, BLACK)
        c.RotateX(90)
        c.SetPosition(x, y, head_z + height + 0.05)
        out = [a, b, c]
    return out


def lift(actors, dz):
    for a in actors:
        t = vtk.vtkTransform()
        t.PostMultiply()
        t.SetMatrix(a.GetMatrix())
        t.Translate(0, 0, dz)
        a.SetPosition(0, 0, 0)
        a.SetOrientation(0, 0, 0)
        a.SetUserTransform(t)
    return actors


def shoot(actors, path, size, direction, up, zoom=1.0, parallel=False):
    ren = vtk.vtkRenderer()
    ren.SetBackground(0.955, 0.96, 0.97)
    for a in actors:
        ren.AddActor(a)
    cam = ren.GetActiveCamera()
    b = ren.ComputeVisiblePropBounds()
    centre = [(b[i] + b[i + 1]) / 2 for i in (0, 2, 4)]
    cam.SetFocalPoint(*centre)
    cam.SetPosition(*[c + 400 * d for c, d in zip(centre, direction)])
    cam.SetViewUp(*up)
    cam.SetViewAngle(18)
    cam.SetParallelProjection(parallel)
    ren.ResetCamera()
    cam.Zoom(zoom)
    ren.ResetCameraClippingRange()
    for power, elevation, azimuth in ((2.2, 45, 35), (1.4, 25, -50), (1.6, -50, 10), (0.9, 0, 0)):
        light = vtk.vtkLight()
        light.SetLightTypeToCameraLight()
        light.SetPositional(False)
        light.SetIntensity(power)
        light.SetDirectionAngle(elevation, azimuth)
        ren.AddLight(light)
    ren.SetAmbient(0.35, 0.35, 0.35)
    basic = vtk.vtkRenderStepsPass()
    ssao = vtk.vtkSSAOPass()
    ssao.SetRadius(8)
    ssao.SetBias(0.3)
    ssao.SetKernelSize(48)
    ssao.BlurOn()
    ssao.SetDelegatePass(basic)
    ren.SetPass(ssao)
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetMultiSamples(0)
    win.AddRenderer(ren)
    win.SetSize(size[0] * 2, size[1] * 2)  # rendered at twice the size, for smooth edges
    win.Render()
    grab = vtk.vtkWindowToImageFilter()
    grab.SetInput(win)
    grab.ReadFrontBufferOff()
    half = vtk.vtkImageResize()
    half.SetInputConnection(grab.GetOutputPort())
    half.SetOutputDimensions(size[0], size[1], 1)
    writer = vtk.vtkPNGWriter()
    writer.SetFileName(path)
    writer.SetInputConnection(half.GetOutputPort())
    writer.Write()
    win.Finalize()


def main():
    glb, out = sys.argv[1], sys.argv[2]
    wanted = sys.argv[3:] or ["pcb", "enclosure", "exploded"]
    os.makedirs(out, exist_ok=True)

    def pcb():
        return board(glb) + simplified_parts()

    def panel():
        s = vtk.vtkCubeSource()
        s.SetBounds(-34, 134, -28, 116, -12, -0.05)
        return [actor(s, WOOD, rough=0.8)]

    wall_screws = [a for x, y in WALL_POINTS for a in screw(x, y, 4.0, 12, 8.4, 4.0, countersunk=True)]
    lid_screws = [a for u, v in HOLES for a in screw(u, BOARD_H - v, Z_LID - 4.0, 25, 5.5, 3.0)]
    if "pcb" in wanted:
        shoot(pcb(), f"{out}/pcb.png", (1600, 1100), (0.2, -0.75, 1.0), (0, 1, 0), 1.4)
    if "enclosure" in wanted:
        shoot(panel() + printed("base.stl", BASE_COLOUR) + pcb() + printed("lid.stl", LID_COLOUR) + wall_screws + lid_screws,
              f"{out}/enclosure.png", (1600, 1200), (0.35, -0.75, 1.1), (0, 1, 0), 1.35)
    if "exploded" in wanted:
        shoot(printed("base.stl", BASE_COLOUR) + lift(pcb(), 38) + lift(printed("lid.stl", LID_COLOUR), 78)
              + lift(lid_screws, 118), f"{out}/exploded.png", (1400, 1700), (0.7, -1.25, 0.62), (0, 0, 1), 1.1)


main()
