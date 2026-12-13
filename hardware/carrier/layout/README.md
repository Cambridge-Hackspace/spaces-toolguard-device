# How the carrier was laid out, and how to do it again

`carrier.kicad_pcb` was not drawn by hand. Apart from the netlist import, every
step was a script against KiCad's Python interface, with Freerouting doing the
routing. Those scripts are in this folder. Run in order on a board with no
layout, they rebuild the committed one: the same footprint positions, the same
723 track segments and 189 vias, zero DRC findings after each step (checked on
2026-12-12 against the board at `05972a3`).

Nothing here runs in CI: it needs KiCad installed, as `fab.py` does.

## Tools

| Tool | Version used | For |
|---|---|---|
| KiCad | 10.0.8 | `pcbnew` in the system Python, and `kicad-cli` for DRC and renders |
| Freerouting | 2.5.0, the `.jar` | autorouting |
| Java | 27 | the jar needs Java 25 or later (class file version 69); Java 17 refuses it |
| uv, SKiDL 3.0.0 | as locked | `carrier.py` and `check.py`, to write `carrier.net` |
| svgelements | 1.9.6 | only for the logo, through `uv run --with` |

Freerouting is not in the repository. Download the jar into `layout/work/`
(git-ignored):

    https://github.com/freerouting/freerouting/releases/download/v2.5.0/freerouting-2.5.0.jar
    sha256 f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7

Use the jar, not the native `freerouting-cli` build from the same release:
the native one hung on this board, throwing from its board-snapshot code on
every pass and never writing a result.

## The steps

All from `hardware/carrier`, with KiCad closed. `layout/run.py` is a wrapper
that makes errors readable (see "Things that bite").

    R="python3 layout/run.py"

    uv run --locked python carrier.py                 # carrier.net, from the schematic
    $R layout/strip.py carrier.kicad_pcb              # back to unplaced footprints
    $R layout/place.py                                # positions, outline, keep-out, licence text
    $R layout/route.py export                         # layout/work/carrier.dsn
    (cd layout/work && java -jar freerouting-2.5.0.jar \
        -de carrier.dsn -do carrier.ses -mp 30 -mt 2 > fr.log 2>&1)
    grep "Auto-routing stage completed" layout/work/fr.log     # must say "0 unrouted"
    $R layout/route.py import                         # tracks in, ground poured on both layers
    $R layout/logo.py place layout/work/logo.json     # the logo, back silkscreen (see below)
    $R layout/silk.py K1 K2 J9 J10                    # labels: SMD to Fab, these four moved clear
    $R layout/stitch.py carrier.kicad_pcb             # 122 ground vias
    kicad-cli pcb drc --severity-error --severity-warning -o layout/work/drc.rpt carrier.kicad_pcb
    uv run --locked python check.py                   # the layout still matches the schematic
    git diff --stat carrier.kicad_pro                 # must be empty

The whole run takes about three minutes; Freerouting is one of them. `java`
must be Java 25 or later (`/usr/lib/jvm/java-27-openjdk/bin/java` on the
machine this was done on, where the default is 17).

The logo needs its polygons first, once, from `layout/chs-logo-cutout.svg`:

    uv run --no-project --with svgelements==1.9.6 python layout/logo.py flatten layout/chs-logo-cutout.svg layout/work/logo.json

That file is Cambridge Hackspace's logo, the cutout version with the icons
only. It is the Hackspace's own mark: the hardware licence covers this board,
not use of the logo on anything else.

Afterwards, the things built from the board: `python3 fab.py`, and the guide
(`cd guide && python3 figures.py && quarto render`).

## What each script decides

- **`place.py`** is the layout's design. Every footprint's position, side and
  rotation is written out in it, in millimetres from the board's top-left
  corner as seen from the front. It also draws the 88 x 95 mm outline, the
  RC522 antenna keep-out (no tracks, vias or pour, both layers), the licence
  text, and locks the parts fixed by the panel and the modules. To move a part,
  change its line there. Helpers place by courtyard (`box`, `row`, `column`),
  against a board edge (`on_edge`), or by a pin (`align`). It finds parts by
  their SKiDL tag, read from `carrier.net`, and stops if the board and the
  netlist disagree about what is on the board.
- **`route.py`** exports Specctra DSN, and imports the routed session, then
  pours GND on both layers (0.3 mm clearance, thermal reliefs). Track widths
  come from the net classes in `carrier.kicad_pro`: Default 0.25 mm; Power
  0.5 mm (the rails, VBUS, VIN, the buck's switch node, GND); Contacts 0.8 mm
  with 0.3 mm clearance (the relay terminals).
- **`silk.py`** moves surface-mount labels to the Fab layer and searches for a
  clear spot for the labels named. The search depends on what else is on the
  silkscreen at the time, so run it after the logo. K1 and K2 can land a
  millimetre from where the committed board has them; both are DRC-clean.
- **`stitch.py`** adds a via wherever both pours are solid around it, outside
  the keep-out: a 5 mm grid plus a ring inside the edge.
- **`logo.py`** turns an SVG's filled shapes into silkscreen polygons, mirrored
  for the back. Its position and size are constants at the top.
- **`strip.py`** removes tracks, zones and board drawings and parks every
  footprint beside the board, keeping their links to the schematic.

## Changing things

- **Move or rotate a part, resize the board:** edit `place.py`, then run all
  the steps. There is no incremental route: Freerouting starts from nothing
  each time. On this board it has given the same result every run.
- **Change the schematic** (`carrier.py`): rebuild `carrier.net`, then import
  it in KiCad's board editor (*File → Import → Netlist*, by hand: `kicad-cli`
  cannot). That is what gives new footprints their nets. Then place the new
  parts in `place.py` and run all the steps. `place.py` will add a missing
  footprint itself, but with no nets on its pads, which is only right for
  mounting holes.
- **A small fix by hand in KiCad** is fine, and is lost the next time the
  steps are run. Put it in a script if it has to survive.
- **Net class or design-rule changes** go in `carrier.kicad_pro`, by hand or
  in KiCad's Board Setup, and are committed deliberately.

After any of these, `check.py` (schematic and layout agree), DRC (0 and 0)
and `fab.py` (its own assertions) are the checks.

## Things that bite

- **A Python error becomes a segmentation fault.** Any exception in a script
  holding a loaded board kills the interpreter while it builds the traceback,
  with no message. `layout/run.py` prints the error and line and exits. Use it
  for every script here.
- **After `board.Remove(...)`, the board's lists come back untyped.**
  `board.Zones()`, `GetDrawings()` and `GetTracks()` then yield bare SWIG
  objects with no methods (KiCad 10.0.8). Collect everything first, remove
  afterwards, as `place.py` and `strip.py` do.
- **`carrier.kicad_pro` holds the rules, and KiCad can rewrite it.** During
  the first layout it came back changed (default settings added) after script
  and DRC runs, and was restored each time with
  `git checkout -- carrier.kicad_pro`. In the 2026-12-12 run it was left
  alone. Check `git diff` after a run either way. Worse: a board loaded with
  no `.kicad_pro` beside it gets default rules and no net classes, and saving
  it under another name writes a default project file over that name's.
  Always copy the two files together.
- **KiCad must be closed** while the scripts run: it holds the board open and
  will overwrite it on save.
- **`route.py import` and `stitch.py` add, they do not replace.** Run on an
  already-routed board, they pour ground twice or add a second set of vias.
  Start from `strip.py`.
- **The netlist's do-not-fit flag arrives as a field called `DNP`,** not as
  KiCad's own attribute. `fab.py` sets the attribute on its working copy.
- **Coordinates:** the board's top-left corner is at KiCad's (100, 100) mm.
  `place.py` hides that; `logo.py` and DRC reports do not.
- **A part's link to the schematic** is its path, `/<uuid>`, where the UUID is
  SKiDL's `uuid5` of the part's hierarchical name, and its `SKiDL Tag` field.
  `check.py`'s fourth check compares both for every part.

## Assumed, to confirm before ordering

- The RC522's header: centred on the module's short edge, 2.5 mm in, pin 1
  (SDA) nearest the board's bottom. `place.py` says where.
- The RC522's holes are 3.2 mm, on the pattern measured in the carrier README.

## History

The first layout (2026-11-12) went: netlist imported by hand in KiCad;
`place.py` written and adjusted over a few rounds of placement and DRC, each
starting again from the import; net classes added; routed by Freerouting in
three passes; logo; labels tidied (46 silkscreen warnings to none); two RC522
holes corrected to proper footprints. Ground stitching followed on 2026-11-15
after a review. The scripts lived outside the repository until 2026-12-12,
when they were recovered, the two crashes above were fixed in them, and the
run was repeated from `strip.py` to check them.
