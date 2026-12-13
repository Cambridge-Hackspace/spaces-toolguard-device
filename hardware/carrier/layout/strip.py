"""Take a board back to unplaced, unrouted footprints, to lay it out again.

    python3 layout/strip.py carrier.kicad_pcb

Removes every track, via, zone and board drawing (outline, licence text,
logo), unlocks every footprint and parks them all on the front, beside the
board. Footprints keep their links to the schematic. place.py takes it from
there."""

import sys

import pcbnew

path = sys.argv[1]
b = pcbnew.LoadBoard(path)
# Collected before the first Remove: after one, KiCad 10.0.8 hands back the
# board's containers as untyped SWIG objects.
doomed = [t for t in b.GetTracks()] + [z for z in b.Zones()] + [d for d in b.GetDrawings()]
fps = [f for f in b.GetFootprints()]
for item in doomed:
    b.Remove(item)
for i, f in enumerate(fps):
    f.SetLocked(False)
    if f.IsFlipped():
        f.Flip(f.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    f.SetOrientationDegrees(0)
    f.SetPosition(pcbnew.VECTOR2I_MM(250 + (i % 10) * 12, 100 + (i // 10) * 12))
pcbnew.SaveBoard(path, b)
print("stripped:", len(doomed), "items removed,", len(fps), "footprints parked")
