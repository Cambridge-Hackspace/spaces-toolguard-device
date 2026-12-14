#!/bin/sh
# KiCad's design-rule check as a gate: errors and warnings both count, and so
# do unconnected pads and footprint errors, which KiCad reports apart from
# "violations". The zones are refilled first, as fab.py's Gerber export
# refills them: the copper that is checked is the copper that is made.
#
#     sh layout/drc.sh carrier.kicad_pcb [report]
#
# The board's .kicad_pro must be beside it: without it KiCad checks against
# default rules and no net classes. So must its fp-lib-table, which is what
# lets the check compare every footprint on the board with KiCad's library.
set -eu
board=$1
report=${2:-${board%.kicad_pcb}.drc.rpt}
[ -f "${board%.kicad_pcb}.kicad_pro" ] ||
    { echo "drc: no ${board%.kicad_pcb}.kicad_pro beside the board" >&2; exit 1; }
[ -f "$(dirname "$board")/fp-lib-table" ] ||
    { echo "drc: no fp-lib-table beside the board" >&2; exit 1; }

rm -f "$report"
status=0
# --all-track-errors: without it KiCad stops at the first finding on each
# track, and which that is depends on what else is on the board, so the report
# can name a clearance to a hole and say nothing of the nets the track shorts.
kicad-cli pcb drc --severity-error --severity-warning --all-track-errors --refill-zones \
    --exit-code-violations -o "$report" "$board" || status=$?
[ -f "$report" ] || { echo "drc: kicad-cli wrote no report (exit $status)" >&2; exit 1; }
grep '^\*\* Found' "$report"
# Three counts, and every one of them zero. Counted here rather than trusted
# to the exit code, which is checked as well.
[ "$(grep -c '^\*\* Found 0 ' "$report")" = 3 ] && [ "$(grep -c '^\*\* Found ' "$report")" = 3 ] ||
    { echo "drc: findings, see $report" >&2; sed -n '1,80p' "$report" >&2; exit 1; }
[ "$status" = 0 ] || { echo "drc: kicad-cli exit $status with a clean report" >&2; exit 1; }
echo "drc: clean"
