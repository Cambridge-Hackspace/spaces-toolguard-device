"""Tidy the reference labels on the silkscreen.

    python3 layout/silk.py [REF ...]

Labels of surface-mount parts go to the Fab layer: the fab places those from
the pick-and-place file, and on the silkscreen they only collide. Labels of
through-hole parts stay, since those are the ones soldered by hand. Each REF
named is then moved to the nearest spot clear of pads and other silkscreen
(the carrier needed this for K1 K2 J9 J10). Run from hardware/carrier.

Where a named label was before does not count: it is placed as if it had
never been placed, in the order of the references, so the same board always
gets the same labels. (Until 2026-12-13 a label's own old spot was an
obstacle to it, and each rebuild moved K1's to wherever the last had not
put it.)"""

import sys

import pcbnew

mm, MM = pcbnew.FromMM, pcbnew.ToMM
BOARD = "carrier.kicad_pcb"
b = pcbnew.LoadBoard(BOARD)
edge = b.GetBoardEdgesBoundingBox()
targets = sys.argv[1:]
GAP = mm(0.25)
absent = set(targets) - {f.GetReference() for f in b.GetFootprints()}
assert not absent, f"not on the board: {sorted(absent)}"

moved = 0
for f in b.GetFootprints():
    tht = any(p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH for p in f.Pads())
    if not tht and "MountingHole" not in f.GetFPIDAsString():
        f.Reference().SetLayer(pcbnew.B_Fab if f.IsFlipped() else pcbnew.F_Fab)
        moved += 1
print("labels on the Fab layer:", moved)


placed = set()


def boxes(side_silk, side_cu):
    """What a label on this side must keep clear of. A named label counts
    only once this run has placed it."""
    out = []
    for f in b.GetFootprints():
        for p in f.Pads():
            if p.IsOnLayer(side_cu):
                bb = p.GetBoundingBox()
                bb.Inflate(GAP)
                out.append(bb)
        for g in f.GraphicalItems():
            if g.GetLayer() == side_silk:
                bb = g.GetBoundingBox()
                bb.Inflate(GAP)
                out.append(bb)
        r = f.Reference()
        waiting = f.GetReference() in targets and f.GetReference() not in placed
        if not waiting and r.GetLayer() == side_silk and r.IsVisible():
            bb = r.GetBoundingBox()
            bb.Inflate(GAP)
            out.append(bb)
    for d in b.GetDrawings():
        if d.GetLayer() == side_silk:
            bb = d.GetBoundingBox()
            bb.Inflate(GAP)
            out.append(bb)
    return out


for f in sorted((f for f in b.GetFootprints() if f.GetReference() in targets),
                key=lambda f: f.GetReference()):
    r = f.Reference()
    silk = pcbnew.B_SilkS if f.IsFlipped() else pcbnew.F_SilkS
    cu = pcbnew.B_Cu if f.IsFlipped() else pcbnew.F_Cu
    obs = boxes(silk, cu)
    c = f.GetBoundingBox(False, False).GetCenter()
    inside = pcbnew.BOX2I(edge.GetPosition(), edge.GetSize())
    inside.Inflate(-mm(0.5))
    best = None
    for ang in (0, 90):
        r.SetTextAngleDegrees(ang)
        for dx in range(-80, 81, 5):          # tenths of a mm: up to 8 mm away
            for dy in range(-80, 81, 5):
                pos = pcbnew.VECTOR2I(c.x + mm(dx / 10), c.y + mm(dy / 10))
                r.SetPosition(pos)
                tb = r.GetBoundingBox()
                if not inside.Contains(tb) or any(o.Intersects(tb) for o in obs):
                    continue
                d = dx * dx + dy * dy + (1 if ang else 0)
                if best is None or d < best[0]:
                    best = (d, ang, pos)
    assert best, f"no clear spot for {f.GetReference()}"
    r.SetTextAngleDegrees(best[1])
    r.SetPosition(best[2])
    placed.add(f.GetReference())
    print(f.GetReference(), "->", MM(best[2]), best[1], "deg")
pcbnew.SaveBoard(BOARD, b)
