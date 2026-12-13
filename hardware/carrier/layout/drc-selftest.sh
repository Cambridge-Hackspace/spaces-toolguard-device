#!/bin/sh
# Does layout/drc.sh fail when it should? A gate that has only ever been seen
# passing says nothing. This breaks copies of the board the ways a bad rebuild
# would, and requires drc.sh to refuse each one for the right reason, and to
# pass the board as it is.
#
#     sh layout/drc-selftest.sh        # from hardware/carrier; needs kicad-cli
#
# The copies are edited as text, so this needs no pcbnew.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# copy <name>: the board as it is, with what drc.sh needs beside it
copy() {
    mkdir "$tmp/$1"
    cp carrier.kicad_pcb carrier.kicad_pro fp-lib-table "$tmp/$1/"
}

# refused <name> <a line drc.sh must print>...
refused() {
    name=$1
    shift
    if sh layout/drc.sh "$tmp/$name/carrier.kicad_pcb" > "$tmp/$name/out" 2>&1; then
        echo "selftest: drc.sh PASSED the $name board" >&2
        exit 1
    fi
    for want; do
        grep -Eq "$want" "$tmp/$name/out" ||
            { echo "selftest: the $name board failed without '$want':" >&2; head -n 20 "$tmp/$name/out" >&2; exit 1; }
    done
    echo "selftest: $name board refused"
}

# edit <name> <python that turns the board's text `t` into the broken one>
edit() {
    python3 -c '
import re, sys
t = before = open(sys.argv[1]).read()
exec(sys.argv[2])
assert t != before, "the edit changed nothing"
open(sys.argv[1], "w").write(t)' "$tmp/$1/carrier.kicad_pcb" "$2"
}

# A net with its tracks gone: nothing touches, nothing is too close, and the
# only finding is under "unconnected".
copy open
edit open 't = re.sub(r"\n\t\(segment\n(?:\t\t.*\n)*?\t\t\(net \"RC_SDA\"\)\n(?:\t\t.*\n)*?\t\)", "", t)'
refused open '^\*\* Found 0 DRC violations' '^\*\* Found [1-9][0-9]* unconnected pads' '^drc: findings'

# A +5V track drawn corner to corner over everything: shorts and clearances.
copy short
edit short 't = t.replace("\n\t(segment\n", "\n\t(segment\n\t\t(start 105 105)\n\t\t(end 183 190)\n\t\t(width 0.5)\n\t\t(layer \"F.Cu\")\n\t\t(net \"+5V\")\n\t\t(uuid \"00000000-0000-4000-8000-000000000001\")\n\t)\n\t(segment\n", 1)'
refused short '^\*\* Found [1-9][0-9]* DRC violations' '\[shorting_items\]' '^drc: findings'

# The defect this gate first caught on this board: a ground pad whose thermal
# relief is short of spokes. Modelled by asking for five where a pad has at
# most four, in the copy's project file; the board itself is as it is.
copy spokes
sed 's/"min_resolved_spokes": 2,/"min_resolved_spokes": 5,/' carrier.kicad_pro > "$tmp/spokes/carrier.kicad_pro"
! cmp -s carrier.kicad_pro "$tmp/spokes/carrier.kicad_pro" ||
    { echo "selftest: no min_resolved_spokes of 2 in carrier.kicad_pro" >&2; exit 1; }
refused spokes '\[starved_thermal\]' '^\*\* Found [1-9][0-9]* DRC violations' '^drc: findings'

# A footprint that is not the library's: one pad of the reader's socket
# made a different size.
copy footprint
edit footprint 'i = t.index("(property \"SKiDL Tag\" \"J_RC522\""); j = t.index("(size ", t.index("(pad \"3\"", i)); t = t[:j] + "(size 1.2 1.2)" + t[t.index(")", j) + 1:]'
refused footprint '\[lib_footprint_mismatch\]' '^drc: findings'

# Nothing beside the board to check it against: no verdict.
copy bare
rm "$tmp/bare/carrier.kicad_pro"
refused bare '^drc: no .*carrier.kicad_pro beside the board'
copy nolib
rm "$tmp/nolib/fp-lib-table"
refused nolib '^drc: no fp-lib-table beside the board'

# And the board as it is, copied the same way, passes.
copy asis
sh layout/drc.sh "$tmp/asis/carrier.kicad_pcb" > "$tmp/asis/out" 2>&1 ||
    { echo "selftest: drc.sh refused the board as it is:" >&2; cat "$tmp/asis/out" >&2; exit 1; }
grep -q "^drc: clean" "$tmp/asis/out"
echo "selftest: the board as it is passes; drc.sh fails when it should"
