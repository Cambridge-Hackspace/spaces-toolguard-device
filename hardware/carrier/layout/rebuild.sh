#!/bin/sh
# Rebuild carrier.kicad_pcb from carrier.py: the steps of layout/README.md in
# order, each one a gate. It stops at the first that fails, and a board it
# stopped on is not a board to keep: `git checkout -- carrier.kicad_pcb`.
#
#     sh layout/rebuild.sh        # KiCad closed; about four minutes
#
# Needs what layout/guest-setup.sh installs.
set -eu
cd "$(dirname "$0")/.."
PATH="$HOME/.local/bin:$PATH"

R="python3 layout/run.py"
WORK=layout/work
JAR=freerouting-2.5.0.jar
FR_SHA=f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7

step() { printf '\n== %s\n' "$*"; }

mkdir -p "$WORK"
echo "$FR_SHA  $WORK/$JAR" | sha256sum -c - ||
    { echo "no good $WORK/$JAR: see layout/README.md, Tools" >&2; exit 1; }
# KiCad can rewrite the project file, which holds the design rules.
cp carrier.kicad_pro "$WORK/carrier.kicad_pro.before"

step "netlist from the schematic"
uv run --locked python carrier.py
step "strip"
$R layout/strip.py carrier.kicad_pcb
step "footprints and nets from the netlist"
$R layout/netlist.py
step "place"
$R layout/place.py

step "route"
$R layout/route.py export
rm -f "$WORK/carrier.ses"
(cd "$WORK" && java -jar "$JAR" -de carrier.dsn -do carrier.ses -mp 30 -mt 2 > fr.log 2>&1)
grep "Auto-routing stage completed" "$WORK/fr.log" | sed 's/.*Auto-routing/Auto-routing/'
grep "Auto-routing stage completed" "$WORK/fr.log" | grep -q "(0 unrouted and 0 violations)" ||
    { echo "Freerouting did not route everything: see $WORK/fr.log" >&2; exit 1; }
$R layout/route.py import

step "logo, labels, ground stitching"
[ -f "$WORK/logo.json" ] ||
    uv run --no-project --with svgelements==1.9.6 python layout/logo.py flatten \
        layout/chs-logo-cutout.svg "$WORK/logo.json"
$R layout/logo.py place "$WORK/logo.json"
# The relays' labels, and the stop and sense terminals', by tag: silk.py
# takes references, and references move when a part is added.
refs=$(python3 layout/refs.py K1 K2 J_STOP J_SENSE)
echo "$refs" | xargs python3 layout/run.py layout/silk.py
$R layout/stitch.py carrier.kicad_pcb

step "design rules"
sh layout/drc.sh carrier.kicad_pcb "$WORK/drc.rpt"

step "schematic against layout"
uv run --locked python check.py

step "project file untouched"
cmp carrier.kicad_pro "$WORK/carrier.kicad_pro.before"

printf '\nrebuilt carrier.kicad_pcb: all gates passed\n'
