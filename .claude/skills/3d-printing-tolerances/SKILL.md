---
name: 3d-printing-tolerances
description: Production Design for Additive Manufacturing (DfAM) rules for FDM, SLA, and SLS 3D printing including per-side vs. diametral clearance gaps, 45-degree overhang limits, wall perimeters, M2 to M5 brass heat-set insert boss dimensions, elephant-foot bottom chamfers, and anisotropic load-path print orientation. Use when designing 3D-printed enclosures, brackets, jigs, or print-in-place assemblies.
---

# 3D Printing Tolerances & DfAM Engineering Skill (FDM / SLA / SLS)

3D printers do not hold CNC tolerances, and printed parts are strongly anisotropic. Apply these process-specific clearances, overhang limits, insert boss tables, and orientation rules so printed parts assemble on the first build without filing or delamination.

---

## 1. Process Clearance Gaps (Per-Side vs. Diametral)

> **Critical Convention:** Always specify whether a clearance is **per-side (radial)** or **total (diametral = 2 × per-side)**. Designing a `0.2 mm` diametral gap on FDM leaves only `0.1 mm` per side, which fuses solid.

| Fit Class | FDM (`0.4 mm` Nozzle, `0.2 mm` Layer) | SLA / MSLA (`0.05 mm` Resin) | SLS / MJF (`PA12` Nylon) | Typical Application |
| :--- | :---: | :---: | :---: | :--- |
| **Tight / Press Fit** | `0.05 – 0.15 mm` per side (`0.10 – 0.30 mm` Ø) | `0.05 mm` per side (`0.10 mm` Ø) | `0.10 mm` per side (`0.20 mm` Ø) | Bearing outer race, hex nut trap, permanent alignment pin. |
| **Slip / Assembly Fit** | **`0.20 – 0.30 mm` per side** (`0.40 – 0.60 mm` Ø) | **`0.10 – 0.15 mm` per side** (`0.20 – 0.30 mm` Ø) | `0.20 – 0.25 mm` per side (`0.40 – 0.50 mm` Ø) | Lid-to-base enclosure lip, removable covers, bolted sliding brackets. |
| **Free Moving / Hinge** | **`0.40 – 0.50 mm` per side** (`0.80 – 1.00 mm` Ø) | `0.20 – 0.25 mm` per side (`0.40 – 0.50 mm` Ø) | `>= 0.50 mm` per side (`>= 1.00 mm` Ø) | Print-in-place hinges, planetary gears, captive sliders (SLS needs powder escape holes `>= Ø4 mm`). |

### Hole Undersizing Compensation (FDM)
- Vertical circular bores on FDM shrink inward by **`0.10 – 0.20 mm`** on diameter due to filament pull around tight radii.
- For **M3–M6 through-clearance holes** on FDM, add `+0.2 mm` to ISO 273 Medium clearance (e.g., model **`Ø3.6 mm`** for an M3 free bolt pass, **`Ø4.7 mm`** for M4, **`Ø5.7 mm`** for M5).

---

## 2. Overhangs, Bridges & Teardrop Holes (`45°` Rule)

1. **45° Overhang Limit (FDM):** Features angled `<= 45°` from vertical (i.e., `>= 45°` above the build plate) print cleanly without support scars. Overhangs `> 45°` require supports or geometric redesign.
2. **Bottom-Edge Chamfers Instead of Fillets:** Never put a curved fillet touching the build plate—the bottom tangent starts near `0°` horizontal, causing curling and rough drooping surfaces. Replace bottom fillets with **`45°` chamfers** (or a `0.6 mm x 45°` chamfer transitioning into a fillet).
3. **Horizontal Holes on Vertical Walls:** Circular horizontal holes sag at the top 12 o'clock arch. Convert non-critical horizontal bores into **teardrop profiles** (tangential `45°` roof lines meeting at an upper peak) or **diamond/hex profiles** for support-free dimensional accuracy.
4. **Bridging Limits (FDM):** Keep unsupported straight horizontal bridges `<= 15 – 20 mm` in PLA/PETG (`<= 10 mm` in ABS/ASA/PA). For counterbored vertical holes facing downward (unsupported overhanging flat step), add a **`0.2 mm` (1-layer) sacrificial membrane** or **2-layer rectangular bridge step** (`0.4 mm` thick) across the counterbore transition so the inner bore prints onto straight bridges instead of mid-air circles.

---

## 3. Wall Perimeters, Shell Multiples & Minimum Features

| Parameter | FDM (`0.4 mm` Nozzle) | SLA / MSLA | SLS / MJF (`PA12`) |
| :--- | :---: | :---: | :---: |
| **Absolute Min Wall Thickness** | `0.84 mm` (2 perimeters) | `0.6 mm` (supported) / `1.0 mm` (free) | `0.8 mm` (`1.0 mm` recommended) |
| **Recommended Structural Wall** | **`1.6 – 2.4 mm`** (4–6 perimeters) | `1.5 – 2.0 mm` | `1.5 – 2.5 mm` |
| **Wall Sizing Formula** | Integer multiple of extrusion width (`n × 0.42 mm` or `n × 0.45 mm`) | Any continuous thickness | `>= 1.2 mm` for snap/load walls |
| **Infill vs. Perimeters Rule** | **Add wall perimeters (3–5 walls) before raising infill above 20–25%** (gyroid/cubic) | Hollow parts (`>= 2.0 mm` wall) MUST include `>= Ø3 mm` resin drain/vent holes | Hollow parts MUST include `>= Ø5 mm` powder escape holes |
| **Embossed / Debossed Text** | Min stroke `0.6 mm`, depth `0.6 mm` (`>= 1.0 mm` on vertical walls) | Min stroke `0.3 mm`, depth `0.3 mm` | Min stroke `0.6 mm`, depth `0.5 mm` |

---

## 4. Brass Heat-Set Insert Boss Dimensions (M2 – M5)

Never thread machine screws directly into FDM/SLA plastic for repeated assembly. Use standard tapered knurled brass heat-set inserts (Ruthex / CNC Kitchen / McMaster-Carr standard series) installed at `200–220 °C` (PLA), `230–250 °C` (PETG), or `260–280 °C` (ABS/ASA/PA).

| Thread Size | Standard Insert Length (`L_ins`) | Boss Pilot Bore `ØD_hole` | Minimum Boss Outer Diameter (`ØD_boss`) | Minimum Radial Wall Around Bore | Minimum Bore Depth (`L_ins + 1.0 mm`) | Lead-In Chamfer |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **M2** | `4.0 mm` | **`3.2 mm`** | **`6.4 mm`** | `1.6 mm` | `5.0 mm` | `0.4 mm × 45°` |
| **M2.5** | `5.7 mm` | **`4.0 mm`** | **`7.6 mm`** | `1.8 mm` | `6.7 mm` | `0.4 mm × 45°` |
| **M3** | `5.7 mm` | **`4.0 mm`** (`4.2 mm` long) | **`8.0 mm`** | `2.0 mm` | `6.7 mm` | `0.5 mm × 45°` |
| **M4** | `8.1 mm` | **`5.6 mm`** | **`10.0 mm`** | `2.2 mm` | `9.1 mm` | `0.5 mm × 45°` |
| **M5** | `9.5 mm` | **`6.4 mm`** | **`12.0 mm`** | `2.8 mm` | `10.5 mm` | `0.6 mm × 45°` |

### Critical Heat-Set Insert Rules
1. **Verify Datasheet:** Always confirm exact pilot bore diameter against your specific insert SKU (short vs. standard vs. tapered double-knurl).
2. **Pull-Out Direction:** Orient the insert so the bolt pulls the insert **into** the plastic boss (insert installed from the back side whenever possible) rather than pulling it out toward the mating part.
3. **Solid Local Wall:** Specify `>= 4` wall perimeters (or `100%` local infill around bosses) so displaced molten plastic flows cleanly into the knurl undercut grooves rather than collapsing into sparse infill air pockets.
4. **Bottom Clearance:** Bore depth MUST exceed `L_ins + 1.0 mm` (or be through-bored) so molten flash pushed ahead of the insert does not plug the internal threads.

---

## 5. Elephant-Foot Bottom Chamfers

First-layer squish on heated FDM beds ("elephant foot") flares bottom edges outward by `0.15 – 0.35 mm` and shrinks bottom-face bores inward.

- **Mandatory Rule:** Add a **`0.4 mm – 0.6 mm × 45°` chamfer** around **all** bottom-face outer perimeters and bottom-face mating holes/slots.
- For tight mechanical mating faces touching the build plate, `0.5 mm × 45°` eliminates manual deburring while keeping full bed adhesion area.

---

## 6. Print Orientation & Anisotropic Load Paths

FDM parts are **30% to 60% weaker along the Z-axis** (interlayer bond plane) than in the X-Y extrusion plane.

| Load / Feature Type | Correct Orientation | Avoid (Failure Mode) |
| :--- | :--- | :--- |
| **Cantilever Snap-Fits / Clips** | Print **flat in X-Y plane** so filament runs continuously along the flex beam | Printing upright in Z causes instant snap-off along a layer line on first deflection. |
| **L-Brackets & Load Tabs** | Lay on side so continuous X-Y perimeters wrap around the inside corner + generous inner fillet (`R >= 3 mm`) | Standing upright puts bending tension directly across horizontal Z layers at the corner root. |
| **Bolt Clamping / Axial Tension** | Clamp across layers (compression is strong) or orient tensile lugs parallel to X-Y | Never suspend heavy cantilevered loads purely from small Z-axis bosses without gussets or through-bolts. |
| **Circular Bearings / Gears** | Bore axis parallel to **Z-axis** (roundest geometry, no overhang sag) | Horizontal bore axis creates staircase stepping and top-arch ovality. |
| **SLA Cupping Prevention** | Tilt flat surfaces `20° – 45°` and add drain vents near build-plate side | Printing sealed hollow cups parallel to FEP film causes vacuum peel failure and layer shifts. |

---

## Fail-Closed Pre-Release Checklist

- [ ] **Clearances Explicit & Process-Matched:** Per-side clearance gaps set accurately (FDM `0.2–0.3 mm` slip / `0.4–0.5 mm` moving; SLA `0.1–0.15 mm` slip; SLS `>= 0.5 mm` articulated).
- [ ] **Overhangs & Bottom Edges:** No unsupported overhangs `> 45°`; bottom edges have `0.4–0.6 mm × 45°` elephant-foot chamfers instead of build-plate fillets; horizontal holes use teardrops where roundness matters.
- [ ] **Wall Perimeters:** Structural walls `>= 1.6 mm` (FDM) sized as extrusion multiples; hollow SLA/SLS shells include drain/escape holes.
- [ ] **Heat-Set Insert Bosses:** M2–M5 pilot bores, boss ODs, `L_ins + 1.0 mm` depths, and lead-in chamfers match the table above.
- [ ] **Anisotropic Load Path:** Primary tensile, bending, and snap-fit forces align with X-Y filament layers—zero critical Z-tension fracture planes.
