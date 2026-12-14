"""Placement of the ToolGuard carrier: every footprint's position, side and
rotation, the board outline, the RC522 antenna keep-out and the licence text.

    python3 layout/place.py        # from hardware/carrier, with KiCad closed

Needs carrier.net (run carrier.py first), a board that already has that
netlist's footprints (layout/netlist.py), and KiCad 10's pcbnew. Board
coordinates are in mm from the board's top-left corner, as seen from the
FRONT; KiCad's origin offset O is added on the way in.

It moves footprints and leaves tracks alone, so run it on a board with no
routing: see layout/README.md."""

import re

import pcbnew

BOARD = "carrier.kicad_pcb"
O = (100.0, 100.0)
W, H = 88.0, 95.0
mm = pcbnew.FromMM


def P(x, y):
    return pcbnew.VECTOR2I_MM(O[0] + x, O[1] + y)


b = pcbnew.LoadBoard(BOARD)
tag2ref = {}  # from each part's SKiDL Tag field in the netlist

# --- the board has the netlist's parts, each linked to its own ---------------
net = open("carrier.net").read()
comps = {}
for blk in re.split(r"\(comp\s*\n", net)[1:]:
    ref = re.search(r'\(ref "([^"]+)"\)', blk).group(1)
    val = re.search(r'\(value "([^"]*)"\)', blk).group(1)
    fp = re.search(r'\(footprint "([^"]+)"\)', blk).group(1)
    # The part's own UUID, not its sheet path's "/".
    ts = re.findall(r'\(tstamps "([0-9a-f-]{36})"\)', blk)[-1]
    tag = re.search(r'\(name "SKiDL Tag"\) "([^"]+)"', blk).group(1)
    comps[ref] = (val, fp, ts)
    tag2ref[tag] = ref
fps = {f.GetReference(): f for f in b.GetFootprints()}
differ = sorted(set(fps) ^ set(comps))
assert not differ, f"the board and the netlist do not have the same parts ({differ}): run layout/netlist.py"
for ref, (val, fpid, ts) in comps.items():
    assert fps[ref].GetPath().AsString() == "/" + ts, f"{ref}: path differs from the netlist"


def fp(tag):
    return fps[tag2ref[tag]]


def side(f, back):
    if f.IsFlipped() != back:
        f.Flip(f.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)


def pads(f):
    return {p.GetNumber(): (pcbnew.ToMM(p.GetPosition().x) - O[0], pcbnew.ToMM(p.GetPosition().y) - O[1])
            for p in f.Pads()}


def crt(f):
    layer = pcbnew.B_CrtYd if f.IsFlipped() else pcbnew.F_CrtYd
    poly = f.GetCourtyard(layer)
    bb = poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False, False)
    return (pcbnew.ToMM(bb.GetLeft()) - O[0], pcbnew.ToMM(bb.GetTop()) - O[1],
            pcbnew.ToMM(bb.GetRight()) - O[0], pcbnew.ToMM(bb.GetBottom()) - O[1])


def put(tag, x, y, rot=0, back=False):
    f = fp(tag)
    side(f, back)
    f.SetOrientationDegrees(rot)
    f.SetPosition(P(x, y))
    return f


def move_by(f, dx, dy):
    p = f.GetPosition()
    f.SetPosition(pcbnew.VECTOR2I(p.x + mm(dx), p.y + mm(dy)))


def box(tag, left, top, rot=0, back=True):
    """Place by courtyard: its top-left corner at (left, top)."""
    f = fp(tag)
    side(f, back)
    f.SetOrientationDegrees(rot)
    f.SetPosition(P(W / 2, H / 2))
    l, t, _, _ = crt(f)
    move_by(f, left - l, top - t)
    l, t, r, bt = crt(f)
    return r, bt


def row(items, left, top, gap=0.4, back=True):
    """Courtyards side by side, left to right. items: (tag, rot)."""
    x = left
    for tag, rot in items:
        r, _ = box(tag, x, top, rot, back)
        x = r + gap
    return x


def column(items, left, top, gap=0.4, back=True):
    """Courtyards stacked top to bottom. items: (tag, rot)."""
    y = top
    for tag, rot in items:
        _, bt = box(tag, left, y, rot, back)
        y = bt + gap
    return y


EDGE = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}


def on_edge(tag, back, edge, along, inset=0.2):
    """A connector whose plug enters on the side away from its pins, turned so
    that side faces `edge`, its courtyard `inset` from that edge, starting at
    `along` along it. Checked from where the pads and body really land."""
    f = fp(tag)
    side(f, back)
    want = EDGE[edge]
    best = None
    for rot in (0, 90, 180, 270):
        f.SetOrientationDegrees(rot)
        f.SetPosition(P(W / 2, H / 2))
        ps = list(pads(f).values())
        cx, cy = sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps)
        l, t, r, bt = crt(f)
        v = ((l + r) / 2 - cx, (t + bt) / 2 - cy)
        score = v[0] * want[0] + v[1] * want[1]
        if best is None or score > best[0]:
            best = (score, rot)
    f.SetOrientationDegrees(best[1])
    f.SetPosition(P(W / 2, H / 2))
    l, t, r, bt = crt(f)
    if edge == "top":
        move_by(f, along - l, inset - t)
    elif edge == "bottom":
        move_by(f, along - l, (H - inset) - bt)
    elif edge == "left":
        move_by(f, inset - l, along - t)
    else:
        move_by(f, (W - inset) - r, along - t)
    return f


def align(tag, back, pin_a, pin_b, at, direction):
    """Turn so pin_a -> pin_b points along `direction`, with pin_a at `at`."""
    f = fp(tag)
    side(f, back)
    for rot in (0, 90, 180, 270):
        f.SetOrientationDegrees(rot)
        ps = pads(f)
        vx, vy = ps[pin_b][0] - ps[pin_a][0], ps[pin_b][1] - ps[pin_a][1]
        n = (vx * vx + vy * vy) ** 0.5
        if abs(vx / n - direction[0]) < 1e-3 and abs(vy / n - direction[1]) < 1e-3:
            break
    else:
        raise SystemExit(f"{tag}: no rotation gives {pin_a}->{pin_b} along {direction}")
    ps = pads(f)
    move_by(f, at[0] - ps[pin_a][0], at[1] - ps[pin_a][1])
    return f


# --- outline, keep-out, silkscreen: replaced on every run --------------------
# Collected before the first Remove: after one, KiCad 10.0.8 hands back the
# board's containers as untyped SWIG objects, and the script dies on them.
LICENCE = ("ToolGuard", "(c) Cambridge", "github.com/", "spaces-toolguard")
old = [d for d in b.GetDrawings()
       if d.GetLayer() == pcbnew.Edge_Cuts
       or (isinstance(d, pcbnew.PCB_TEXT) and d.GetText().startswith(LICENCE))]
old += [z for z in b.Zones() if z.GetIsRuleArea()]
for item in old:
    b.Remove(item)

outline = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECTANGLE)
outline.SetLayer(pcbnew.Edge_Cuts)
outline.SetStart(P(0, 0))
outline.SetEnd(P(W, H))
outline.SetCornerRadius(mm(3))
outline.SetWidth(mm(0.1))
b.Add(outline)

# The RC522's antenna: no copper, tracks, vias or pour under or near it, on
# either layer. The module sits landscape at the bottom right with its antenna
# end to the right; the keep-out runs from its middle to the board's edges.
KEEP = (41.5, 45.0, W, H)
z = pcbnew.ZONE(b)
z.SetIsRuleArea(True)
ls = pcbnew.LSET()
ls.AddLayer(pcbnew.F_Cu)
ls.AddLayer(pcbnew.B_Cu)
z.SetLayerSet(ls)
for setter in ("SetDoNotAllowTracks", "SetDoNotAllowVias", "SetDoNotAllowZoneFills"):
    getattr(z, setter)(True)
# The RC522's own holes are there: they are bare (NPTH), so pads and
# footprints are allowed. Copper is what detunes the antenna.
z.SetDoNotAllowPads(False)
z.SetDoNotAllowFootprints(False)
z.SetZoneName("RC522 antenna")
o = z.Outline()
o.NewOutline()
for x, y in ((KEEP[0], KEEP[1]), (KEEP[2], KEEP[1]), (KEEP[2], KEEP[3]), (KEEP[0], KEEP[3])):
    o.Append(mm(O[0] + x), mm(O[1] + y))
b.Add(z)


def silk(text, x, y, size=1.0, back=True):
    t = pcbnew.PCB_TEXT(b)
    t.SetText(text)
    t.SetLayer(pcbnew.B_SilkS if back else pcbnew.F_SilkS)
    t.SetPosition(P(x, y))
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(size * 0.15))
    if back:
        t.SetMirrored(True)
    b.Add(t)


# The licence's Source Location, on the board as hardware/README.md promises.
silk("ToolGuard carrier r1", 64.0, 66.0, 1.5)
silk("(c) Cambridge Hackspace  CERN-OHL-S-2.0", 64.0, 70.0, 1.0)
silk("github.com/Cambridge-Hackspace", 64.0, 73.0, 1.0)
silk("spaces-toolguard-device", 64.0, 75.5, 1.0)

# --- FRONT: the panel side -------------------------------------------------
for tag, (x, y) in {"H1": (4, 4), "H2": (84, 4), "H3": (4, 91), "H4": (84, 91)}.items():
    put(tag, x, y)
# The LCD (79.9 x 36.0) centred across the top, y 8..44: holes 75.0 x 30.9.
for tag, (x, y) in {"H_LCD1": (6.5, 10.55), "H_LCD2": (81.5, 10.55),
                    "H_LCD3": (6.5, 41.45), "H_LCD4": (81.5, 41.45)}.items():
    put(tag, x, y)
# The RC522 (60.45 x 39.4) landscape at x 23.55..84, y 47..86.4: header at the
# left end, antenna to the right. Hole centres from the measured pattern.
RC = (23.55, 47.0)
for tag, (x, y) in {"H_RC1": (16.15, 2.55), "H_RC2": (16.15, 36.7),
                    "H_RC3": (53.55, 7.0), "H_RC4": (53.55, 31.9)}.items():
    put(tag, RC[0] + x, RC[1] + y)
# Its header, as measured on a module (the carrier README says how): the row
# of pins 13.65 mm from the two holes at its end, H_RC1 and H_RC2, and the
# SDA pin 7.7 mm in from H_RC1, which is half a millimetre nearer than
# centred between the two. Seen from its component side with the antenna to
# the right, which is how it sits here, the header reads SDA at the top to
# 3.3V at the bottom, so pin 1 (SDA) is highest on the board. check.py holds
# the socket to that order, and to its place against those two holes.
RC_PIN1 = (RC[0] + 16.15 - 13.65, RC[1] + 2.55 + 7.7)
align("J_RC522", False, "1", "8", RC_PIN1, (0, 1))
put("LED_STATUS", 12.0, 52.0)
put("R_STATUS", 12.0, 48.5, 0, True)  # its resistor, on the back
align("J_LCD", False, "1", "4", (17.5, 49.0), (0, 1))  # a 4-wire cable to the backpack

# --- BACK: everything else -------------------------------------------------
# Along the top edge, plugs from above.
on_edge("J_VIN", True, "top", 9.0)
on_edge("J_QWIIC", True, "top", 43.0)
on_edge("J_SENSE", True, "top", 55.5)
on_edge("J_STOP", True, "top", 66.8)
align("J_JOY", True, "1", "8", (23.0, 4.0), (1, 0))  # vertical: the cable plugs in from behind
# USB-C power at the left edge.
on_edge("J_USB", True, "left", 17.5, inset=0.0)
# The XIAO, socketed on the back with its USB-C to the right edge. Seeed's
# footprint: rows 15.24 mm apart; seen from behind (its top), USB up, D0 is
# top-left and 5V top-right. In front coordinates that puts the D0..D6 row at
# +7.62 and the 5V..D7 row at -7.62 from its centre, both starting at the USB
# end (+x). Its centre is 2 mm above the middle of the gap it sits in: the
# nut on the LCD's lower right standoff (H_LCD4, 5.5 mm across flats) comes
# through to this side, and has to clear the D0..D6 socket's body.
XC = (72.5, 28.5)
align("J_XIAO_L", True, "1", "7", (XC[0] + 7.62, XC[1] + 7.62), (-1, 0))
align("J_XIAO_R", True, "1", "7", (XC[0] + 7.62, XC[1] - 7.62), (-1, 0))

# Power: USB in at the left edge, the 7-36 V input at the top left.
B = True
put("F_USB", 11.5, 21.0, 90, B)
put("D_TVS_USB", 16.0, 21.5, 90, B)
put("R_CC1", 11.0, 27.5, 90, B)
put("R_CC2", 13.0, 27.5, 90, B)
put("U_OR_USB", 19.5, 25.5, 0, B)
# Its input capacitor, VBUS_F end towards its input pin.
align("C_USB", True, "1", "2", (16.78, 26.5), (-1, 0))
put("C_5V", 19.5, 29.0, 0, B)
put("D_REV", 12.5, 15.0, 0, B)
put("F_VIN", 19.5, 15.0, 0, B)
put("D_TVS_VIN", 26.0, 15.0, 0, B)
put("C_VIN", 22.5, 19.5, 0, B)
put("U_BUCK", 26.0, 22.5, 0, B)
put("R_SHDN", 22.5, 22.5, 90, B)
put("C_BOOT", 29.5, 21.0, 90, B)
put("D_CATCH", 26.0, 27.0, 0, B)
put("L_BUCK", 35.0, 26.5, 0, B)
put("C_VOUT", 35.0, 32.0, 0, B)
put("R_FB_TOP", 29.5, 31.0, 90, B)
put("R_FB_BOT", 27.5, 31.0, 90, B)
put("U_OR_VIN", 23.5, 31.0, 0, B)
# The XIAO's own ideal diode and its capacitor, under the XIAO (it stands
# 8.5 mm off the board on its sockets), at its 5V and GND pins.
put("U_XIAO_5V", 75.0, 25.2, 0, B)
align("C_XIAO_5V", True, "1", "2", (XC[0] + 7.3, XC[1] - 3.6), (-1, 0))

# I2C: the joystick's expander under its connector, the level shifter and
# pull-ups between the XIAO and the LCD's cable.
put("U_JOY", 46.0, 20.5, 0, B)
put("C_JOY", 36.5, 17.0, 90, B)
put("R_SDA_PU", 52.0, 30.0, 90, B)
put("R_SCL_PU", 54.0, 30.0, 90, B)
put("U_LVL", 45.0, 33.0, 0, B)
put("C_LVL_EN", 40.0, 33.0, 90, B)
put("R_LVL_EN", 38.0, 33.0, 90, B)
put("R_SDA5_PU", 41.0, 38.5, 0, B)
put("R_SCL5_PU", 45.0, 38.5, 0, B)

# The sense input and the stop button, under their terminals, in the band
# between the top edge's connectors (to y 11) and the XIAO's sockets (from
# y 19). The stop button's parts go right of the sense row, its ESD diode
# first, nearest its terminal.
row([("R_SENSE_LED", 0), ("U_SENSE", 0), ("D_SENSE_REV", 90), ("R_SENSE_PU", 90)], 50.5, 11.6)
row([("D_ESD_STOP", 0), ("R_STOP", 0), ("R_STOP_PU", 0), ("C_STOP", 0)], 72.9, 15.1)

# The reader's links and bulk capacitor, beside its header: each pair of
# links level with the header pin it serves (SDA, SCK, MOSI, MISO from the
# top), so no two of the four cross on their way there.
for i, pair in enumerate((("R_RC_I2C_SDA", "R_RC_SPI_CS"), ("R_RC_I2C_A1", "R_RC_SPI_SCLK"),
                          ("R_RC_I2C_A0", "R_RC_SPI_MOSI"), ("R_RC_I2C_SCL", "R_RC_SPI_MISO"))):
    for tag, x in zip(pair, (31.0, 34.5)):
        put(tag, x, RC_PIN1[1] + 2.54 * i, 0, B)
put("C_RC522", 30.0, 54.0, 0, B)

# The two outputs at the bottom left: relays above their terminals.
on_edge("J_K1", True, "bottom", 8.5)
on_edge("J_K2", True, "bottom", 23.0)
_, y = box("K1", 0.8, 58.0, 90)
box("K2", 0.8, y + 0.6, 90)
# Each relay's driver in a column beside it. The second column is turned
# round, so its coil and +5V pads face the channel between the two, where
# the relay's pins are, and not the reader's socket just to its right: with
# them on that side the coil's track had to loop round a socket pin.
for n, x, turn in ((1, 14.6, 0), (2, 19.6, 180)):
    column([(f"Q_K{n}", turn), (f"R_K{n}_GATE", turn), (f"R_K{n}_PD", turn), (f"D_K{n}_FLY", 90),
            (f"LED_K{n}", turn), (f"R_K{n}_LED", turn)], x, 57.5, gap=0.3)

# Fixed by the panel and the modules: locked, so a re-import never moves them.
for tag in ("H1", "H2", "H3", "H4", "H_LCD1", "H_LCD2", "H_LCD3", "H_LCD4",
            "H_RC1", "H_RC2", "H_RC3", "H_RC4", "J_RC522", "LED_STATUS", "J_XIAO_L", "J_XIAO_R"):
    fp(tag).SetLocked(True)

for f in fps.values():
    r = f.Reference()
    if f.GetFPIDAsString().startswith("MountingHole:"):
        r.SetVisible(False)
    else:
        r.SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
        r.SetTextThickness(mm(0.13))

outside = [r for r, f in fps.items()
           if not (0 <= pcbnew.ToMM(f.GetPosition().x) - O[0] <= W and 0 <= pcbnew.ToMM(f.GetPosition().y) - O[1] <= H)]
assert not outside, f"not placed on the board: {outside}"
pcbnew.SaveBoard(BOARD, b)
print("placed", len(fps), "footprints; board", W, "x", H, "mm")
