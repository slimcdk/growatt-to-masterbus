* Power input stage, shared by power_input.cir and power_replug.cir
*
* From the source's resistance to the buck as a constant-power load. The deck that includes this file
* defines the source Vsrc on node src, the load power as a voltage on node pwr, and the parameter vsrc.

.param rsrc=0.5       $ source and cable resistance
.param lsrc=2u        $ cable inductance
.param rfuse=0.6      $ F1: 0.25 ohm new, up to 1.5 ohm after a trip
.param r27=100k
.param r28=100k
.param c6=100n        $ gate to drain, sets the slope
.param c28=4.7u       $ gate to source, holds Q1 off while the source steps up. 1p for a board without it
.param c7=100u

Rsrc  src n1 {rsrc}
Lsrc  n1 n2 {lsrc}
Rdamp n1 n2 50
Rfuse n2 fz {rfuse}
D11   0 fz DTVS
D12   fz vs DSCH
* MasterBus voltage monitor to GPIO4. It sits ahead of D12 and loads only the MasterBus source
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

* AP63203: starts above 3.5 V, stops below 3.06 V, 4 ms soft start, 88 % efficiency assumed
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
