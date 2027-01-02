* Power input stage, shared by power_input.cir and power_replug.cir
*
* From the source's resistance to the buck as a constant-power load. The deck that includes this file
* defines the source Vsrc on node src, the load power as a voltage on node pwr, and the parameter vsrc.

.param rsrc=0.5       $ source and cable resistance
.param lsrc=2u        $ cable inductance
.param efuse=1        $ 1: MasterBus, through the electronic fuse U12. 0: the USB converter, which does not pass it
.param rfuse=0.01     $ series resistance in place of U12 when efuse=0
.param ilim=0.510     $ U12 current limit: 6.636 / R49 in kohm. 0.475 to 0.536 A with the tolerances
.param ron=0.48       $ U12 on resistance: 0.48 ohm typical at 25 C, 0.8 ohm maximum
.param uvr=4.96       $ U12 turns on above this input voltage, set by R46 and R50: 4.80 to 5.16 V
.param uvf=4.55       $ and off below this: 4.44 to 4.76 V
.param cdvdt=0        $ capacitor on the dVdT pin. Without one the output rises 24 V in 0.66 ms
.param cin=0.4u       $ C30 and C31, 1 uF each, in series. About 0.4 uF is assumed to be left at 12 V
.param r27=100k
.param r28=100k
.param c6=100n        $ gate to drain, sets the slope
.param c28=4.7u       $ gate to source, holds Q1 off while the source steps up. 1p for a board without it
.param c7=100u

Rsrc  src n1 {rsrc}
Lsrc  n1 n2 {lsrc}
Rdamp n1 n2 50
* U12, TPS26621: on above uvr and off below uvf, output ramp, current limit, no reverse current
Cin   n2 0 {cin}
Vone2 one2 0 1
Suvlo one2 enf n2 0 SWEF
Renf  enf 0 1k
.model SWEF SW(VT={(uvr+uvf)/2} VH={(uvr-uvf)/2} RON=1 ROFF=1G)
* dVdT pin: 1.98 uA into its capacitance, and the output follows it with a gain of 24.6
Bdv   0 dv I = 1.98u * v(enf) * min(1, max(0, (4.34 - v(dv)) / 0.05))
Cdv   dv 0 {1.34n + cdvdt}
Bdis  dv 0 I = v(enf) < 0.5 ? v(dv) / 13 : 0
Bpass n2 fz I = {efuse} * v(enf) * min({ilim}, max(0, (min(v(n2), 24.6 * v(dv)) - v(fz)) / {ron}))
+ + (1 - {efuse}) * (v(n2) - v(fz)) / {rfuse}
* seconds spent in the current limit, as a voltage. U12 switches off after 0.512 s of it and tries again
* 0.512 s later, which the model leaves out
Blim  0 tl I = {efuse} * v(enf) * ((min(v(n2), 24.6 * v(dv)) - v(fz)) / {ron} > {ilim} ? 1 : 0)
Ctl   tl 0 1
Rtl   tl 0 1G
D11   0 fz DTVS
D12   fz vs DSCH
* MasterBus voltage monitor to GPIO4. It sits behind U12 and ahead of D12, and loads only the MasterBus source
R44   fz mon 100k
R45   mon 0 10k
C29   mon 0 100n

M1    vin g vs AO3401A
R27   g vs {r27}
R28   g 0 {r28}
C6    g vin {c6}
C28   g vs {c28}
D14   g vs DZ10

C7    vin c7e {c7}
Rc7   c7e 0 0.4
* C8 is 10 uF, 50 V. About 6 uF is assumed to be left at 12 V
C8    vin c8e 6u
Rc8   c8e 0 5m
C9    vin 0 100n
* keeps the rail defined before the buck starts: its quiescent current and the capacitors' leakage
Rq    vin 0 500k

* AP63200: starts above 3.5 V, stops below 3.06 V, 4 ms soft start, 88 % efficiency assumed
Vone  one 0 1
Suv   one en vin 0 SWUV
Ren   en 0 1k
.model SWUV SW(VT=3.28 VH=0.22 RON=1 ROFF=1G)
Rss   en ss 10k
Css   ss 0 150n
* the last factor stops the load below 2 V, where the real regulator has long since stopped
Bbuck vin 0 I = v(ss) * v(pwr) / 0.88 / max(v(vin), 2.5) * min(1, max(0, (v(vin) - 2) / 0.5))

* helpers for the measurements
Bvsg  vsg 0 V = v(vs) - v(g)
Brel  rel 0 V = v(vin) / ({vsrc} - 0.4)
