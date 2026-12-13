"""Read back what fab.py wrote, and compare it with the board and the
schematic: the last look at the files before they go to a board house.

    python3 fab.py
    python3 layout/run.py layout/fabcheck.py     # from hardware/carrier

Needs KiCad 10 (pcbnew and kicad-cli) and carrier.net, which
`uv run --locked python carrier.py` writes.

check.py and KiCad's DRC judge carrier.kicad_pcb. What is ordered is not
that file but what fab.py made of it, on whatever KiCad the machine has. So,
of the files under fab/:

 1. Drill. Every hole in the two Excellon files is a pad's or a via's on the
    board, of that size, at that place, plated or not as the pad is; and
    every hole on the board is in the files. Slots too.
 2. Outline. One closed loop, 88 x 95 mm.
 3. Gerbers. Each layer is, line for line, a plot of the board as it is
    stored. fab.py plots a copy and lets KiCad refill the ground pours if it
    thinks they are stale; a KiCad that fills differently from the one DRC
    ran on would put copper on the order that no check has seen.
 4. The zip holds every Gerber and both drill files, each the same bytes as
    the one beside it.
 5. For each variant: every part of the schematic is on exactly one of the
    BOM, the hand-solder list and the not-fitted list; the not-fitted parts
    are the ones that variant leaves off; each part number is the
    schematic's; the placement file lists the BOM's parts and no others,
    each where the board has it and on that side.

What this does not check: that a part number is the right part or can be
bought (carrier.py's comments, and a distributor); that a placement's
rotation means to the fab's machine what it means to KiCad (the fab's
engineers confirm polarity against the silkscreen: ask for that
confirmation); and that the board works."""

import collections
import csv
import hashlib
import math
import os
import re
import subprocess
import sys
import tempfile
import zipfile

import pcbnew

BOARD = "carrier.kicad_pcb"
NETLIST = "carrier.net"
FAB = "fab"
NAME = "carrier-r1"
SIZE = (88.0, 95.0)
# fab.py's layers, written out again: a layer it dropped would otherwise drop here too.
LAYERS = {"F.Cu": "F_Cu.gtl", "B.Cu": "B_Cu.gbl", "F.Paste": "F_Paste.gtp", "B.Paste": "B_Paste.gbp",
          "F.SilkS": "F_Silkscreen.gto", "B.SilkS": "B_Silkscreen.gbo", "F.Mask": "F_Mask.gts",
          "B.Mask": "B_Mask.gbs", "Edge.Cuts": "Edge_Cuts.gm1"}
DRILLS = {"PTH": "PTH.drl", "NPTH": "NPTH.drl"}
# The 7-36 V input's parts, by tag, and the SPI reader links' prefix: again
# written out here, not read from fab.py or carrier.py.
VIN = {"J_VIN", "D_REV", "F_VIN", "D_TVS_VIN", "U_BUCK", "C_VIN", "R_SHDN", "C_BOOT", "D_CATCH",
       "L_BUCK", "C_VOUT", "R_FB_TOP", "R_FB_BOT", "U_OR_VIN"}
SPI = "R_RC_SPI_"
MM = pcbnew.ToMM

failures = []


def fail(message):
    failures.append(message)
    print("fabcheck:", message, file=sys.stderr)


def out(*parts):
    return os.path.join(FAB, *parts)


for needed in (BOARD, NETLIST, out(f"{NAME}-gerbers.zip")):
    if not os.path.exists(needed):
        sys.exit(f"fabcheck: no {needed}: run carrier.py and fab.py first")

board = pcbnew.LoadBoard(BOARD)
edge = board.GetBoardEdgesBoundingBox()
OX, OY = edge.GetLeft(), edge.GetBottom()  # fab.py's origin: bottom-left, Y up


def place(point):
    return MM(point.x - OX), MM(OY - point.y)


# ---- the schematic, from the netlist
schematic = {}
for comp in re.split(r"\(comp\s", open(NETLIST).read().split("(nets", 1)[0])[1:]:
    fields = dict(re.findall(r'\(field\s*\(name "([^"]+)"\)\s*"([^"]*)"\)', comp))
    schematic[re.search(r'\(ref "([^"]+)"\)', comp).group(1)] = {
        "value": re.search(r'\(value "([^"]*)"\)', comp).group(1),
        "footprint": re.search(r'\(footprint "([^"]*)"\)', comp).group(1),
        "mpn": fields.get("MPN", ""), "tag": fields.get("SKiDL Tag", "")}
footprints = {f.GetReference(): f for f in board.GetFootprints()}
if set(footprints) != set(schematic):
    fail(f"board and netlist differ in parts: {sorted(set(footprints) ^ set(schematic))}: run check.py")
holes = {ref for ref, part in schematic.items() if part["footprint"].startswith("MountingHole:")}
vin = {ref for ref, part in schematic.items() if part["tag"] in VIN}
spi = {ref for ref, part in schematic.items() if part["tag"].startswith(SPI)}
if len(vin) != len(VIN) or len(spi) != 4:
    fail(f"the schematic has {len(vin)} of the {len(VIN)} VIN parts and {len(spi)} SPI links, not 4")

# ---- 1. drill
on_board, slots_on_board = [], []
for track in board.GetTracks():
    if track.GetClass() == "PCB_VIA":
        on_board.append(("PTH", MM(track.GetDrillValue()), *place(track.GetPosition())))
for f in board.GetFootprints():
    for pad in f.Pads():
        size = pad.GetDrillSize()
        if size.x <= 0:
            continue
        kind = "NPTH" if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH else "PTH"
        x, y = place(pad.GetPosition())
        if size.x == size.y:
            on_board.append((kind, MM(size.x), x, y))
            continue
        # A slot: the file gives the centres of its two ends and the tool's width.
        width, length = MM(min(size.x, size.y)), MM(max(size.x, size.y))
        angle = math.radians(pad.GetOrientationDegrees() + (0 if size.x > size.y else 90))
        dx, dy = math.cos(angle) * (length - width) / 2, math.sin(angle) * (length - width) / 2
        slots_on_board.append((kind, width, sorted([(x - dx, y - dy), (x + dx, y + dy)])))

in_file, slots_in_file = [], []
for kind, name in DRILLS.items():
    tools, tool, body = {}, None, False
    for line in open(out("gerbers", f"{NAME}-{name}")):
        line = line.strip()
        if line == "%":
            body = True
        elif m := re.fullmatch(r"T(\d+)C([\d.]+)", line):
            tools[m.group(1)] = float(m.group(2))
        elif m := re.fullmatch(r"T(\d+)", line):
            tool = tools.get(m.group(1))
        elif m := re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)G85X(-?[\d.]+)Y(-?[\d.]+)", line):
            x0, y0, x1, y1 = map(float, m.groups())
            slots_in_file.append((kind, tool, sorted([(x0, y0), (x1, y1)])))
        elif m := re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", line):
            in_file.append((kind, tool, float(m.group(1)), float(m.group(2))))
        elif body and line not in ("G90", "G05", "M30", "T0", ""):
            fail(f"drill: {name} has a line this check cannot read: {line}")
        elif not body and line == "INCH":
            fail(f"drill: {name} is in inches")

# The files are written to the micron; a routed via can sit on a half micron.
TOLERANCE = 0.0011
unmatched = list(on_board)
for kind, size, x, y in in_file:
    found = next((h for h in unmatched if h[0] == kind and abs(h[1] - size) < 1e-6
                  and abs(h[2] - x) <= TOLERANCE and abs(h[3] - y) <= TOLERANCE), None) if size else None
    if found is None:
        fail(f"drill: the files have a {size} mm {kind} hole at {x}, {y}; the board has none")
    else:
        unmatched.remove(found)
for kind, size, x, y in unmatched:
    fail(f"drill: the board has a {size:.3f} mm {kind} hole at {x:.3f}, {y:.3f}; the files do not")


def same_ends(a, b):
    """A slot's two ends, in either order: sorting cannot be relied on to
    pair them, since a vertical slot's ends differ in x only by rounding."""
    return any(all(math.dist(p, q) <= 2 * TOLERANCE for p, q in zip(a, order))
               for order in (b, b[::-1]))


def span(ends):
    return " to ".join(f"{x:.3f}, {y:.3f}" for x, y in ends)


unmatched = list(slots_on_board)
for kind, size, ends in slots_in_file:
    found = next((s for s in unmatched if s[0] == kind and size and abs(s[1] - size) < 1e-6
                  and same_ends(s[2], ends)), None)
    if found is None:
        fail(f"drill: the files have a {size} mm {kind} slot from {span(ends)}; the board has none")
    else:
        unmatched.remove(found)
for kind, size, ends in unmatched:
    fail(f"drill: the board has a {size:.3f} mm {kind} slot from {span(ends)}; the files do not")

# ---- 2. outline
gerber = open(out("gerbers", f"{NAME}-{LAYERS['Edge.Cuts']}")).read()
if "%MOMM*%" not in gerber or "%FSLAX46Y46*%" not in gerber:
    fail("outline: not millimetres in 4.6 format, which is all this check reads")
strokes = [(int(x) / 1e6, int(y) / 1e6, op) for x, y, op in
           re.findall(r"^X(-?\d+)Y(-?\d+)(?:I-?\d+J-?\d+)?D0([12])\*$", gerber, re.M)]
if not strokes:
    fail("outline: nothing drawn")
else:
    xs, ys = [s[0] for s in strokes], [s[1] for s in strokes]
    size = (round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4))
    if size != SIZE:
        fail(f"outline: {size[0]} x {size[1]} mm, not {SIZE[0]} x {SIZE[1]}")
    # One loop: the pen is lifted once, at the start, and comes back there.
    lifts = [s for s in strokes if s[2] == "2"]
    if len(lifts) != 1 or strokes[0][2] != "2" or strokes[0][:2] != strokes[-1][:2]:
        fail(f"outline: not one closed loop ({len(lifts)} pen lifts; starts {strokes[0][:2]}, ends {strokes[-1][:2]})")


# ---- 3. the Gerbers are the stored board
def drawn(path, dx=0, dy=0):
    """A Gerber's lines, less the ones that say when and from which file it
    was made, with every coordinate moved by (dx, dy) nm."""
    lines = []
    for line in open(path):
        line = line.strip()
        if re.match(r"%TF\.(CreationDate|ProjectId|SameCoordinates)|G04 Created by", line):
            continue
        if m := re.fullmatch(r"(G0[123])?X(-?\d+)Y(-?\d+)(.*)", line):
            line = f"{m.group(1) or ''}X{int(m.group(2)) + dx}Y{int(m.group(3)) + dy}{m.group(4)}"
        lines.append(line)
    return lines


with tempfile.TemporaryDirectory() as stored:
    # No --check-zones: the pours as the file holds them, which is what DRC judged.
    r = subprocess.run(["kicad-cli", "pcb", "export", "gerbers", "--layers", ",".join(LAYERS),
                        "--subtract-soldermask", "-o", stored + os.sep, BOARD], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"fabcheck: kicad-cli could not plot {BOARD}:\n{r.stdout}{r.stderr}")
    for layer, name in LAYERS.items():
        ordered = drawn(out("gerbers", f"{NAME}-{name}"))
        # That plot's origin is the page's, Y down; fab.py's is the board's corner, Y up.
        if ordered != drawn(os.path.join(stored, f"carrier-{name}"), -OX, OY):
            fail(f"gerbers: {layer} is not the board as stored: the pours were refilled, or the board "
                 f"changed since fab.py ran")
        if not any(re.search(r"D0[13]\*$", line) for line in ordered) and layer != "F.Paste":
            fail(f"gerbers: {layer} draws nothing")

# ---- 4. the zip
with zipfile.ZipFile(out(f"{NAME}-gerbers.zip")) as z:
    zipped = {name: hashlib.sha256(z.read(name)).hexdigest() for name in z.namelist()}
for name in [*LAYERS.values(), *DRILLS.values()]:
    name = f"{NAME}-{name}"
    if name not in zipped:
        fail(f"zip: no {name}")
    elif zipped[name] != hashlib.sha256(open(out("gerbers", name), "rb").read()).hexdigest():
        fail(f"zip: {name} is not the file in fab/gerbers")

# ---- 5. each variant's lists
counts = {}
for variant, fitted_extra in (("usb", set()), ("vin", vin)):
    def table(name):
        with open(out(variant, name), newline="") as fh:
            return list(csv.DictReader(fh))

    listed = collections.Counter()
    bom_refs, hand_refs = set(), set()
    for name, refs_of in (("bom.csv", bom_refs), ("hand-solder.csv", hand_refs)):
        for row in table(name):
            refs = row["Designator"].split(",")
            if int(row["Qty"]) != len(refs):
                fail(f"{variant} {name}: {row['Designator']} has quantity {row['Qty']}")
            if len({(schematic[r]["value"], schematic[r]["mpn"], schematic[r]["footprint"]) for r in refs}) != 1:
                fail(f"{variant} {name}: one line for different parts: {row['Designator']}")
            for ref in refs:
                listed[ref] += 1
                refs_of.add(ref)
                if row["Mfg Part #"] != schematic[ref]["mpn"]:
                    fail(f"{variant} {name}: {ref} is {row['Mfg Part #']!r}; the schematic says {schematic[ref]['mpn']!r}")
    off = [row["Designator"] for row in table("not-fitted.csv")]
    for ref in off:
        listed[ref] += 1
    for ref in sorted(set(schematic) - holes - set(listed)):
        fail(f"{variant}: {ref} is on no list")
    for ref, n in listed.items():
        if n != 1:
            fail(f"{variant}: {ref} is listed {n} times")
    if set(off) != (spi | vin) - fitted_extra:
        fail(f"{variant}: not fitted {sorted(off)}; it should be {sorted((spi | vin) - fitted_extra)}")
    for ref in hand_refs:
        if not any(pad.GetDrillSize().x > 0 for pad in footprints[ref].Pads()):
            fail(f"{variant}: {ref} is on the hand-solder list and has no holes")

    placed = {row["Ref"]: row for row in table("cpl.csv")}
    if set(placed) != bom_refs:
        fail(f"{variant}: the placement file and the BOM differ: {sorted(set(placed) ^ bom_refs)}")
    for ref, row in placed.items():
        f = footprints[ref]
        x, y = place(f.GetPosition())
        if abs(float(row["PosX"]) - x) > TOLERANCE or abs(float(row["PosY"]) - y) > TOLERANCE:
            fail(f"{variant}: {ref} is placed at {row['PosX']}, {row['PosY']}; the board has it at {x:.3f}, {y:.3f}")
        if row["Side"] != ("bottom" if f.IsFlipped() else "top"):
            fail(f"{variant}: {ref} is placed on the {row['Side']}; the board has it on the other side")
        # KiCad's convention on both sides: the angle the board editor shows.
        if (float(row["Rot"]) - f.GetOrientationDegrees()) % 360 > 0.001:
            fail(f"{variant}: {ref} is placed at {row['Rot']} degrees; the board has {f.GetOrientationDegrees()}")
    counts[variant] = f"{len(bom_refs)} fitted, {len(hand_refs)} by hand, {len(off)} left off"

if failures:
    sys.stdout.flush()
    os.write(2, f"fabcheck: {len(failures)} failure(s)\n".encode())
    os._exit(1)  # with a board loaded, an ordinary exit can crash
print(f"fabcheck ok: {len(in_file)} holes and {len(slots_in_file)} slots, the outline {SIZE[0]:g} x {SIZE[1]:g} mm, "
      f"{len(LAYERS)} Gerbers as stored, the zip, and both variants (usb {counts['usb']}; vin {counts['vin']})")
