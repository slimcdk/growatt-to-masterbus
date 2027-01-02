# Requirements

The board replaces a hand-wired ESP32-C6 box that bridges a Mastervolt MasterBus to a Growatt
inverter. The firmware keeps its pin assignment, so the existing ESPHome configuration carries over.

## Interfaces

### MasterBus ports (two RJ45, 250 kbit/s, 29-bit identifiers)

| Pin | Signal |
|---|---|
| 1 | CAN_H |
| 2 | CAN_L |
| 3, 6 | MasterBus 0 V |
| 4, 5 | +12 V bus power, nominally 12 V, 6 to 20 V in practice |
| 7, 8 | not used by the board, passed through |

- J1 and J6 are connected pin to pin, so the bus continues through the unit as on other MasterBus
  devices. The ports are interchangeable.
- The unit does not terminate the bus. If it is the last device, a MasterBus terminator goes in the free
  port. A normally open solder jumper, JP1, can connect 120 ohm on the board instead.
- The bus power path between the ports is on the back of the board, ahead of the board's fuse: 1.6 mm
  wide over 21 mm, 1.2 mm over the 6.3 mm up to each port, and 0.8 mm at the pins. The fuse protects
  only this unit.
- Nothing on the board limits the current in the bus power copper ahead of the fuse, so it keeps
  0.5 mm from every other net, against 0.2 mm elsewhere. The one exception is the fuse's own input
  pin, which its package puts 0.26 mm from the next pin.
- Bus power is weak: about 200 mA per device at most, and it sags under load.

### Inverter port (RJ45, isolated CAN)

The port is not tied to one make of inverter. Eleven solder pads behind it, JP5, decide which of the
eight pins carry the bus. Each connector pin has a pad, and the board has one pad each for CAN_H,
CAN_L and the port's isolated ground. A short wire soldered from one of those three to a pin pad
connects that pin, and a pin without a wire is not connected. Bit rate and protocol are set in the
firmware.

The pin pads lie behind the connector in the order of its pins, 8 on the left, in two staggered
rows: the even pins in the row at the connector and the odd pins in the row behind it. One line of
numbers on the silkscreen names them, each number in front of its pad. `L`, `H` and `INVGND` are in
a third row behind those:

| Pad | Connected to | Stands behind pin |
|---|---|---|
| L | CAN_L | 6 |
| H | CAN_H | 4 |
| INVGND | isolated ground of the port | 2 |
| 8 to 1 | the connector pin of that number | |

Every pad has a 1.0 mm plated hole. The pin pads are 2.2 mm across and the bus pads 2.4 mm. No
other part has a solder pad within 3 mm of them, and the connector housing is 3.5 mm away, so a
soldering iron reaches every pad. A wire to an even pin passes between two pads of the odd row,
which are 1.2 mm apart, so use insulated wire with a conductor of up to 0.8 mm. Each bus pad is in
line with such a gap. A new board has no wires, so the port does nothing until two are fitted.

| Use | CAN_H | CAN_L | Ground |
|---|---|---|---|
| Growatt with the Pylontech protocol, as in this installation | 4 (blue) | 5 (blue/white) | none |

- The installation uses only this pair, at 500 kbit/s with standard identifiers. No ground wire runs
  to the inverter.
- Other equipment uses other pins: CANopen's RJ45 pinout has the pair on 1 and 2, and Victron's on 7
  and 8. Some ask for a ground as well. Take the pinout from the equipment's manual.
- Growatt's two wires are 7 mm and 5 mm long and do not cross. The one from H to pin 4 runs
  straight between the pads of pins 5 and 3.
- Two pins wired to the same pad are joined to each other, so wire only the pins the bus needs.
- With wires to pins 1 and 2 the port has the pinout of a MasterBus port. A MasterBus cable in it
  would then put the inverter's CAN controller on MasterBus at the wrong bit rate.
- The port is data only. The inverter has its own supply, and the board delivers no power to it. The
  isolated supply in this domain feeds only the bus side of the board's own transceiver, which cannot
  draw power through the barrier's signal path or from the cable.
- Galvanically isolated from the rest of the board. Isolation does not depend on measuring the two
  grounds, which has not been done.
- The bus side has no ground reference and floats.
- 120 ohm end termination is active by default, through a normally closed solder jumper. It is built
  as 60 + 60 ohm, with an unpopulated capacitor from the midpoint to the bus-side ground for split
  termination if the common mode needs stabilising.

### USB-C

- Programming, serial log and a second power source.
- Used mainly for service, but the cable stays plugged into the Raspberry Pi permanently. The USB
  side is therefore galvanically isolated, so the cable does not bond MasterBus 0 V to the Pi's
  ground.
- A USB-UART bridge with DTR/RTS auto-program on UART0 (GPIO16/17), driving EN and GPIO9. The bridge
  is independent of the ESP, so the port still works when the firmware has crashed or boot-loops.
  This is the installation's rescue path. Do not replace it with the C6's native USB.
- Bridge: CP2102N, powered from VBUS on the USB side. The Pi already finds today's bridge through a
  `usb-Silicon_Labs_CP2102N_*` path. Do not use a CH340: the Pi's inverter adapter is one, addressed
  by a path without a serial number, and a second one would collide with it.
- Digital isolator with three forward channels (TXD, DTR, RTS) and one reverse channel (ESP TX).
  The part is ISO7741, without the F suffix. Its outputs default high when the USB side loses power,
  which keeps the UART idle and leaves both auto-program inputs equal, so a Pi reboot or a pulled
  cable does not reset the ESP.
- The auto-program transistors sit on the board side. Normally closed solder jumpers in the EN and
  GPIO9 lines allow auto-program to be cut. 470 ohm in the EN line keeps the current into the
  isolator's output within its rating when the EN capacitor is discharged.
- A reset button on EN and a boot button on GPIO9 sit on the board, inside the enclosure. They reset
  the ESP and start the bootloader by hand when the auto-program path cannot.
- Test on the first boards that opening the port and rebooting the Pi do not reset the ESP. A reset
  interrupts battery data to the inverter.
- 5.1 kohm on each of CC1 and CC2, both D+/D- orientations joined, ESD protection and a VBUS fuse.

## MCU pins

| Function | GPIO |
|---|---|
| MasterBus TX / RX | 20 / 21 |
| Inverter CAN TX / RX | 22 / 23 |
| UART0 TX / RX (log and flashing) | 16 / 17 |
| Status LED | 18 |
| MasterBus LED | 19 |
| Inverter LED | 7 |
| Contactor LED sensors 1 / 2 / 3 (ADC1 channels 2 / 3 / 6) | 2 / 3 / 6 |
| Spare IO 1 / 2 (ADC1 channels 0 / 1) | 0 / 1 |
| Spare IO 3 (digital only) | 10 |
| MasterBus supply voltage (ADC1 channel 4) | 4 |

Module: ESP32-C6-WROOM-1-N8 (LCSC C5366877), 8 MB flash, PCB antenna, 18.0 x 25.5 x 3.1 mm. Every pin
above is on this module. It has no GPIO14. GPIO11 is also free.

The signal pins avoid the strapping pins GPIO8, 9 and 15 and the USB pins GPIO12 and 13. GPIO4 and 5
are strapping pins only for SDIO timing, which this board does not use, so GPIO4 measures the supply
voltage and GPIO5 is free. GPIO6 and 7 double as JTAG, which this board does not use.

Place the module at a board edge with the antenna outward, no copper under the antenna, and connectors
and other metal away from it. KiCad's stock libraries lack this module, so its symbol, footprint and
3D model come from the Espressif library in the `kicad/libs/slimcdk` submodule. On the board, its 3D
model path is set to `${ESPRESSIF_3DMODELS}/ESP32-C6-WROOM-1.STEP`.

The antenna sits over a notch in the board edge, so there is no board material beneath it. The
enclosure keeps at least 12 mm of air between the antenna and its walls, and 15 mm to the panel.

## Status LEDs

All four sit in the board domain, at 1.1 to 1.4 mA each through 1 kohm, and must be visible through
the enclosure.

| LED | Driven by | Meaning |
|---|---|---|
| Power | 3.3 V rail | Board is powered |
| Status | Firmware | Device state, through ESPHome's status LED |
| MasterBus | Firmware | MasterBus link is up |
| Inverter | Firmware | Inverter link is up |

The bus LEDs show link state rather than blink per frame. MasterBus alone carries about 200 frames
a second, so a per-frame LED would look constantly lit and add work to the firmware.

## Contactor LED sensors

MasterBus can command the battery contactors but does not report their state. Today the blocks'
current is the only evidence. The six blocks share three contactors, one per pair, and each
contactor module has an indicator LED, so the board has three sensor channels.

- Each channel reads its LED optically: a phototransistor in a small printed, light-tight holder over
  the LED. Nothing is wired into the module, and the light path provides the isolation.
- The sensor must respond to visible light, so infrared-filtered types are out. Candidate:
  TEMT6000X01, peak sensitivity 570 nm, range 440 to 800 nm, 6 V maximum. It is a 1206 part on the
  wire end, so it needs a small carrier board. Collector to 3.3 V, emitter to the signal, and the
  channel's pull-down footprint as load.
- Each channel brings 3.3 V, signal and ground to a pluggable connector reachable from outside the
  enclosure. The 3.3 V feed passes through 150 ohm, so a shorted sensor cable cannot pull down the
  board's rail.
- The signals use ADC pins, so firmware can set a threshold against ambient light and filter a
  blinking LED.
- What the LED shows must be confirmed. It may follow the command rather than the contacts. Compare
  it with the blocks' current when the contactors operate anyway, and do not cycle them for a test.
- If the LED cannot be reached optically, an optocoupler fitted at the module can drive the same
  channel. An electrical tap needs its current limit at the tap.

## IO channels

The three sensor channels and three spare channels are built the same way. The spare channels, GPIO0,
1 and 10, go with 3.3 V and ground to the five holes of a header, J3, inside the enclosure. The header
is not fitted: solder one in, or wires, when a channel is used. They can be digital inputs or
outputs, and GPIO0 and 1 can also be analog inputs.

- Each signal has a series resistor and an ESD clamp. The clamps of the three sensor inputs stand at
  their connector, each next to its pin, so a discharge reaches ground before it crosses the board.
- Each signal has one 0805 pull-up footprint to 3.3 V and one 0805 pull-down footprint to ground, on
  the connector side of the series resistor. They are marked do-not-populate, stay out of the JLCPCB
  BOM and placement files, and are soldered by hand as needed. A sensor's value is chosen from its
  LED's brightness. Fitting both makes a divider for an analog input. Silkscreen names each
  footprint's signal and direction, such as S2PU for the pull-up of sensor 2 and P3PD for the pull-down
  of spare channel 3. The name stands at its resistor, except S2PU, from which a line leads to R15.
- These pins are referenced to MasterBus 0 V and are not isolated. Anything from another ground
  domain goes through an isolator.
- Pins are undriven during reset and boot, so an attached output stage needs a pull resistor that
  sets its safe state.
- External loads on the 3.3 V pin stay within about 20 mA, because MasterBus power is limited.

## Power

- MasterBus +12 V and the output of an isolated 5 V to 5 V converter fed from USB VBUS are diode-ORed
  into one input rail ahead of a single 3.3 V buck.
- Neither source may feed the other. MasterBus normally carries the load when present. Near 6 V, the
  unregulated converter may share it.
- The USB converter must carry the board when MasterBus power is missing, WiFi peaks included. A
  1 W module is too small, so the board uses B0505S-2WR3, 2 W. Its datasheet asks for 10 % minimum
  load, which is 40 mA. The board does not provide it, because it would draw from the Pi all the
  time. Measure the unloaded output on the first boards. Keep the draw within what the Pi's USB port
  can supply.
- R36, 2.2 kohm in 0805, sits across the converter's output. It draws 2.5 mA. When MasterBus powers
  the board, the OR diode D13 is reverse biased and leaks up to 1 mA into this net, and the converter
  cannot sink current. R36 then holds the net at 2.2 V or less, where it could otherwise drift
  toward the bus voltage.
- A P-channel soft start after the OR diodes limits inrush into the bulk capacitor from both sources.
  A capacitor from gate to source keeps it off while a cable is plugged in. It needs a few seconds
  without a source to reset, so a cable plugged in again at once is not limited by it. On MasterBus
  the electronic fuse then limits the current. In the installation the USB cable stays connected, so
  the soft start is already on when a MasterBus cable is plugged in, and the fuse alone limits that
  inrush.
- Buck: AP63200WU, 3.8 to 32 V input, 500 kHz. A divider sets its output: R51 over R52, 75 kohm over
  24 kohm, gives 3.30 V from the 0.8 V reference, or 3.22 to 3.38 V with the tolerances of all three.
  C33, 220 pF, lies across R51. L1 is 6.8 uH, the value in the datasheet's table for 3.3 V.
  AP63203WU, the type with a fixed 3.3 V output, needs none of the three parts and was fitted first.
  JLCPCB held 184 of it on 2027-01-02.
- MasterBus input protection: an electronic fuse, TPS26621, with SMAJ24A behind it.
  - It limits the current to 0.51 A, set by 13 kohm. After 0.5 s in the limit it switches off, and it
    tries again 0.5 s later. Into a hard short it heats up, and its thermal shutdown at 155 C can act
    before the 0.5 s have passed. It then tries again 0.5 s after it has cooled by 13.5 C.
  - Its return pin, the net `FUSE_RTN`, is the reference of its dividers and its limit resistor and is
    not joined to ground: the part has its reverse-polarity protection between the two, and joining
    them switches it off. The net has a copper island on the front and one on the back, joined by two
    vias beside the thermal pad, because the datasheet asks for a plane or an island.
  - The limit is 0.51 A and not the 0.2 A a bus device may count on: from a 6 V bus the board draws
    0.32 to 0.41 A in WiFi bursts, and a lower limit would switch the board off at the moment the bus
    is weakest.
  - It blocks current from the board back into the bus, and it survives a reversed supply.
  - It switches on above 5.0 V and off below 4.5 V, set by 470 kohm over 150 kohm.
  - It switches off above 24.7 V, set by a second divider, 470 kohm over 24 kohm: 23.8 to 25.8 V with
    the tolerances. SMAJ24A starts to conduct at 26.7 V, above that level.
  - The two pins do not share one divider, as they do in the datasheet's circuit. The under-voltage pin
    is rated for 5 V and clamped at 4.4 V inside the part. On one string it sits at five times the
    over-voltage pin, which would need 6 V on it to reach its 1.2 V threshold.
  - Above 16.5 V on the bus the under-voltage pin is above the 4 V the datasheet recommends, and from
    about 18 V its clamp holds it. The divider then feeds the clamp less than 20 uA up to the cut-off
    voltage. The datasheet's own circuit for an unused pin, 1 Mohm to the input, feeds it up to 60 uA,
    which this divider reaches at about 46 V on the bus.
  - Two 1 uF capacitors in series sit ahead of it, so that one shorted capacitor does not short the
    bus.
- The firmware measures the MasterBus voltage after the fuse and ahead of the OR diode: 100 kohm and
  10 kohm divide it by 11 to GPIO4, with 100 nF at the pin. 20 V gives 1.82 V. A sagging bus supply
  shows as a reading and not only as a reboot. On USB alone it does not read 0 V: the OR diode D12
  leaks into the divider, and the reading can be as high as 5 V. A bus that powers the board reads
  above about 4 V, so below about 5 V the reading does not tell a weak bus from a missing one.
- Budget against the 200 mA limit. The module's datasheet gives WiFi peaks of up to 382 mA at 3.3 V,
  which come to roughly 240 mA from a 6 V bus before the isolated supply is counted, so input bulk
  capacitance is required and inrush has to be limited.
- A brownout reboots the bridge and interrupts battery data to the inverter. Avoid it by design.

## Isolation domains

| Domain | Contains |
|---|---|
| Board | ESP32-C6, MasterBus transceiver, buck, MasterBus 0 V |
| Inverter | Bus side of the isolated transceiver, its isolated supply and the wire pads |
| USB | USB-C connector, ESD protection, fuse, USB-UART bridge, USB side of the digital isolator and of the 5 V converter |

The inverter port uses an ISO7721 digital isolator and a TCAN3414 on an isolated 3.3 V rail, made by a
B0305S-1WR3 and an SPX3819 LDO. This replaces ISO1044, which would need a regulated isolated 5 V. A
fitted 470 ohm resistor, R42, gives the module part of its 10 % minimum load. It is an 0805 part rated
for 125 mW and carries about 60 mW, or 70 mW with the module's output at the top of its tolerance.

## Protection against swapped cables

All ports are the same connector, so each cable will eventually land in the wrong one.

- A MasterBus cable in the inverter port puts +12 V on pins 4 and 5 and 0 V on pins 3 and 6. With
  wires to 4 and 5 only, the isolated side floats and no current path exists. With a ground wire
  to pin 3 or 6 as well, the transceiver sees 12 V between its bus pins and its ground, which is
  inside their +/-58 V rating.
- An inverter cable in a MasterBus port joins the inverter's CAN pair through the two +12 V pins.
  - With no bus cable in the other port nothing more happens. The electronic fuse blocks current from
    the board back into those pins, and the inverter link stops until the cable is moved.
  - With the bus cable in the other port, the bus's own 12 V is on both of the inverter's CAN lines,
    and the bus's 0 V on its pins 3 and 6. Nothing on the board limits that current: the two ports are
    joined ahead of the fuse. Whether the inverter survives depends on its transceiver and on what it
    connects to pins 3 and 6, and neither is known.
  - So the inverter's cable goes in first, into the port the lid names INVERTER, and a free MasterBus
    port gets a terminator or a blank plug.
- Label all ports on the silkscreen and on the enclosure.
- A port carries its full name on the board and on the lid: MASTERBUS, INVERTER, USB and SENSORS.
  An LED carries a short one, PWR, STAT, MB or INV, because the LEDs are 4 mm apart. On the lid the
  four names stand upright under their lights.
- On the lid the name MASTERBUS stands in a field in the teal of the MasterBus cables. The field is as
  wide as the two MasterBus ports together, and a tab of it ends above each of them, so the two ports
  that carry 12 V stand out from the inverter port.
- A test point or wire pad carries a short form of its net's name, such as INV3V3 and INVGND. TP4 is
  ISO5V: it is on `USB_ISO_5V`, the output of the isolated converter on the board's side, and is
  measured against GND. The net `USB_5V` is on the other side of the barrier and has no test point.
- On the board the nine pins of the sensor connector carry their names, 3V3, S1 to S3 and GND, and
  the four solder jumpers theirs: MB TERM, INV TERM, AUTO EN and AUTO IO9.

Separately, +12 V sits two pins from the MasterBus CAN pair, so a damaged plug or cable can short
them. The MasterBus transceiver should tolerate at least 20 V on its bus pins. TCAN33x (+/-14 V) does
not, and neither does SN65HVD230 (16 V absolute maximum), the part in the hand-built box.

The part is TCAN3414DR. It runs from 3.3 V alone and its bus pins are rated to +/-58 V. Tie SHDN and
STB to ground: SHDN high switches the part off, and STB has an internal pull-up, so left open it
holds the part in standby. TCAN3413DR is the same transceiver with a supply pin for the logic side
in place of SHDN. It was fitted first, and JLCPCB held 169 of it on 2027-01-02.

TJA1051T/3 has the same bus rating and accepts 3.3 V logic, but its VCC needs 4.5 to 5.5 V. The board
has no 5 V rail, and on USB power its input rail is already below 5 V.

## Connectors

- RJ45 without magnetics. An integrated Ethernet transformer blocks both CAN and DC power.
- The three RJ45 connectors and the USB-C connector sit on the same board edge.
- The ESP32-C6 antenna goes at another edge, away from those connectors.
- The optional GPIO connectors go wherever suits the layout.

## Board

- 100 x 72 mm, four layers: signals on F.Cu and B.Cu, ground planes on In1.Cu, 3.3 V planes on In2.Cu.
- All parts sit on the top side. Connector edge: USB-C, two MasterBus RJ45, inverter RJ45.
- Each isolation domain has its own planes. A 1.5 mm copper-free strip separates them, crossed only by
  the isolators and isolated converters.
- The smallest copper gap across a barrier is 0.74 mm, between the pins of B0305S-1WR3. The barriers
  are functional isolation for these low-voltage circuits, not safety isolation.
- A notch in the top edge, 46 x 6 mm from x = 8 to 54 mm, leaves the ESP32-C6 antenna free.
- F.Cu and B.Cu have ground pours in the board domain, tied to the ground plane with stitching vias.
- The silkscreen shows the version as Git commit and date, through the text variable `VERSION`. The
  Production files workflow sets it, and it reads `dev` in the project itself. The address of the
  repository is printed under it. The board carries no product name and no pin assignment of one
  make of inverter.
- Every part with a body has a 3D model. Those that KiCad's library lacks are in
  `kicad/libs/3dmodels/`: the USB-C model is taken from another project, and the RJ45 jack, the sensor
  terminal, the two converters and the buttons are drawn from their datasheets by
  `build_models.py`. `SOURCES.md` there lists them.
- Eight test points, bare 1.5 mm pads named on the silkscreen: VIN, 3V3, GND, ISO5V, EN, IO9, INV3V3
  and INVGND. Measure INV3V3 against INVGND and the others against GND.
- The fuse, its dividers and its input capacitors keep 0.5 mm from the rear face of the MasterBus jack
  J6, whose shield is grounded. The design rule check does not see a connector's body.
- JP5 is eleven round pads with 1.0 mm plated holes behind the inverter port, inside the enclosure:
  eight pin pads of 2.2 mm in two staggered rows 2.6 mm apart, 1.7 mm from one pin to the next, and
  three bus pads of 2.4 mm in a row 4.5 mm behind them. It has no parts. Other parts keep 3 mm from
  its pads for the soldering iron. That is why the transceiver stands beside the isolator and the
  termination in a row along the isolation gap.
- The reset and boot buttons and the EN, IO9, GND and 3V3 test points are in the corner beside the
  module.
- Four 3.2 mm holes at (4, 4), (96, 4), (3.7, 68.3) and (96.3, 68.3) mm from the top left corner.

## Enclosure

- `enclosure/build_enclosure.py` generates the FreeCAD model, STEP files and print-oriented STL files.
- Outer size 106 x 92.4 x 33.4 mm without the ears. A bay above the board gives the antenna its
  clearance. The connector edge points down on the wall.
- Made for screwing to a wooden panel: four ears, two on each side, for 4 mm countersunk wood screws.
  The holes are 119 mm apart across and 50 mm apart in height.
- Mount it on wood or another non-metallic surface, and keep metal away from the bay.
- Four M3 x 25 mm socket head cap screws pass through the lid and board into 2.5 mm pilot holes in
  the base. Their heads sit in 6.2 mm counterbores. One layer of 0.2 mm is left across each screw
  hole under the head, so the seat prints on a closed layer. The screw pushes through it the first
  time.
- The lid stands on the board with four posts and stops 0.25 mm above the rim of the base, so the
  screws clamp the board and not the rim. It fits over the tongue of the base with 0.25 mm of play
  on each side. The posts are 6.4 mm wide beside the connectors and 8 mm around the screw heads.
- The lid has one block with four light channels for the LEDs, side vents and openings for all
  external connectors.
  The buttons and test points are reached with the lid off.
- The labels on the lid are recesses 0.6 mm deep, three layers of 0.2 mm. A third part, `lid_text`,
  fills them exactly, for printing the labels in a second colour in the same job as the lid. A fourth
  part, `lid_mark`, is the field around the name MASTERBUS, for a third colour. It is as deep as the
  labels, 38.2 mm wide, and ends 0.8 mm from the lid's edge. Neither part has clearance, and neither
  is printed on its own.
- The lid carries ESPHome's logo with its name, 60 mm wide, mid lid between the MasterBus field and
  the names of the lights. It is built from `enclosure/esphome-logo.svg`, which is the file
  esphome.io publishes, unchanged. The name is part of `lid_text`. The house is a fifth part,
  `lid_logo`, for the logo's light blue, and the sign inside it is the lid's own plastic. Its lines
  are the narrowest on the lid, 0.6 mm. ESPHome and its logo are trademarks of the Open Home
  Foundation, and the unit is not part of its Made for ESPHome programme.
- The tongue of the base is cut away under the opening for the sensor plug, as it is lowered under
  the USB-C opening: the plug hangs over the board's edge, and no drawing gives how far down it
  reaches.
- Print the base with its back on the bed and the lid with its top on the bed.
- `enclosure/board_envelope.json` holds component envelopes taken from the board. The height of the
  sensor terminal, 10.5 mm, is an estimate that leaves room for its plug. The header alone is 7.3 mm.
- `enclosure/render_images.py` makes the images in `docs/images/` from a GLB export of the board and
  the STL files.

## Manufacturing

- JLCPCB fabricates the board and assembles its surface-mount parts. The parts list and the placement
  file leave the through-hole parts out. They are bought and soldered by hand:

  | Part | Type | LCSC | Per board |
  |---|---|---|---|
  | J1, J5, J6 | RJ45 jack KH-RJ45-56-8P8C-D | C2828082 | 3 |
  | J2 | Sensor header DB2ERC-3.81-9P-GN | C395718 | 1 |
  | U7 | Isolated converter B0505S-2WR3 | C7465195 | 1 |
  | U10 | Isolated converter B0305S-1WR3 | C7418874 | 1 |

  Without U7 the board has no USB supply, and without U10 and J5 no inverter port. U10's pin 1 has a
  square pad and a triangle on the silkscreen.
- J2 takes a nine-pole plug with screw terminals and 3.81 mm pitch. DB2EK-3.81-9P-GN-S (C395717) is the
  same maker's plug for this pitch. It has not been tried in the header.
- Also fitted by hand, as needed: the pull-down resistors R10, R16 and R22 of the three sensors, in
  0805, the two wires on JP5, and a five-pin 2.54 mm header in J3 for the spare channels.
- The placement file needs an angle for some parts that differs from the board's. The symbols of C7,
  U4, U5, U11 and J4 carry it in the field `JLCPCB Rotation Offset`, and J4's also carries
  `JLCPCB Position Offset`, so KiBot and other tools write the same file. The values come from fitting
  JLCPCB's own footprints onto the board's pads. Check the polarised parts and the two buttons in
  JLCPCB's placement preview before paying.
- Every symbol carries `Manufacturer` and `MPN`. `LCSC Part #` is filled in only when the part is in
  JLCPCB's library.
- Sourcing order: JLCPCB's stock, then Global Sourcing, then consignment as a last resort.
- Global Sourcing parts cannot be cancelled once paid and must reach JLCPCB's warehouse before
  assembly, so they are ordered after the schematic is frozen.
- Design rules are in `kicad/masterbus-to-inverter.kicad_dru`. They are deliberately conservative, so that most
  manufacturers can build the board: 0.2 mm tracks and clearance, 0.3/0.6 mm vias, 0.5 mm to the board edge.
  One rule is the board's own: 0.5 mm around the MasterBus supply ahead of the fuse.

## Open

1. Whether each contactor module's LED can be reached from outside, and what it shows: steady or
   blinking, command or contact state.
2. Current actually available from MasterBus at this installation.
3. Stock at JLCPCB on the day of ordering. The regulator, the inductor, both transceivers and the
   Zener were replaced on 2027-01-02 by parts JLCPCB held more than 10 000 of. Check every part
   again before paying.
4. Review of the machine-routed layout before ordering, especially the buck and the USB pair.
5. Fit check of the printed enclosure against real connectors, above all the RJ45, USB-C and sensor
   connector openings.
