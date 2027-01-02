# Simulations

SPICE decks for the parts of the board that can be simulated without manufacturer models, and a
script that runs each deck over a set of scenarios.

```bash
sudo apt install ngspice
sim/run.py                 # every deck, a few seconds
sim/run.py power_input     # one deck
```

`run.py` prints one table per deck, with one row per scenario and one column per measurement. Set
`NGSPICE` to the program's path if it is not on `PATH`.

| Deck | Covers | Not covered |
|---|---|---|
| `power_input.cir` | Plug-in current, the electronic fuse, P-channel soft start, bulk capacitor, rail voltage in WiFi bursts on MasterBus and on USB | The buck is a constant-power load with its undervoltage lockout, not a switching model. The fuse is a behavioural model, see below |
| `power_replug.cir` | The same input when the cable is pulled out and plugged in again after a pause | C28 loses capacitance under bias, which the model leaves out. The real part recovers somewhat faster |
| `auto_program.cir` | esptool's reset sequence through Q2 and Q3, EN and GPIO9 timing, the current into the isolator, and what happens when DTR and RTS change at different times | The isolator's propagation delay, 11 ns, is left out |
| `can_levels.cir` | Dominant bus voltage with one to four terminators | Reflections and edge rates |
| `sense_channel.cir` | Sensor voltage against photocurrent for a choice of pull-down | The phototransistor's spectral response to a given LED |
| `usb_hotplug.cir` | Overshoot on `USB_5V` when the cable is plugged in | The converter's own input capacitor, which lowers the peak |

`power_stage.inc` is the input circuit that the two power decks share. Its model of the electronic
fuse U12 has the on and off thresholds, the output ramp, the on resistance, the current limit and the
block against reverse current. It leaves out three things: the switch-off after 0.512 s in the limit
and the retry that follows, the thermal shutdown, and the switch-off above 24.7 V. The decks report
the time spent in the limit as `t_in_limit`, in seconds, to compare with the 0.512 s. The scenarios
named "fuse at its worst" set the limit, the resistance and the thresholds to the unfavourable end
of their tolerances.

`run.py` also prints the buck's inductor ripple and peak current. Those are calculated from the
datasheet's equations.

## Models

`models.lib` holds diode, MOSFET and transistor models fitted to the datasheet figures written beside
each one. The sources' resistance, cable inductance and the converters' output resistance are
assumptions, set as parameters at the top of each deck. A result is only as good as those figures, so
treat it as a prediction to confirm on the first boards.

## Adding a scenario

Each deck declares its parameters as `.param name=value` lines. A scenario in `run.py` is a label and
the parameters it overrides. The script copies the decks to a temporary folder, rewrites those lines
and reads back every `name = value` line that ngspice prints. The scenarios named "without C28" and
"without R43" show the board before those two parts were added. The USB scenarios set `efuse=0`,
because the USB converter's output does not pass the fuse.

## Not simulated

- The buck's control loop, the isolated converters and the LDO: no models are published for them.
- The radio, the firmware and the CAN protocol. The firmware is checked by compiling it, in the
  Build firmware workflow.
