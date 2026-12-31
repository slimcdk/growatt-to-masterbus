# Schematic review, revision A

Reviewed on 2026-12-31 against commit `f16beae`. The board has not been ordered.

The review covers the electrical connections, the pins and values around every IC against its
datasheet, and what the ESPHome configuration can and cannot do with the hardware. `sim/` holds the
simulations behind the figures quoted here.

## Verdict

Every IC, transistor and connector is wired to the right pins, and the firmware's pin assignment
matches the board. One circuit does not do what it was designed for: the soft start does not limit
the current when a cable is plugged in. Three smaller points are worth changing while the board is
still unordered, and five things should be measured on the first boards.

## Findings

### Change before ordering

| # | Where | Finding | Proposed change |
|---|---|---|---|
| 1 | Q1, C6, R27, R28 | The soft start does not work when a cable is plugged in. C6 sits between gate and drain, so at the voltage step it holds the gate at the empty bulk capacitor's level and Q1 turns fully on. Simulated: 6.2 A peak at 12 V and 11 A at 20 V, with the input rail at 5.6 V after 100 us. It only limits a supply that rises over tens of milliseconds, which is why the USB path, fed by a converter with its own ramp, stays at 0.3 A. On a weak MasterBus supply the plug-in pulls the bus down for the other devices. | Add 4.7 uF, 16 V, from gate to source, across R27. It holds Q1 off through the step, and C6 then sets the slope as intended. Simulated: 0.20 A at 12 V, 0.25 A at 20 V, 0.18 A on USB, across the threshold range of AO3401A. Start-up takes about 50 ms longer on 12 V and 120 to 190 ms on USB. |
| 2 | Q2, C3, U6 | When esptool resets the ESP, Q2 discharges C3 (1 uF) into the isolator's RTS output. Simulated: 17 mA for 0.2 ms, 7 to 25 mA across transistor gain and output strength. ISO7741 allows 15 mA absolute maximum on an output and recommends 2 mA. | Put 470 ohm in series with Q2's collector, for example in place of solder jumper JP2. Simulated: 5 to 7 mA, and EN still reaches 0.2 to 0.3 V, below the 0.83 V reset level. |
| 3 | R26 | 100 ohm in 0603 is rated 100 mW. A shorted sensor cable puts 109 mW in it for as long as the short lasts. | Use an 0805 or 1206 part, or 150 ohm. |
| 4 | C8 | 10 uF, 25 V, X5R in 0805 on the input rail. The bus may reach 20 V and SMAJ24A clamps at up to 38.9 V. At 12 V the part keeps roughly a third of its capacitance, while the regulator's table asks for 10 uF. | 10 uF, 50 V, X7R in 1206. C7 (35 V) and C9 (50 V) are fine. |

### Measure on the first boards

| # | Where | What the review predicts |
|---|---|---|
| 5 | USB serial port | The ESP resets when DTR and RTS differ for more than about 0.1 ms: EN stays at 3.1 V for 10 us, drops to 1.7 V for 100 us and resets at 1 ms. The Linux driver changes both lines in one request when a port is opened or closed, which is safe. A program that changes them one after the other, which is how pyserial applies a setting of its own, resets the ESP. No choice of resistor and capacitor passes both this and esptool's reset, so the answer is how the Pi opens the port, or cutting JP2. |
| 6 | USB_5V at plug-in | 5.3 V peak with a 1 m cable and a typical fuse. 5.7 to 5.8 V with a new fuse at its lowest resistance and a short, thick cable. 6.3 V if the ceramic capacitors keep only 3 uF. CP2102N allows 5.8 V on VREGIN, and both converter datasheets say hot-plugging is not supported. If the peak is high, add a 22 uF electrolytic or tantalum capacitor on USB_5V. |
| 7 | MasterBus at low voltage | At 12 V the board runs behind 5 ohm of source resistance. At 6 V it runs behind 2 ohm, with the rail at 4.7 V in WiFi bursts, and browns out behind 5 ohm, with the rail at 2.9 V against the regulator's 3.06 V lockout. This is open question 2 in the requirements. |
| 8 | U11, C27 | SPX3819's datasheet names tantalum and aluminium output capacitors and says nothing about ceramic ones. C27 is a 10 uF ceramic. Look at GW_3V3 with an oscilloscope, loaded and unloaded. |
| 9 | USB as the only supply | The input rail sits at 4.5 V in WiFi bursts, 4.2 V from a 4.75 V port. Q1 then has only 2.3 V of gate drive, which AO3401A is specified for. The converter delivers 0.38 to 0.41 A in bursts against its 0.4 A rating. |

### Firmware against hardware

| Function | Hardware | ESPHome configuration | Result |
|---|---|---|---|
| MasterBus CAN | GPIO20 TX, GPIO21 RX, TCAN3413 | `esp32_can`, 250 kbit/s | Match |
| Growatt CAN | GPIO22 TX, GPIO23 RX, ISO7721, TCAN3413 | `esp32_can`, 500 kbit/s | Match |
| Two CAN buses | ESP32-C6 has two TWAI controllers | ESPHome gives each `esp32_can` the next free controller | Works, no setting needed |
| Log and flashing | GPIO16 TX, GPIO17 RX, ISO7741, CP2102N | `logger` on UART0 | Match |
| LEDs | GPIO18, 19 and 7, active high, 1.4 mA | `status_led` and two `gpio` outputs, not inverted | Match |
| Contactor sensors | GPIO2, 3 and 6, ADC1 channels 2, 3 and 6 | `adc` at 12 dB, threshold 1.0 V | Match, see below |
| Boot | GPIO8 pulled up, GPIO9 on its internal pull-up, EN with 10 kohm and 1 uF | | EN rises 14 ms after the rail, 50 us needed |

- The sensor inputs float until the pull-down resistors R10, R16 and R22 are fitted by hand. Until
  then the three contactor sensors report noise. With the phototransistor as planned, 47 kohm gives
  1.0 V at about 20 uA and saturates near 70 uA. 10 kohm gives 1.0 V at 100 uA.
- ESP-IDF turns the pad's pull resistors off when a pin is used by the ADC, so the internal pull-down
  cannot replace the resistor.
- The firmware cannot measure the input voltage. A divider from the input rail to GPIO4 or GPIO5
  would let it report a sagging MasterBus supply, which is otherwise only seen as a reboot.
- STB on both transceivers is tied low, so the firmware cannot silence a transceiver in hardware.
  `mode: LISTENONLY` does it in software.
- The spare channels GPIO0, 1 and 10 and the free pins GPIO4, 5, 11 and 15 are unused.

### Smaller observations

- The board has no test points. Pads on the input rail, 3.3 V, EN, GPIO9, GW_3V3 and USB_ISO_5V would
  make the measurements above much easier.
- The Growatt domain has no path to bleed off static charge. That follows from the requirement that
  it floats. A 1 Mohm resistor across the barrier is a common addition if it ever causes trouble.
- The CAN lines have no external protection or filtering. TCAN3413 itself withstands 58 V and 10 kV
  contact discharge on its bus pins.
- There is no reset or boot button. The auto-program circuit and a power cycle are the only ways to
  reset the ESP.
- 4.7 uH against the recommended 3.9 uH gives 1.0 A of ripple at 12 V. At the full 2 A the peak is at most
  2.8 A, below the inductor's 3.1 A. At the board's real load the peak is about 1.3 A.

## Checked against the datasheets

Pin numbers were read from each manufacturer's pin table or drawing and compared with the netlist.

| Part | Checked | Result |
|---|---|---|
| U1 ESP32-C6-WROOM-1-N8 | All 29 pins, strapping pins, EN timing, 0.5 A supply | Match. GPIO15 is ignored with default eFuses, and GPIO4 and 5 only matter for SDIO |
| U2, U9 TCAN3413DR | Pins, 3.0 to 3.6 V supply, VIO, STB low for normal mode, dominant time-out 1.2 ms | Match. An unpowered board leaves the bus alone, 5 uA leakage |
| U3 AP63203WU-7 | Pins, FB to the output, EN to the input, 100 nF boot capacitor, 2 x 22 uF | Match, apart from the inductor value already noted in the requirements |
| U4 USBLC6-2SC6 | Pins | Match |
| U5 CP2102N-A02-GQFN24 | All 24 pins, bus-powered wiring, 22 k and 47 k divider, 1 kohm on RSTb | Match |
| U6 ISO7741DWR | Pins, channel directions, both enables, default high | Match |
| U7 B0505S-2WR3 | Pins 1 Vin, 2 GND, 4 0 V, 6 +Vo, capacitors | Match |
| U8 ISO7721DR | Pins, channel directions, default high | Match |
| U10 B0305S-1WR3 | Pins 1 -Vin, 2 +Vin, 3 -Vo, 4 +Vo, capacitors | Match. The 1 W and 2 W parts have opposite input pins, and both symbols are right |
| U10 minimum load | 20 mA needed | R42, the transceiver, the isolator and the LDO draw about 21 mA |
| U11 SPX3819M5-L-3-3 | Pins, EN to the input, 16 V maximum | Match |
| Q1 AO3401A | Gate, source, drain, 12 V gate limit behind the 10 V Zener | Match |
| Q2, Q3 MMBT3904 | Base, emitter, collector | Match |
| J1, J5, J6 | Footprint pad numbers and positions against the drawing | Match |
| MasterBus pinout | Against the notes from the installation | Match |
| Termination | 120 ohm on Growatt through JP4, open JP1 on MasterBus | Match. A fourth terminator still leaves 1.1 V dominant, above the 0.9 V threshold |

The datasheets for U7, U10, D5 to D10 and the fuses come from the manufacturers of the LCSC parts,
not from the original part's maker.

## Tools

| Tool | Result |
|---|---|
| `kicad-cli` ERC | 0 violations |
| Schematic analyzer | 0 errors, 4 warnings. All four follow from the design: the Growatt port has no ground pin, and the USB fuse sits between the connector and its capacitors and protection |
| Generated SPICE benches | 15 pass, 5 informative, 0 fail |
| `sim/run.py` | Figures quoted above |
| Board analyzer, EMC and thermal checks | Run, not reviewed here. They report no fiducials, no test points and parts close to the board edge |

## Not done

- The buck's loop stability, the isolated converters and the LDO were not simulated. No models are
  published for them.
- The models in `sim/models.lib` are fitted to datasheet figures. Source resistance, cable inductance
  and converter output resistance are assumptions.
- The firmware was compiled but not run. Nothing was sent on MasterBus.
- Component lifecycle and stock were not checked again.
- The layout was not reviewed.
