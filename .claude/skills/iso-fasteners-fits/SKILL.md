---
name: iso-fasteners-fits
description: Exact ISO 261, ISO 273, ISO 4762 (M1.6 to M24) cutting and forming tap drill tables, Close/Medium/Free clearance holes, socket head cap screw counterbores, minimum thread engagement by material, and ISO 286 H7/g6 sliding & H7/p6 bearing press-fit limits. Use whenever sizing metric fasteners, tapped holes, counterbores, dowel pins, shafts, or bearing housings.
---

# ISO Fasteners, Threads & Shaft-Hole Fits (M1.6 – M24)

Never guess tap drill diameters, counterbore depths, or press-fit tolerances. Use the exact ISO tables below, and verify edge cases interactively with the [ZeroPart ISO Thread Calculator](https://zeropart.dev/tools/iso-thread-calculator).

---

## 1. ISO Metric Coarse Threads, Tap Drills, Clearance Holes & SHCS Counterbores

Standards referenced: **ISO 261** (coarse pitch), **ISO 273** (clearance holes: Fine/Close, Medium, Coarse/Free), **ISO 4762 / DIN 912** (socket head cap screw head dimensions), and **DIN 974-1** (counterbore diameters & depths). All dimensions in **millimeters (`mm`)**.

| Size | Pitch `P` | Cutting Tap Drill (~75% Thread) | Forming Tap Drill (~65–70% Thread) | Clearance: Close (Fine) | Clearance: Medium (Default) | Clearance: Free (Coarse) | SHCS Head `Ød_k` (max) | SHCS Head `k` (max) | Counterbore `ØD_cb` (DIN 974-1) | Counterbore Depth `h_cb` (Flush+) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **M1.6** | `0.35` | `1.25` | `1.45` | `1.7` | `1.8` | `2.0` | `3.0` | `1.6` | `3.5` | `1.8` |
| **M2** | `0.40` | `1.60` | `1.80` | `2.2` | `2.4` | `2.6` | `3.8` | `2.0` | `4.4` | `2.2` |
| **M2.5** | `0.45` | `2.05` | `2.30` | `2.7` | `2.9` | `3.1` | `4.5` | `2.5` | `5.4` | `2.7` |
| **M3** | `0.50` | `2.50` | `2.75` | `3.2` | `3.4` | `3.6` | `5.5` | `3.0` | `6.0` (`6.5` std) | `3.4` |
| **M4** | `0.70` | `3.30` | `3.65` | `4.3` | `4.5` | `4.8` | `7.0` | `4.0` | `8.0` | `4.4` |
| **M5** | `0.80` | `4.20` | `4.60` | `5.3` | `5.5` | `5.8` | `8.5` | `5.0` | `10.0` | `5.4` |
| **M6** | `1.00` | `5.00` | `5.50` | `6.4` | `6.6` | `7.0` | `10.0` | `6.0` | `11.0` | `6.4` |
| **M8** | `1.25` | `6.80` | `7.40` | `8.4` | `9.0` | `10.0` | `13.0` | `8.0` | `15.0` | `8.6` |
| **M10** | `1.50` | `8.50` | `9.25` | `10.5` | `11.0` | `12.0` | `16.0` | `10.0` | `18.0` | `10.6` |
| **M12** | `1.75` | `10.20` | `11.15` | `13.0` | `13.5` | `14.5` | `18.0` | `12.0` | `20.0` | `12.6` |
| **M16** | `2.00` | `14.00` | `15.05` | `17.0` | `17.5` | `18.5` | `24.0` | `16.0` | `26.0` | `16.6` |
| **M20** | `2.50` | `17.50` | `18.80` | `21.0` | `22.0` | `24.0` | `30.0` | `20.0` | `33.0` | `20.6` |
| **M24** | `3.00` | `21.00` | `22.55` | `25.0` | `26.0` | `28.0` | `36.0` | `24.0` | `40.0` | `24.6` |

### Tap Drill Selection Notes
- **Cutting Taps (Standard):** Formula approximation `D_drill = D - P`. Works in all machinable metals and plastics.
- **Forming (Roll) Taps:** Formula approximation `D_drill ≈ D - 0.5 * P`. Produces stronger cold-worked threads with zero chips (great for blind holes in ductile **6061 Aluminum, mild steel, brass, 304 SS**). **Never use forming taps** in brittle materials (cast iron, 7075-T6 thin walls, plastics).
- **Clearance Series Selection:**
  - **Medium (ISO 273):** Default for almost all CNC/sheet-metal bolted assemblies (compensates for `±0.1 mm` positional tolerances).
  - **Close (ISO 273):** Only when tight bolt alignment is required (use dowel pins for true precision location instead of tight bolts!).
  - **Free (ISO 273):** Use for sheet metal bend stackups, welded frames, or long multi-bolt patterns (`> 4` bolts).
- **Washer Clearance:** If adding a DIN 125 flat washer under an SHCS, increase counterbore diameter (`ØD_cb >= washer_OD + 0.5 mm`) and depth (`+ washer_thickness`).

---

## 2. Minimum Thread Engagement by Material

To ensure the steel bolt fails in tension before stripping the internal threads (assuming Property Class 8.8 or 10.9 steel fasteners):

| Parent Part Material | Minimum Full Thread Engagement (`L_e`) | Practical Engineering Rule |
| :--- | :---: | :--- |
| **Carbon / Alloy / Stainless Steel** | **`1.0 * D`** | `1.25 * D` for Class 12.9 high-tensile bolts; apply anti-seize on SS-to-SS to prevent galling. |
| **Cast Iron / Brass / Bronze** | **`1.25 * D – 1.5 * D`** | Avoid roll taps in gray cast iron. |
| **Aluminum Alloys (6061-T6 / 7075-T6)** | **`1.5 * D – 2.0 * D`** | Mandatory **`2.0 * D`** for dynamic loads; install stainless **Helicoil / Keensert** inserts if assembled > 5 times. |
| **Engineering Plastics (POM, Nylon, PEEK)** | **`2.5 * D`** | Strongly prefer **brass heat-set inserts** or through-bolt + locknut for any structural joint. |
| **Carbon Fiber (CFRP)** | **Do Not Tap** | Always use through-bolts with backing washers, bonded inserts, or aluminum standoffs. |

> **Blind Tapped Hole Total Depth Formula:**
> $$L_{\text{drill,cyl}} \ge L_e + 2.5 P \quad (\text{plus } 0.30 \cdot D_{\text{drill}} \text{ for } 118^\circ \text{ drill tip cone})$$
> **Upper Engagement Cap:** Do not specify thread depths `> 3.0 * D`—the first 3–5 threads carry > 75% of axial load, and deep tapping risks snapping taps. Counterbore the upper clearance section if a deep reach is needed.

---

## 3. ISO 286 Hole-Basis Fits (`H7/g6` Sliding & `H7/p6` Press Fit)

Always prefer **Hole-Basis** (`H7` hole, varying shaft letter) so standard catalog `H7` reamers can finish bores while shafts are turned/ground to exact fit limits. Values below are in **micrometers (`µm`, `1 µm = 0.001 mm`)**.

### Precision Sliding / Locational Clearance Fit: **`H7 / g6`**
Use for precision guide pins, slip-fit linear shafts, removable locating dowels, and sliding pistons requiring smooth motion with minimal radial play.

| Nominal Diameter (`mm`) | Hole `H7` (`µm`) | Shaft `g6` (`µm`) | Min Clearance (`µm`) | Max Clearance (`µm`) |
| :--- | :---: | :---: | :---: | :---: |
| `> 3 to 6` | `+12 / 0` | `-4 / -12` | `4` (`0.004 mm`) | `24` (`0.024 mm`) |
| `> 6 to 10` | `+15 / 0` | `-5 / -14` | `5` (`0.005 mm`) | `29` (`0.029 mm`) |
| `> 10 to 18` | `+18 / 0` | `-6 / -17` | `6` (`0.006 mm`) | `35` (`0.035 mm`) |
| `> 18 to 30` | `+21 / 0` | `-7 / -20` | `7` (`0.007 mm`) | `41` (`0.041 mm`) |
| `> 30 to 50` | `+25 / 0` | `-9 / -25` | `9` (`0.009 mm`) | `50` (`0.050 mm`) |
| `> 50 to 80` | `+30 / 0` | `-10 / -29` | `10` (`0.010 mm`) | `60` (`0.060 mm`) |

### Press / Light-Drive Interference Fit: **`H7 / p6`**
Use for permanent dowel pins, bronze bushings, and light-duty hub/shaft assemblies pressed with an arbor press (guaranteed interference in steel/aluminum; note thin aluminum bosses expand and lose hoop retention if OD < `2.0 * ID`).

| Nominal Diameter (`mm`) | Hole `H7` (`µm`) | Shaft `p6` (`µm`) | Min Interference (`µm`) | Max Interference (`µm`) |
| :--- | :---: | :---: | :---: | :---: |
| `> 3 to 6` | `+12 / 0` | `+20 / +12` | `0` (`0.000 mm`) | `20` (`0.020 mm`) |
| `> 6 to 10` | `+15 / 0` | `+24 / +15` | `0` (`0.000 mm`) | `24` (`0.024 mm`) |
| `> 10 to 18` | `+18 / 0` | `+29 / +18` | `0` (`0.000 mm`) | `29` (`0.029 mm`) |
| `> 18 to 30` | `+21 / 0` | `+35 / +22` | `1` (`0.001 mm`) | `35` (`0.035 mm`) |
| `> 30 to 50` | `+25 / 0` | `+42 / +26` | `1` (`0.001 mm`) | `42` (`0.042 mm`) |
| `> 50 to 80` | `+30 / 0` | `+51 / +32` | `2` (`0.002 mm`) | `51` (`0.051 mm`) |

### Rolling Bearing Standard Mounting Fits (Quick Reference)
- **Rotating Inner Ring (Radial Load, standard electric motor / shaft):** Shaft **`k5`** (light/normal load, `Ø <= 100 mm`) or **`m5`** (heavy load); Stationary Housing **`H7`** (allows axial float) or **`J7`** (light transition).
- **Rotating Outer Ring (Idler Pulley / Wheel Hub):** Stationary Shaft **`g6`** or **`h6`**; Rotating Housing **`M7`** or **`N7`** (interference fit so outer race does not creep).
- **Chamfer Lead-In:** Always add a **`0.5 mm – 1.0 mm x 30°` (or `45°`)** lead-in chamfer on both press-fit shafts and housing bores to prevent galling during pressing.

---

## Fail-Closed Pre-Release Checklist

- [ ] **Exact ISO Hole Sizes:** Every tap drill, clearance hole (ISO 273 Medium default), and SHCS counterbore matches the M1.6–M24 table above (not arbitrary rounded guesses).
- [ ] **Thread Engagement Verified:** Steel `>= 1.0D`, Aluminum `>= 1.5D–2.0D`, Plastics `>= 2.5D` (or brass inserts), and never > `3.0D` tapped depth.
- [ ] **Tool Access & Head Clearance:** Counterbore depth exceeds `k_max + 0.2 mm` (plus washer if used), and hex key / socket wrench clearance exists above every fastener.
- [ ] **True Precision Location:** Assemblies needing `< ±0.05 mm` alignment use **2 dowel pins** (`H7/m6` or `H7/p6` press side + `H7/g6` slip side, or 1 round + 1 diamond pin) rather than relying on clearance bolts.
- [ ] **No Bolt-Hole Interference:** Verify fastener head, washer, and nut sweep clearances against adjacent fillets and walls (`0.0 mm³` interference).
