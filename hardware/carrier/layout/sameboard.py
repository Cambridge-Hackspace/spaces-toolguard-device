"""Are two boards the same board to a fab?

    python3 layout/sameboard.py a.kicad_pcb b.kicad_pcb       # needs kicad-cli

Plots both (copper, mask, paste, silkscreen and outline, as each is stored),
drills both and lists both's parts, and compares what the files draw: every
flash, stroke and filled area, with its aperture, its polarity and the net
or part KiCad's attributes give it. Exits non-zero if anything differs.

It compares what is drawn, not the order it is drawn in. KiCad gives every
track a new ID each time the board is routed and plots in the order of those
IDs, so two builds of the same board never match line for line, and never
match byte for byte as .kicad_pcb files either. Everything must match
exactly, to the millionth of a millimetre the files are written in. A
filled area (a pour) must be the same shape, and may be drawn differently:
the same pour comes back from each fill begun at another corner, or with
one more point along a straight edge, so each outline is brought to one
form before it is compared (contour(), below).

It is how layout/battery.sh says the committed board is the one the scripts
make, and layout/sameboard-selftest.sh is what says it can tell. It does
not compare anything a fab is not sent: the Fab and courtyard layers, or
the design rules. The pours it compares are the ones stored in each board;
fab.py fills them again."""

import collections
import os
import re
import subprocess
import sys
import tempfile

LAYERS = "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"
# Nine layers, two drill files, the parts.
FILES = 12
COORD = re.compile(r"(?:X(-?\d+))?(?:Y(-?\d+))?(?:I(-?\d+))?(?:J(-?\d+))?D0([123])\*")


def contour(points):
    """A closed outline in the one form every drawing of it comes to: no
    point along a straight edge, anticlockwise, begun at its least corner.
    KiCad draws the same pour begun at another corner, or with one more
    point along an edge, from one fill to the next. These are whole numbers,
    so nothing here is approximate: outlines that come to different forms
    are different shapes. Outlines with arcs in them are left as drawn."""
    if not all(len(p) == 2 for p in points):
        return tuple(points)
    # A point drawn twice running is one point: the last is the first again.
    points = [p for n, p in enumerate(points) if p != points[n - 1]]
    corners = []
    for n, (x, y) in enumerate(points):
        (px, py), (nx, ny) = points[n - 1], points[(n + 1) % len(points)]
        along = (x - px) * (ny - y) - (y - py) * (nx - x) == 0 and (x - px) * (nx - x) + (y - py) * (ny - y) > 0
        if not along:
            corners.append((x, y))
    if sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1])) < 0:
        corners.reverse()
    least = min(corners, default=None)
    return min((tuple(corners[n:] + corners[:n]) for n, c in enumerate(corners) if c == least), default=())


def gerber(path):
    """What a Gerber file draws, as a multiset."""
    drawn = collections.Counter()
    apertures, macros = {}, []
    aperture_attrs, object_attrs = {}, {}
    current, x, y = None, 0, 0
    mode, dark, region = "G01", True, None
    text = open(path).read()
    # Aperture macros span lines; everything else is one command a line.
    for macro in re.findall(r"%AM[^%]*%", text):
        macros.append(re.sub(r"\s+", "", macro))
    text = re.sub(r"%AM[^%]*%", "", text)
    for line in text.split("\n"):
        line = line.strip()
        if not line or "CreationDate" in line or line.startswith("G04 Created by"):
            continue
        if m := re.fullmatch(r"%ADD(\d+)(.+)\*%", line):
            apertures[m.group(1)] = (m.group(2), tuple(sorted(aperture_attrs.items())))
        elif m := re.fullmatch(r"%TA\.([^,*]+),?(.*)\*%", line):
            aperture_attrs[m.group(1)] = m.group(2)
        elif m := re.fullmatch(r"%TO\.([^,*]+),?(.*)\*%", line):
            object_attrs[m.group(1)] = m.group(2)
        elif m := re.fullmatch(r"%TD(.*)\*%", line):
            name = m.group(1).lstrip(".")
            for attrs in (aperture_attrs, object_attrs):
                if name:
                    attrs.pop(name, None)
                else:
                    attrs.clear()
        elif m := re.fullmatch(r"%LP([DC])\*%", line):
            dark = m.group(1) == "D"
        elif re.fullmatch(r"D0[123]\*", line):
            # An operation at the point before it. KiCad writes none.
            sys.exit(f"sameboard: {path} has a bare {line}, which this cannot read")
        elif m := re.fullmatch(r"(?:G54)?D(\d{2,})\*", line):
            current = apertures[m.group(1)]
        elif line in ("G01*", "G02*", "G03*"):
            mode = line[:3]
        elif line == "G36*":
            region = []
        elif line == "G37*":
            drawn["area", dark, tuple(sorted(object_attrs.items())), contour(region)] += 1
            region = None
        elif m := COORD.fullmatch(line):
            nx = int(m.group(1)) if m.group(1) is not None else x
            ny = int(m.group(2)) if m.group(2) is not None else y
            centre = (int(m.group(3) or 0), int(m.group(4) or 0))
            op = m.group(5)
            attrs = tuple(sorted(object_attrs.items()))
            if region is not None:
                if op == "2" and region:  # a second outline in one region
                    drawn["area", dark, attrs, contour(region)] += 1
                    region = []
                region.append((nx, ny) if mode == "G01" or op == "2" else (nx, ny, mode, centre))
            elif op == "1" and mode == "G01":
                drawn["stroke", current, dark, attrs, tuple(sorted([(x, y), (nx, ny)]))] += 1
            elif op == "1":
                drawn["arc", current, dark, attrs, (x, y), (nx, ny), mode, centre] += 1
            elif op == "3":
                drawn["flash", current, dark, attrs, (nx, ny)] += 1
            x, y = nx, ny
        else:
            # Units, format, file attributes, end of file: compared as written.
            drawn["line", line] += 1
    for macro in sorted(macros):
        drawn["macro", macro] += 1
    return drawn


def drill(path):
    """What an Excellon file drills: each hit with its tool's size."""
    drilled = collections.Counter()
    tools, tool = {}, None
    for line in open(path):
        line = line.strip()
        if line.startswith("; DRILL file") or "CreationDate" in line:
            continue
        if m := re.fullmatch(r"T(\d+)C([\d.]+)", line):
            tools[m.group(1)] = m.group(2)
            drilled["tool", m.group(2)] += 1
        elif m := re.fullmatch(r"T(\d+)", line):
            tool = tools.get(m.group(1), line)
        elif line.startswith("X"):
            drilled["hit", tool, line] += 1
        else:
            drilled["line", line] += 1
    return drilled


def lines(path):
    return collections.Counter(line.rstrip("\n") for line in open(path))


def plots(board, into):
    """Every file a fab would be sent for `board`, read: name -> multiset."""
    # Under one name: the plots carry the file's name.
    copy = os.path.join(into, "board.kicad_pcb")
    with open(board, "rb") as src, open(copy, "wb") as dst:
        dst.write(src.read())
    out = os.path.join(into, "out")
    for args in (["gerbers", "--layers", LAYERS, "--subtract-soldermask", "-o", out + "/"],
                 ["drill", "--excellon-separate-th", "-o", out + "/"],
                 ["pos", "--format", "csv", "--units", "mm", "--side", "both", "-o", out + "/parts.csv"]):
        done = subprocess.run(["kicad-cli", "pcb", "export", *args, copy], capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"sameboard: could not plot {board}:\n{done.stdout}{done.stderr}")
    read = {}
    for name in sorted(os.listdir(out)):
        path = os.path.join(out, name)
        if name.endswith(".gbrjob"):
            continue
        read[name] = (drill if name.endswith(".drl") else lines if name.endswith(".csv") else gerber)(path)
    if len(read) != FILES or not all(read.values()):
        sys.exit(f"sameboard: {board} plotted {sorted(read)}, not {FILES} files with something in each")
    return read


def main(a, b):
    with tempfile.TemporaryDirectory() as tmp:
        sides = []
        for n, board in enumerate((a, b)):
            os.mkdir(os.path.join(tmp, str(n)))
            sides.append(plots(board, os.path.join(tmp, str(n))))
    differing = 0
    for name in sorted(set(sides[0]) | set(sides[1])):
        one, two = sides[0].get(name, collections.Counter()), sides[1].get(name, collections.Counter())
        only = [(extra, board) for extra, board in zip((one - two, two - one), (a, b))]
        count = sum(sum(c.values()) for c, _ in only)
        if not count:
            continue
        differing += 1
        print(f"sameboard: {name}: {count} things drawn in one and not the other", file=sys.stderr)
        for extra, board in only:
            for thing in sorted(extra, key=repr)[:4]:
                print(f"    only in {board}: {repr(thing)[:200]}", file=sys.stderr)
    if differing:
        sys.exit(f"sameboard: {a} and {b} differ in {differing} of {FILES} files")
    total = sum(sum(c.values()) for c in sides[0].values())
    print(f"sameboard: the same, in {FILES} files and {total} things drawn")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: sameboard.py a.kicad_pcb b.kicad_pcb")
    main(sys.argv[1], sys.argv[2])
