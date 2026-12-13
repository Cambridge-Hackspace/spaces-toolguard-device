"""Stitch the two GND pours together with vias.

    python3 layout/stitch.py carrier.kicad_pcb

A via goes wherever both pours are solid for 0.45 mm around it: on a 5 mm
grid, and every 3 mm in a ring 2 mm in from the edge, never closer than 2 mm
to another and never inside a rule area (the RC522 antenna keep-out). Run it
once, on a routed and poured board: a second run adds more."""

import math
import sys

import pcbnew

mm, MM = pcbnew.FromMM, pcbnew.ToMM
path = sys.argv[1]
b = pcbnew.LoadBoard(path)
gnd = b.FindNet("GND")
zones = {z.GetLayer(): z for z in b.Zones() if z.GetNetname() == "GND" and not z.GetIsRuleArea()}
keepouts = [z for z in b.Zones() if z.GetIsRuleArea()]
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
edge = b.GetBoardEdgesBoundingBox()
VIA, DRILL, MARGIN = 0.6, 0.3, 0.45   # via diameter, drill, solid copper needed around it


def solid(p):
    r = VIA / 2 + MARGIN
    pts = [p] + [pcbnew.VECTOR2I(p.x + int(mm(r) * math.cos(a)), p.y + int(mm(r) * math.sin(a)))
                 for a in [k * math.pi / 4 for k in range(8)]]
    return all(z.HitTestFilledArea(layer, q) for layer, z in zones.items() for q in pts)


cands = []
x0, y0, x1, y1 = MM(edge.GetLeft()), MM(edge.GetTop()), MM(edge.GetRight()), MM(edge.GetBottom())
step = 5.0
x = x0 + 2.5
while x < x1 - 1:
    y = y0 + 2.5
    while y < y1 - 1:
        cands.append((round(x, 2), round(y, 2)))
        y += step
    x += step
ring = 2.0   # around the edge, every 3 mm
for t in [i * 3.0 for i in range(int((x1 - x0) / 3) + 1)]:
    cands += [(round(x0 + t, 2), y0 + ring), (round(x0 + t, 2), y1 - ring)]
for t in [i * 3.0 for i in range(int((y1 - y0) / 3) + 1)]:
    cands += [(x0 + ring, round(y0 + t, 2)), (x1 - ring, round(y0 + t, 2))]

placed = []
for c in sorted(set(cands)):
    p = pcbnew.VECTOR2I(mm(c[0]), mm(c[1]))
    if any(k.Outline().Contains(p) for k in keepouts):
        continue
    if any(math.dist(c, q) < 2.0 for q in placed):
        continue
    if not solid(p):
        continue
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(p)
    v.SetWidth(mm(VIA))
    v.SetDrill(mm(DRILL))
    v.SetNet(gnd)
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    b.Add(v)
    placed.append(c)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(path, b)
print("vias added:", len(placed))
