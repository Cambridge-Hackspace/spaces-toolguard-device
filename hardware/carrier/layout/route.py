"""Route the placed carrier with Freerouting, then pour ground.

    python3 layout/route.py export     # writes layout/work/carrier.dsn
    (run Freerouting on it: layout/README.md)
    python3 layout/route.py import     # reads layout/work/carrier.ses

Run from hardware/carrier with KiCad closed, on a placed board with no
tracks and no ground pours: import adds two new pours every time."""

import os
import sys

import pcbnew

WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work")
BOARD = "carrier.kicad_pcb"
mm = pcbnew.FromMM

os.makedirs(WORK, exist_ok=True)
b = pcbnew.LoadBoard(BOARD)
# Net classes live in carrier.kicad_pro; this puts them on the nets, so the
# export carries the Power and Contacts track widths.
b.SynchronizeNetsAndNetClasses(True)

if sys.argv[1] == "export":
    assert pcbnew.ExportSpecctraDSN(b, f"{WORK}/carrier.dsn"), "DSN export failed"
    print("exported", f"{WORK}/carrier.dsn")
    sys.exit(0)

assert pcbnew.ImportSpecctraSES(b, f"{WORK}/carrier.ses"), "SES import failed"
print("imported routes:", len([t for t in b.GetTracks()]))

# Ground on both layers, filling what the routes leave; the antenna's rule
# area keeps it off the RC522.
gnd = b.FindNet("GND")
edge = b.GetBoardEdgesBoundingBox()
for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
    z = pcbnew.ZONE(b)
    z.SetLayer(layer)
    z.SetNet(gnd)
    z.SetLocalClearance(mm(0.3))
    z.SetMinThickness(mm(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetZoneName(f"GND {'front' if layer == pcbnew.F_Cu else 'back'}")
    o = z.Outline()
    o.NewOutline()
    for x, y in ((edge.GetLeft(), edge.GetTop()), (edge.GetRight(), edge.GetTop()),
                 (edge.GetRight(), edge.GetBottom()), (edge.GetLeft(), edge.GetBottom())):
        o.Append(x, y)
    b.Add(z)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(BOARD, b)
print("saved with ground pours")
