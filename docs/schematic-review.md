# Schematic review, revision A

Reviewed on 2026-12-31 against commit `f16beae`. The board has not been ordered. Findings 1 to 4 were
changed on the board the same day, and the figures below are for the board after that change. The
input voltage divider, the test points and the two buttons named under the observations were added
on 2027-01-01. On 2027-01-02 the resettable fuse on the MasterBus input was replaced by an electronic
fuse, U12, and R36 was fitted. Rows 7, 10 and 11 below describe the board after that change. The same
day the fuse got a second divider, R47 and R48, for its over-voltage pin: on the one string it had
first, the cut-off above 24.7 V could not act. Later that day the parts JLCPCB held few of were
replaced: the regulator by the adjustable AP63200WU-7 with a divider and 6.8 uH, both transceivers
by TCAN3414DR and the Zener by BZT52C10S. The ESD clamps of the sensor inputs moved to their
connector. The tables below name the parts now fitted. Three more reviews that day led to changes on
the board that leave the circuit as it was: the fuse and the parts around it moved 0.5 mm away from
J6, the fuse's return got a copper island, and TP4, first labelled USB5V, is now labelled ISO5V.

The review covers the electrical connections, the pins and values around every IC against its
datasheet, and what the ESPHome configuration can and cannot do with the hardware. `sim/` holds the
simulations behind the figures quoted here.

## Verdict

Every IC, transistor and connector is wired to the right pins, and the firmware's pin assignment
matches the board. One circuit did not do what it was designed for: the soft start did not limit
the current when a cable was plugged in. That and three smaller points have been changed. Seven things
should be measured on the first boards.

## Findings

### Changed after the review

| # | Where | Finding | Change made |
|---|---|---|---|
| 1 | Q1, C6, R27, R28 | The soft start did not work when a cable was plugged in. C6 sits between gate and drain, so at the voltage step it held the gate at the empty bulk capacitor's level and Q1 turned fully on. Simulated: 6.4 A peak at 12 V and 11 A at 20 V, with the input rail at 5.6 V after 100 us. It only limited a supply that rises over tens of milliseconds, such as the USB converter. On a weak MasterBus supply the plug-in pulls the bus down for the other devices. | C28, 4.7 uF, 16 V, from gate to source. It holds Q1 off through the step, and C6 then sets the slope. Simulated: 0.20 A at 12 V, 0.25 A at 20 V and 0.17 to 0.19 A on USB while the bulk capacitor charges, across the threshold range of AO3401A and with C28 at -20 %. A spike of 1.6 to 2.6 A remained for about a microsecond, which is C6 charging. That was simulated before the electronic fuse was fitted: row 10 gives what a plug-in draws in its first microseconds today. Start-up takes about 50 ms on 12 V and 130 to 190 ms on USB. R28 moved on the board to make room. |
| 2 | Q2, C3, U6 | When esptool resets the ESP, Q2 discharged C3 (1 uF) into the isolator's RTS output. Simulated: 17 mA for 0.2 ms, up to 25 mA with a strong output and a high-gain transistor. ISO7741 allows 15 mA absolute maximum on an output and recommends 2 mA. | R43, 470 ohm, between Q2's collector and JP2. Simulated: 5 to 7 mA, and EN still reaches 0.2 to 0.3 V, below the 0.83 V reset level. |
| 3 | R26 | 100 ohm in 0603 is rated 100 mW. A shorted sensor cable put 109 mW in it for as long as the short lasted. | 150 ohm, which takes 73 mW in a short. The three sensors together draw well under 1 mA, so the drop is below 0.1 V. |
| 4 | C8 | 10 uF, 25 V, X5R in 0805 on the input rail. The bus may reach 20 V and SMAJ24A clamps at up to 38.9 V. At 12 V the part kept roughly a third of its capacitance, while the regulator's table asks for 10 uF. | 10 uF, 50 V in 1206, CL31A106KBHNNNE. It is X5R, not X7R as first proposed: the X7R parts are extended parts at JLCPCB, and at this size and voltage the two keep about the same capacitance under bias. C7 (35 V) and C9 (50 V) were fine. |

### Measure on the first boards

| # | Where | What the review predicts |
|---|---|---|
| 5 | USB serial port | The ESP resets when DTR and RTS differ for more than about 0.5 ms: with R43 fitted EN stays at 2.8 V for 100 us, drops to 1.4 V for 500 us and resets at 1 ms. The Linux driver changes both lines in one request when a port is opened or closed, which is safe. A program that changes them one after the other, which is how pyserial applies a setting of its own, resets the ESP. No choice of resistor and capacitor passes both this and esptool's reset, so the answer is how the Pi opens the port, or cutting JP2. |
| 6 | USB_5V at plug-in | Measure across C13, on the USB side of the barrier and against that side's ground: the net has no test point, and TP4 is on the other side. 5.3 V peak with a 1 m cable and a typical fuse. 5.7 to 5.8 V with a new fuse at its lowest resistance and a short, thick cable. 6.3 V if the ceramic capacitors keep only 3 uF. CP2102N allows 5.8 V on VREGIN, and both converter datasheets say hot-plugging is not supported. If the peak is high, add a 22 uF electrolytic or tantalum capacitor on USB_5V. |
| 7 | MasterBus at low voltage | At 12 V the board runs behind 5 ohm of source resistance. At 6 V it runs behind 2 ohm, with the rail at 4.7 V in WiFi bursts, or 4.5 V with the fuse at its highest resistance. Behind 3 ohm the fuse's input falls to 4.8 V in the bursts. A fuse with its thresholds at the high end of their tolerance switches off there, and the board restarts. Behind 5 ohm every fuse switches off. This is open question 2 in the requirements. |
| 8 | U11, C27 | SPX3819's datasheet names tantalum and aluminium output capacitors and says nothing about ceramic ones. C27 is a 10 uF ceramic. Look at INV_3V3 with an oscilloscope, loaded and unloaded. |
| 9 | USB as the only supply | The input rail sits at 4.5 V in WiFi bursts, 4.2 V from a 4.75 V port. Q1 then has only 2.3 V of gate drive, or 2.1 V, and AO3401A's resistance is specified down to 2.5 V, so it is off the table there. The converter delivers 0.38 to 0.41 A in bursts against its 0.4 A rating. These figures leave out the USB fuse F2, the cable and the converter's tolerance, which all lower the rail further, towards the 3.8 V the regulator needs. USB is the rescue path, so measure VIN at TP1 on USB alone while WiFi transmits. |
| 10 | Cable pulled and plugged in again | C28 discharges through R27 and R28 with a time constant of about 0.24 s. A cable that is plugged in again within about a second finds Q1 still on, so the soft start does not act. The electronic fuse then holds the charging current at 0.51 A, for 2 ms at 12 V and 4 ms at 20 V, against the 0.5 s it allows. What remains is the charging of C30 and C31 ahead of the fuse: 4 A at 12 V and 7 A at 20 V, for a few microseconds, at every plug-in. The fuse's input rings to 19 V on a 12 V bus and to 33 V on a 20 V bus. It is rated for 60 V, and each of the two capacitors sees half. |
| 11 | D13, R36, TP4 | Found on 2027-01-01. With MasterBus powering the board, D13 is reverse biased and leaks into USB_ISO_5V. The converter's output only sources current, so without a load nothing held the net down, and it could drift toward the bus voltage, up to 20 V. B5819W allows 1 mA of leakage at 40 V. R36 is now fitted with 2.2 kohm, which holds the net at 2.2 V or less. Measure TP4, labelled ISO5V, with only MasterBus connected to confirm it. |

### Firmware against hardware

| Function | Hardware | ESPHome configuration | Result |
|---|---|---|---|
| MasterBus CAN | GPIO20 TX, GPIO21 RX, TCAN3414 | `esp32_can`, 250 kbit/s | Match |
| Inverter CAN | GPIO22 TX, GPIO23 RX, ISO7721, TCAN3414 | `esp32_can`, 500 kbit/s | Match |
| Two CAN buses | ESP32-C6 has two TWAI controllers | ESPHome gives each `esp32_can` the next free controller | Works, no setting needed |
| Log and flashing | GPIO16 TX, GPIO17 RX, ISO7741, CP2102N | `logger` on UART0 | Match |
| LEDs | GPIO18, 19 and 7, active high, 1.4 mA | `status_led` and two `gpio` outputs, not inverted | Match |
| Contactor sensors | GPIO2, 3 and 6, ADC1 channels 2, 3 and 6 | `adc` at 12 dB, threshold 1.0 V | Match, see below |
| MasterBus supply voltage | GPIO4, ADC1 channel 4, through 100 kohm and 10 kohm | `adc` at 12 dB, multiplied by 11 | Added after the review |
| Boot | GPIO8 pulled up, GPIO9 on its internal pull-up, EN with 10 kohm and 1 uF | | EN rises 14 ms after the rail, 50 us needed |

- The sensor inputs float until the pull-down resistors R10, R16 and R22 are fitted by hand. Until
  then the three contactor sensors report noise. With the phototransistor as planned, 47 kohm gives
  1.0 V at about 20 uA and saturates near 70 uA. 10 kohm gives 1.0 V at 100 uA.
- ESP-IDF turns the pad's pull resistors off when a pin is used by the ADC, so the internal pull-down
  cannot replace the resistor.
- The firmware could not measure the input voltage, so a sagging MasterBus supply was only seen as a
  reboot. Added after the review: R44 and R45 divide the voltage after the fuse by 11 to GPIO4, with
  C29 at the pin. 6 V gives 0.55 V, 12 V gives 1.09 V and 20 V gives 1.82 V. At the 38.9 V clamp level
  of SMAJ24A the pin sees 3.5 V through 100 kohm, which is harmless.
- STB on both transceivers is tied low, so the firmware cannot silence a transceiver in hardware.
  `mode: LISTENONLY` does it in software.
- The spare channels GPIO0, 1 and 10 and the free pins GPIO5, 11 and 15 are unused.

### Smaller observations

- The board had no test points. Added after the review: VIN, 3V3, GND, ISO5V, EN, IO9, INV3V3 and
  INVGND, which cover the measurements above except number 6.
- The inverter domain has no path to bleed off static charge. That follows from the requirement that
  it floats. A 1 Mohm resistor across the barrier is a common addition if it ever causes trouble.
- The CAN lines have no external protection or filtering. TCAN3414 itself withstands 58 V and 10 kV
  contact discharge on its bus pins.
- There was no reset or boot button, so the auto-program circuit and a power cycle were the only ways
  to reset the ESP. Added after the review: SW1 on EN and SW2 on GPIO9. The pads of TS-1187A were
  checked against its drawing.
- L1 is 6.8 uH, the value in the datasheet's table for 3.3 V at the regulator's 500 kHz. It gives 0.70 A
  of ripple at 12 V. At the full 2 A the peak is at most 2.5 A, below the 2.88 A the inductor is rated
  for. At the board's real load the peak is about 0.9 A. Until 2027-01-02 the board had AP63203WU, the
  fixed 1.1 MHz type, with 4.7 uH.

## Checked against the datasheets

Pin numbers were read from each manufacturer's pin table or drawing and compared with the netlist.

| Part | Checked | Result |
|---|---|---|
| U1 ESP32-C6-WROOM-1-N8 | All 29 pins, strapping pins, EN timing, 0.5 A supply | Match. GPIO15 is ignored with default eFuses, and GPIO4 and 5 only matter for SDIO |
| U2, U9 TCAN3414DR | Pins, 3.0 to 3.6 V supply, SHDN and STB low for normal mode, dominant time-out 1.2 ms | Match. An unpowered board leaves the bus alone, 5 uA leakage |
| U3 AP63200WU-7 | Pins, FB to the divider R51 over R52 with C33 across R51, EN to the input, 100 nF boot capacitor, 6.8 uH, 2 x 22 uF | Match. 75 kohm over 24 kohm gives 3.30 V from the 0.8 V reference. The datasheet's table has 196 kohm over 62 kohm with 100 pF, which gives 3.33 V |
| U4 USBLC6-2SC6 | Pins | Match |
| U5 CP2102N-A02-GQFN24 | All 24 pins, bus-powered wiring, 22 k and 47 k divider, 1 kohm on RSTb | Match |
| U6 ISO7741DWR | Pins, channel directions, both enables, default high | Match |
| U7 B0505S-2WR3 | Pins 1 Vin, 2 GND, 4 0 V, 6 +Vo, capacitors | Match |
| U8 ISO7721DR | Pins, channel directions, default high | Match |
| U10 B0305S-1WR3 | Pins 1 -Vin, 2 +Vin, 3 -Vo, 4 +Vo, capacitors | Match. The 1 W and 2 W parts have opposite input pins, and both symbols are right |
| U10 minimum load | 20 mA needed | R42, the transceiver, the isolator and the LDO draw about 21 mA |
| U11 SPX3819M5-L-3-3 | Pins, EN to the input, 16 V maximum | Match |
| U12 TPS26621DRCR | All 10 pins and the exposed pad, RTN kept apart from GND, both dividers and the limit resistor returned to RTN, SHDN, FLT and dVdT open, 0.1 to 1 uF at the input, the DRC0010J land pattern | Match. Added on 2027-01-02. RTN was a track and the exposed pad at first, where the datasheet asks for a plane or an island: it now has an island on each outer layer |
| Q1 AO3401A | Gate, source, drain, 12 V gate limit behind the 10 V Zener | Match |
| Q2, Q3 MMBT3904 | Base, emitter, collector | Match |
| J1, J5, J6 | Footprint pad numbers and positions against the drawing | Match |
| MasterBus pinout | Against the notes from the installation | Match |
| Termination | 120 ohm on the inverter port through JP4, open JP1 on MasterBus | Match. A fourth terminator still leaves 1.1 V dominant, above the 0.9 V threshold |

The datasheets for U7, U10, D5 to D10, D14 and the USB fuse come from the manufacturers of the LCSC parts,
not from the original part's maker.

## Tools

| Tool | Result |
|---|---|
| `kicad-cli` ERC | 0 violations, before and after the change |
| `kicad-cli` DRC with schematic parity | After the change: 0 unconnected, 0 parity issues, and the two known footprint differences for U1 and J4 |
| Schematic analyzer | 0 errors, 4 warnings. All four follow from the design: the inverter port has no ground connection with Growatt's wiring, and the USB fuse sits between the connector and its capacitors and protection |
| Generated SPICE benches | 15 pass, 5 informative, 0 fail |
| `sim/run.py` | Figures quoted above |
| Board analyzer, EMC and thermal checks | Run, not reviewed here. They reported no fiducials, no test points and parts close to the board edge. Test points have since been added |

## Not done

- The buck's loop stability, the isolated converters and the LDO were not simulated. No models are
  published for them.
- The models in `sim/models.lib` are fitted to datasheet figures. Source resistance, cable inductance
  and converter output resistance are assumptions.
- The firmware was compiled but not run. Nothing was sent on MasterBus.
- Component lifecycle and stock were not checked again.
- The layout was not reviewed. The parts added and moved for findings 1, 2 and 4 pass the design
  rules, and nothing else on the board was moved. The parts added on 2027-01-01 pass them too. Ten
  ground stitching vias were removed to make room for them.
- The wire pads JP5 came after the review, and the nets of the inverter domain were renamed from
  `GW` to `INV`. The isolated area is unchanged. To keep 3 mm free around the pads for a soldering
  iron, the transceiver was turned and moved beside the isolator, the termination parts were put in
  a row along the isolation gap, the regulator of the isolated rail moved beside the connector with
  its capacitor and load resistor, and the two test points moved to the board edge. The decoupling
  capacitors of the transceiver and of the isolator moved with them and stay at their supply pins.
  The electrical and design rule checks pass. With wires to pins 4 and 5 the circuit is the one
  reviewed here. The pair no longer runs side by side on the board: from the transceiver to the
  connector CAN_H is about 33 mm and CAN_L about 49 mm, wires included, a difference of about
  0.1 ns against a 2 us bit. The tracks of unused pins, up to 31 mm, hang on the cable's unused
  wires and not on the bus.
