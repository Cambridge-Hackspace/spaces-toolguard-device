#!/bin/sh
# Everything this folder can ask of the board, in one run, on a machine
# layout/guest-setup.sh has set up. It is the [run] step of the repository's
# .reaper.toml.
#
#     sh layout/battery.sh [a directory for what it makes]
#
# First the board as committed: check.py, the design rules, the rule check's
# own test, then fab.py's files and fabcheck.py's reading of them. Those
# files are copied out with their checksums: they are the ones to order from.
# Then the board is rebuilt from carrier.py and compared with the committed
# one (after the comparison's own test), which is what says the committed
# board is the scripts' and not an edit made since. The committed board is
# put back afterwards, whatever happened. Last, the guide's figures, which
# name parts by tag and stop on one that has gone, and the guide rendered
# from them as CI renders it, PDF and HTML, and copied out. That it renders
# says its figures exist and its markup holds; not that what it says is so.
set -eu
cd "$(dirname "$0")/.."
PATH="$HOME/.local/bin:$PATH"
out=${1:-layout/work/battery}
mkdir -p "$out" layout/work
out=$(cd "$out" && pwd)

step() { printf '\n==== %s\n' "$*"; }

step "the committed board: schematic and layout"
uv run --locked python carrier.py
uv run --locked python check.py
step "the committed board: design rules"
sh layout/drc.sh carrier.kicad_pcb "$out/drc.rpt"
step "the design-rule gate refuses broken boards"
sh layout/drc-selftest.sh

step "fabrication files, and reading them back"
rm -rf fab
python3 fab.py
python3 layout/run.py layout/fabcheck.py
rm -rf "$out/fab"
cp -R fab "$out/fab"
(cd "$out/fab" && find . -type f | sort | xargs sha256sum) > "$out/fab.sha256"
sha256sum carrier.kicad_pcb | tee "$out/board.sha256"

step "the board comparison tells boards apart"
sh layout/sameboard-selftest.sh

step "rebuilt from the schematic"
cp carrier.kicad_pcb layout/work/committed.kicad_pcb
trap 'cp layout/work/committed.kicad_pcb carrier.kicad_pcb' EXIT
sh layout/rebuild.sh
cp carrier.kicad_pcb "$out/rebuilt.kicad_pcb"
step "the rebuilt board against the committed one"
python3 layout/sameboard.py layout/work/committed.kicad_pcb carrier.kicad_pcb
cp layout/work/committed.kicad_pcb carrier.kicad_pcb
trap - EXIT

step "the guide's figures"
(cd guide && xvfb-run -a python3 figures.py)

step "the guide"
rm -rf guide/_build
(cd guide && quarto render)
for f in guide.pdf guide.html; do
    [ -s "guide/_build/$f" ] || { echo "battery: quarto made no $f" >&2; exit 1; }
done
rm -rf "$out/guide"
cp -R guide/_build "$out/guide"

printf '\nbattery: all of it passed; the files to order from are in %s/fab\n' "$out"
