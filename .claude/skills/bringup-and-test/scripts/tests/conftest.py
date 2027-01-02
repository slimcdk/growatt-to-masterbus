"""Shared helpers for the bringup-and-test script tests: a small netlist and a small board written on the fly, and
a runner for the scripts (no KiCad, no instruments: the sim:// instrument answers from SCPI_SIM)."""
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True
SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(script, *args, env=None, stdin=None):
    e = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **(env or {}))
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + [str(a) for a in args], capture_output=True,
                       text=True, env=e, input=stdin)
    return r


def run_json(script, *args, env=None):
    r = run(script, *args, '--json', env=env)
    return r.returncode, json.loads(r.stdout)


def comp(ref, value, part='X'):
    return ('<comp ref="%s"><value>%s</value><footprint>lib:%s</footprint><libsource lib="lib" part="%s"/></comp>'
            % (ref, value, ref, part))


def net(name, *nodes):
    return '<net code="1" name="%s">%s</net>' % (name, ''.join(
        '<node ref="%s" pin="%s" pinfunction="%s"/>' % (r, p, f) for r, p, f in nodes))


def netlist(path):
    """12 V terminal -> fuse -> reverse diode -> buck (SW through L1) -> +3V3 -> ESP32-S3 module; USB VBUS;
    an I2C sensor with pull-ups, an LED, a key, a crystal and a test point on +3V3"""
    comps = [comp('J1', 'Terminal 2P', 'Conn_01x02'), comp('F1', '1A', 'Fuse'), comp('D1', 'SS34', 'D'),
             comp('U1', 'LMR51430', 'Buck'), comp('L1', '5.6uH', 'L'), comp('C1', '22uF', 'C'),
             comp('C2', '4.7uF 50V', 'C'), comp('U2', 'ESP32-S3-WROOM-1-N8', 'Module'), comp('U3', 'SHT40', 'Sensor'),
             comp('R1', '4.7k', 'R'), comp('R2', '4.7k', 'R'), comp('R3', '1k', 'R'), comp('LED1', 'green', 'LED'),
             comp('SW1', 'BOOT', 'Tactile switch'), comp('Y1', '32.768kHz', 'Crystal'), comp('TP1', 'TP', 'TestPoint'),
             comp('J2', 'USB-C', 'USB_C'), comp('R4', '10k', 'R')]
    nets = [net('+12V_IN', ('J1', '1', '1'), ('F1', '1', '1')),
            net('+12V_F', ('F1', '2', '2'), ('D1', '2', 'A')),
            net('+12V', ('D1', '1', 'K'), ('U1', '3', 'VIN'), ('C2', '1', '1')),
            net('SW', ('U1', '2', 'SW'), ('L1', '1', '1')),
            net('+3V3', ('L1', '2', '2'), ('C1', '1', '1'), ('U2', '2', '3V3'), ('U3', '1', 'VDD'), ('R1', '2', '2'),
                ('R2', '2', '2'), ('TP1', '1', '1'), ('R4', '2', '2')),
            net('GND', ('J1', '2', '2'), ('U1', '1', 'GND'), ('C1', '2', '2'), ('C2', '2', '2'), ('U2', '1', 'GND'),
                ('U3', '2', 'VSS'), ('LED1', '1', 'K'), ('SW1', '2', '2'), ('Y1', '2', '2'), ('J2', 'A1', 'GND')),
            net('I2C_SDA', ('U2', '12', 'IO8'), ('U3', '3', 'SDA'), ('R1', '1', '1')),
            net('I2C_SCL', ('U2', '17', 'IO9'), ('U3', '4', 'SCL'), ('R2', '1', '1')),
            net('LED', ('U2', '38', 'IO2'), ('R3', '1', '1')), net('LED_A', ('R3', '2', '2'), ('LED1', '2', 'A')),
            net('ESP_IO0', ('U2', '27', 'IO0'), ('SW1', '1', '1'), ('R4', '1', '1')),
            net('ESP_EN', ('U2', '3', 'EN')),
            net('XTAL_P', ('Y1', '1', '1'), ('U2', '22', 'IO15')),
            net('VBUS', ('J2', 'A4', 'VBUS'), ('U2', '40', 'IO1'))]
    xml = ('<?xml version="1.0"?><export version="E"><design><sheet number="1" name="/"><title_block>'
           '<title>Test board</title></title_block></sheet></design><components>%s</components><nets>%s</nets>'
           '</export>' % (''.join(comps), ''.join(nets)))
    open(path, 'w').write(xml)
    return path


def pcb(path, testpoints=True):
    """a 50 x 40 mm board: two test points (one too close to the other), a small pad, two mounting holes"""
    fps = []
    if testpoints:
        fps += ['(footprint "TestPoint:TestPoint_Pad_D1.5mm" (layer "B.Cu") (at 20 20) (property "Reference" "TP1")'
                ' (pad "1" smd circle (at 0 0) (size 1.5 1.5) (layers "B.Cu" "B.Mask") (net "+3V3")))',
                '(footprint "TestPoint:TestPoint_Pad_D1.5mm" (layer "B.Cu") (at 22 20) (property "Reference" "TP2")'
                ' (pad "1" smd circle (at 0 0) (size 1.5 1.5) (layers "B.Cu" "B.Mask") (net "GND")))']
    fps += ['(footprint "Connector:Conn" (layer "F.Cu") (at 30 30 90) (property "Reference" "J1")'
            ' (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu") (net "+12V_IN"))'
            ' (pad "2" thru_hole circle (at 2.54 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu") (net "GND")))',
            '(footprint "Resistor_SMD:R_0402" (layer "F.Cu") (at 40 10) (property "Reference" "R9")'
            ' (pad "1" smd roundrect (at -0.5 0) (size 0.6 0.6) (layers "F.Cu") (net "SIG")))',
            '(footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 4 4) (property "Reference" "H1")'
            ' (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu")))',
            '(footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 46 36) (property "Reference" "H2")'
            ' (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu")))']
    edges = ['(gr_line (start 0 0) (end 50 0) (layer "Edge.Cuts"))', '(gr_line (start 50 0) (end 50 40) (layer "Edge.Cuts"))',
             '(gr_line (start 50 40) (end 0 40) (layer "Edge.Cuts"))', '(gr_line (start 0 40) (end 0 0) (layer "Edge.Cuts"))']
    open(path, 'w').write('(kicad_pcb (version 20260206) (generator "test")\n%s\n%s\n)\n' % ('\n'.join(fps), '\n'.join(edges)))
    return path
