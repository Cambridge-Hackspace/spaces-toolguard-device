#!/bin/sh
# Does layout/sameboard.py tell boards apart, and only boards that differ?
# It has two ways to be wrong, and layout/battery.sh leans on it for both: it
# could pass a board that is not the one committed, or refuse every rebuild
# for the IDs and the drawing order KiCad changes each time.
#
#     sh layout/sameboard-selftest.sh     # from hardware/carrier; needs kicad-cli
#
# Copies of the board are changed in one small way each, and every one must
# be refused, in the files that change shows in. Then copies changed only
# the ways a rebuild changes a board must pass. The copies are edited as
# text, so this needs no pcbnew.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# edit <name> <python that turns the board's text, t, into the changed one>
edit() {
    python3 -c '
import re, sys
t = before = open("carrier.kicad_pcb").read()
SEGMENT = r"\n\t\(segment\n(?:\t\t.*\n)*?\t\)"
VIA = r"\n\t\(via\n(?:\t\t.*\n)*?\t\)"
def shift(m, by):
    """The first number of a match, moved that many millimetres."""
    return m.group(1) + format(float(m.group(2)) + by, ".6f") + m.group(3)
exec(sys.argv[2])
assert t != before, "the edit changed nothing"
open(sys.argv[1], "w").write(t)' "$tmp/$1.kicad_pcb" "$2"
}

# differs <name> <a file sameboard.py must name>...
differs() {
    name=$1
    shift
    if python3 layout/sameboard.py carrier.kicad_pcb "$tmp/$name.kicad_pcb" > "$tmp/$name.out" 2>&1; then
        echo "selftest: sameboard.py PASSED the board with $name" >&2
        exit 1
    fi
    grep -q '^sameboard: .* differ in [1-9][0-9]* of 12 files$' "$tmp/$name.out" ||
        { echo "selftest: the board with $name failed without a verdict:" >&2; head -n 20 "$tmp/$name.out" >&2; exit 1; }
    for want; do
        grep -Eq "^sameboard: [^ ]*${want}[^ ]*: [1-9]" "$tmp/$name.out" ||
            { echo "selftest: the board with $name differs, but not in $want:" >&2; head -n 20 "$tmp/$name.out" >&2; exit 1; }
    done
    echo "selftest: $name: told apart"
}

# same <name>
same() {
    python3 layout/sameboard.py carrier.kicad_pcb "$tmp/$1.kicad_pcb" > "$tmp/$1.out" 2>&1 ||
        { echo "selftest: sameboard.py refused the board with $1:" >&2; head -n 20 "$tmp/$1.out" >&2; exit 1; }
    grep -q '^sameboard: the same, in 12 files' "$tmp/$1.out"
    echo "selftest: $1: the same board"
}

# First the form a pour's outline is brought to before it is compared, on an
# L small enough to check by eye. However it is drawn it must come to the one
# form, and no other shape may come to it.
python3 - << 'PY'
import sys
sys.path.insert(0, "layout")
from sameboard import contour

L = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]
form = contour(L + L[:1])
assert form == tuple(L), form
for k in range(len(L)):
    begun = L[k:] + L[:k]
    for drawn in (begun, begun[::-1]):
        (ax, ay), (bx, by) = drawn[:2]
        more = drawn[:1] + [((ax + bx) // 2, (ay + by) // 2)] + drawn[1:]
        for name, points in (("begun at another corner", drawn + drawn[:1]),
                             ("with a point along an edge", more + more[:1]),
                             ("begun along an edge", more[1:] + more[:2]),
                             ("with its first corner three times", drawn + drawn[:1] * 2)):
            assert contour(points) == form, f"the L {name} came to {contour(points)}"
for name, other in (
        # The same six corners and the same area, two of them in the other order.
        ("two corners the other way about", [(0, 0), (4, 0), (4, 2), (2, 4), (2, 2), (0, 4)]),
        ("a corner moved", [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 5)]),
        ("a point just off an edge", [(0, 0), (2, 1), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]),
        ("a point just off an edge, the other side", [(0, 0), (2, -1), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]),
        ("a spur out along an edge and back", [(0, 0), (4, 0), (6, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)])):
    for drawn in (other, other[::-1]):
        assert contour(drawn + drawn[:1]) != form, f"an L with {name} came to the L's form"
print("selftest: an outline comes to one form however it is drawn, and to no other shape's")
PY

# One end of one track, a twentieth of a millimetre along.
edit "a track moved" 't = re.sub(r"(\n\t\(segment\n\t\t\(start )([-0-9.]+)( )", lambda m: shift(m, 0.05), t, count=1)'
differs "a track moved" '_Cu\.g'

# The same track, narrower: nothing moves, only what it is drawn with.
edit "a track narrowed" 'm = re.search(SEGMENT, t); s = re.sub(r"\(width [0-9.]+\)", "(width 0.16)", m.group(0)); t = t[:m.start()] + s + t[m.end():]'
differs "a track narrowed" '_Cu\.g'

# A pad on another net: the copper is identical, and only the net KiCad
# writes beside it says so. (A pad, since a track's net cannot be changed
# this way: KiCad gives a track the net of the pads it reaches, whatever
# the file says.)
edit "a pad on another net" 'i = t.index("(property \"SKiDL Tag\" \"R_SHDN\""); j = t.index("(net \"", t.index("(pad \"1\"", i)); k = t.index(")", j); assert "+5V" not in t[j:k]; t = t[:j] + "(net \"+5V\"" + t[k:]'
differs "a pad on another net" 'B_Cu'

# A via gone: one hole fewer, and its copper on both sides.
edit "a via gone" 't = re.sub(VIA, "", t, count=1)'
differs "a via gone" 'PTH\.drl' 'F_Cu' 'B_Cu'

# A via a twentieth of a millimetre along: as many holes, one elsewhere.
edit "a via moved" 't = re.sub(r"(\n\t\(via\n\t\t\(at )([-0-9.]+)( )", lambda m: shift(m, 0.05), t, count=1)'
differs "a via moved" 'PTH\.drl' 'F_Cu' 'B_Cu'

# A via drilled a twentieth wider: the same place, another tool.
edit "a via drilled wider" 'm = re.search(VIA, t); s = m.group(0).replace("(drill 0.3)", "(drill 0.35)"); t = t[:m.start()] + s + t[m.end():]'
differs "a via drilled wider" 'PTH\.drl'

# A via drilled with the bit the one wider via has: every hole where it was,
# and no bit the board did not already use for a via. Only which bit drills
# the hole says so. (A bit the pin headers use would not do: the drill file
# lists a via's bit apart from a pin's of the same size, so the list of bits
# would change as well.)
edit "a via drilled with another bit" 'm = re.search(VIA, t); s = m.group(0).replace("(drill 0.3)", "(drill 0.4)").replace("(size 0.6)", "(size 0.8)"); assert "(size 0.8)\n\t\t(drill 0.4)" in t and s != m.group(0); t = t[:m.start()] + s + t[m.end():]'
differs "a via drilled with another bit" 'PTH\.drl'

# A relay label 0.3 mm from where silk.py put it, which is how this check
# first failed: silk.py used to put it somewhere else on every rebuild.
edit "a label moved" 't = re.sub(r"(\(property \"Reference\" \"K1\"\n\t\t\t\(at )([-0-9.]+)( )", lambda m: shift(m, 0.3), t, count=1)'
differs "a label moved" 'B_Silkscreen'

# A resistor a tenth of a millimetre from where place.py put it.
edit "a part moved" 'i = t.index("(property \"SKiDL Tag\" \"R_SHDN\""); j = t.rindex("\n\t(footprint ", 0, i); t = t[:j] + re.sub(r"(\n\t\t\(at )([-0-9.]+)( )", lambda m: shift(m, 0.1), t[j:], count=1)'
differs "a part moved" 'parts\.csv' 'B_Paste' 'B_Mask' 'B_Cu'

# One corner of the front ground pour, a twentieth of a millimetre off.
edit "a pour changed" 't = re.sub(r"(\(filled_polygon\n\t\t\t\(layer \"F.Cu\"\)\n\t\t\t\(pts\n\t\t\t\t\(xy )([-0-9.]+)( )", lambda m: shift(m, 0.05), t, count=1)'
differs "a pour changed" 'F_Cu'

# And what must not be told apart. The board as it is:
cp carrier.kicad_pcb "$tmp/nothing changed.kicad_pcb"
same "nothing changed"

# What a rebuild does to tracks: every ID new, the tracks and vias in another
# order, each track drawn from its other end.
edit "tracks reissued" '
import itertools
n = itertools.count(1)
items = [m.group(0) for m in re.finditer(SEGMENT + "|" + VIA, t)]
first, last = t.index(items[0]), t.index(items[-1]) + len(items[-1])
assert "".join(items) == t[first:last] and len(items) > 800
turned = [re.sub(r"\(start ([^)]+)\)\n\t\t\(end ([^)]+)\)", r"(start \2)\n\t\t(end \1)", i) for i in reversed(items)]
t = t[:first] + "".join(turned) + t[last:]
t = re.sub(r"\(uuid \"[^\"]+\"\)", lambda m: "(uuid \"00000000-0000-4000-8000-%012d\")" % next(n), t)'
same "tracks reissued"

# What a refill does to a pour: the same outline begun at another corner,
# drawn the other way round, with one more point along a straight edge.
edit "a pour redrawn" '
m = re.search(r"(\(filled_polygon\n\t\t\t\(layer \"F.Cu\"\)\n\t\t\t\(pts\n)((?:\t\t\t\t.*\n)+?)(\t\t\t\))", t)
pts = re.findall(r"\(xy ([-0-9.]+) ([-0-9.]+)\)", m.group(2))
assert len(pts) > 1000
(ax, ay), (bx, by) = ((float(x), float(y)) for x, y in pts[10:12])
pts.insert(11, ("%.6f" % ((ax + bx) / 2), "%.6f" % ((ay + by) / 2)))
pts = (pts[500:] + pts[:500])[::-1]
t = t[:m.start(2)] + "".join("\t\t\t\t(xy %s %s)\n" % p for p in pts) + t[m.end(2):]'
same "a pour redrawn"

echo "selftest: sameboard.py tells boards apart, and only boards that differ"
