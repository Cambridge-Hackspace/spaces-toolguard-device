# How the carrier was laid out, and how to do it again

`carrier.kicad_pcb` was not drawn by hand. Every step is a script against
KiCad's Python interface, with Freerouting doing the routing. Those scripts
are in this folder, and `sh layout/rebuild.sh` runs them in order, from
`carrier.py` to a routed board that has passed DRC and `check.py`. The
committed board is that script's output: 721 track segments, 66 routed vias
and 119 ground-stitching vias, nothing found by DRC (2026-12-13, KiCad 10.0.9).

CI runs the checks on the committed board: `drc.sh`, `drc-selftest.sh`, then
`fab.py` and `fabcheck.py`, and `sameboard-selftest.sh`. It does not rebuild
the layout. That, and
everything else here but the two DRC scripts, needs KiCad's Python module,
`pcbnew`. Not every KiCad has it (FreeBSD's package does not; Ubuntu's, from
KiCad's PPA, does): `python3 -c 'import pcbnew'` says. `guest-setup.sh`
installs everything on a fresh Ubuntu 26.04 machine, and `battery.sh` runs
the whole of this there: the checks, the fabrication files, a rebuild, a
comparison of the rebuilt board with the committed one, and the guide
rendered. The repository's
`.reaper.toml` does both on a throwaway virtual machine.

## Tools

| Tool | Version used | For |
|---|---|---|
| KiCad | 10.0.9 | `pcbnew` in the system Python, and `kicad-cli` for DRC and renders |
| Freerouting | 2.5.0, the `.jar` | autorouting |
| Java | 25 | the jar needs Java 25 or later (class file version 69); Java 17 refuses it |
| uv, SKiDL 3.0.0 | as locked | `carrier.py` and `check.py`, to write `carrier.net` |
| svgelements | 1.9.6 | only for the logo, through `uv run --with` |
| Quarto | 1.11.9, as in CI | only for the guide; it carries its own Typst and Pandoc |

Freerouting is not in the repository. Download the jar into `layout/work/`
(git-ignored):

    https://github.com/freerouting/freerouting/releases/download/v2.5.0/freerouting-2.5.0.jar
    sha256 f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7

Use the jar, not the native `freerouting-cli` build from the same release:
the native one hung on this board, throwing from its board-snapshot code on
every pass and never writing a result.

## The steps

    sh layout/rebuild.sh        # from hardware/carrier, KiCad closed; about four minutes

does all of it and stops at the first step that fails. A board it stopped on
is not one to keep: `git checkout -- carrier.kicad_pcb`. What it runs, with
`layout/run.py` a wrapper that makes errors readable (see "Things that bite"):

    R="python3 layout/run.py"

    uv run --locked python carrier.py                 # carrier.net, from the schematic
    $R layout/strip.py carrier.kicad_pcb              # back to unplaced footprints
    $R layout/netlist.py                              # footprints, fields and pad nets, from carrier.net
    $R layout/place.py                                # positions, outline, keep-out, licence text
    $R layout/route.py export                         # layout/work/carrier.dsn
    (cd layout/work && java -jar freerouting-2.5.0.jar \
        -de carrier.dsn -do carrier.ses -mp 30 -mt 2 > fr.log 2>&1)
    grep "Auto-routing stage completed" layout/work/fr.log     # must say "(0 unrouted and 0 violations)"
    $R layout/route.py import                         # tracks in, ground poured on both layers
    $R layout/logo.py place layout/work/logo.json     # the logo, back silkscreen (see below)
    $R layout/silk.py $(python3 layout/refs.py K1 K2 J_STOP J_SENSE)   # labels: SMD to Fab, these four moved clear
    $R layout/stitch.py carrier.kicad_pcb             # 119 ground vias
    sh layout/drc.sh carrier.kicad_pcb layout/work/drc.rpt     # nothing found, of any kind
    uv run --locked python check.py                   # the layout matches the schematic, pad for pad
    git diff --stat carrier.kicad_pro                 # must be empty

Freerouting is about one minute of the four. `java` must be Java 25 or later.

The logo needs its polygons first, once, from `layout/chs-logo-cutout.svg`:

    uv run --no-project --with svgelements==1.9.6 python layout/logo.py flatten layout/chs-logo-cutout.svg layout/work/logo.json

That file is Cambridge Hackspace's logo, the cutout version with the icons
only. It is the Hackspace's own mark: the hardware licence covers this board,
not use of the logo on anything else.

Afterwards, the things built from the board: `python3 fab.py`, then
`python3 layout/run.py layout/fabcheck.py` on what it wrote, and the guide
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
  netlist disagree about what is on the board, or if a part is left with
  no position on it. It adds no footprints: that is `netlist.py`.
- **`netlist.py`** does what KiCad's *File → Import → Netlist* does: every
  part's footprint on the board under the netlist's ID, with its reference,
  value and fields, and every pad on its net. It adds a footprint for a new
  part, removes one for a part that has gone, and replaces one whose
  footprint name changed in `carrier.py`. It keeps a footprint that is
  already there as it is, so the copper under a part changes only when
  someone means it to. `check.py` reads the result back as text.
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
- **`refs.py`** turns SKiDL tags into references (`J_STOP` → `J9`), from
  `carrier.net`. References are numbered in the order `carrier.py` makes its
  parts and move when one is added; tags do not.
- **`drc.sh`** is KiCad's design-rule check as a gate. It refills the pours
  first, counts errors and warnings alike, and requires all three of KiCad's
  counts (violations, unconnected pads, footprint errors) to be zero. It
  refuses a board with no `.kicad_pro` or no `fp-lib-table` beside it.
- **`drc-selftest.sh`** breaks copies of the board the ways a bad rebuild
  would, and requires `drc.sh` to refuse each for the right reason and to pass
  the board as it is.
- **`fabcheck.py`** reads `fab.py`'s outputs back against the board and the
  schematic: holes, outline, each Gerber, the zip, and both variants' BOM and
  placement files. The carrier README's "Ordering" says what for.
- **`sameboard.py`** says whether two boards are the same to a fab: it plots
  and drills both and compares what the files draw, whatever order they draw
  it in. A rebuilt board never matches the committed one byte for byte, nor
  its Gerbers line for line: KiCad gives every track a new ID and plots in
  the order of the IDs. Nothing is compared approximately. A pour's outline
  is first brought to one form, since KiCad begins it at another corner or
  puts one more point along a straight edge from one fill to the next, and
  must then match to the millionth of a millimetre like everything else.
  `battery.sh` uses it to say the committed board is what `rebuild.sh`
  makes.
- **`sameboard-selftest.sh`** changes copies of the board in one small way
  each (a track, a via, a label, a part, a pad's net, a pour) and requires
  `sameboard.py` to tell every one apart, and to pass copies changed only
  the ways a rebuild changes a board.
- **`rebuild.sh`** is the steps above, each one a gate; **`guest-setup.sh`**
  installs what they need on a fresh Ubuntu 26.04 machine; **`battery.sh`**
  is everything, and leaves the fabrication files with their checksums and
  the rendered guide.

## Changing things

- **Move or rotate a part, resize the board:** edit `place.py`, then run all
  the steps. There is no incremental route: Freerouting starts from nothing
  each time. On this board it has given the same result every run.
- **Change the schematic** (`carrier.py`): give any new part a line in
  `place.py`, then run all the steps. `netlist.py` brings the footprints and
  their nets into line; `place.py` stops if a part has no position. A new
  part renumbers the references after it, on the silkscreen and in the guide:
  search `guide/guide.qmd` for the ones it names.
- **A small fix by hand in KiCad** is lost the next time the steps are run,
  and until then `battery.sh` fails: the committed board is no longer the one
  the scripts make. Put it in a script.
- **Net class or design-rule changes** go in `carrier.kicad_pro`, by hand or
  in KiCad's Board Setup, and are committed deliberately.

After any of these, `check.py` (schematic and layout agree), `drc.sh`
(nothing found), then `fab.py` and `fabcheck.py` are the checks. Routing is
redone whole, so look the board over in KiCad as well: the scripts say it is
correct, not that it is the routing you would have chosen.

## Things that bite

- **A Python error becomes a segmentation fault.** Any exception in a script
  holding a loaded board kills the interpreter while it builds the traceback,
  with no message. `layout/run.py` prints the error and line and exits. Use it
  for every script here.
- **After `board.Remove(...)`, the board's lists come back untyped.**
  `board.Zones()`, `GetDrawings()` and `GetTracks()` then yield bare SWIG
  objects with no methods (KiCad 10.0.8 and 10.0.9). Collect everything first, remove
  afterwards, as `place.py` and `strip.py` do.
- **Two handles on one pcbnew object are not `is` each other.** Every call
  such as `footprint.Reference()` returns a new Python wrapper, so
  `a is not b` is always true. `silk.py` skipped a label's own old position
  that way, and so never skipped it. Compare references or UUIDs.
- **`carrier.kicad_pro` holds the rules, and KiCad can rewrite it.** During
  the first layout it came back changed (default settings added) after script
  and DRC runs, and was restored each time with
  `git checkout -- carrier.kicad_pro`. In the 2026-12-12 and 2026-12-13 runs
  it was left alone; `rebuild.sh` compares it at the end. Worse: a board loaded with
  no `.kicad_pro` beside it gets default rules and no net classes, and saving
  it under another name writes a default project file over that name's.
  Always copy the two files together.
- **`fp-lib-table` goes with them.** It is what lets DRC compare each
  footprint on the board with KiCad's library, and `drc.sh` refuses a board
  without one.
- **KiCad's ground pours depend on its version.** A newer KiCad can fill a
  pour differently and find, or stop finding, a starved thermal relief. DRC's
  verdict belongs to the KiCad it ran on; `fabcheck.py` refuses Gerbers whose
  copper is not the stored board's.
- **Small changes move the routing a lot.** Freerouting gives the same result
  for the same input, and a different one when a part moves 2 mm or two pins
  of a net swap order. One placement left ground pads in a relay's driver short
  of thermal spokes (a DRC error); turning that column of parts cured it.
  Fix such a thing in `place.py`, not in the rules.
- **`carrier.net` is git-ignored**, so a fresh checkout, or a copy made by a
  tool that honours `.gitignore`, has none. `carrier.py` writes it.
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
  `check.py`'s fourth check compares both for every part, and `netlist.py`
  matches footprints to parts by the path.

## Assumed, to confirm before ordering

- The RC522's header: its row of pins 13.65 mm from the two holes at its
  end of the module, its SDA pin 7.7 mm in from the nearer of them, as
  measured on one module (the carrier README says how). `check.py` holds J7
  to that. Whether a module from another maker has its header in the same
  place is not known: try one on the board before buying many.
- The RC522's pin order: seen from the module's component side with the
  antenna to the right, SDA at the top to 3.3V at the bottom, so J7's pin 1
  (SDA) is the highest on the board. `check.py` holds the socket to that
  order, which was read off the same module.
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

Before the first order (2026-12-13) a review found two faults in the
schematic, both of which every check then passed: the two LM66100s had their
enables on ground, which makes each a closed switch and ties USB to the 7-36 V
converter's output; and the RC522's socket was numbered end for end. Fixing
them, with a third LM66100 in place of the Schottky at the XIAO's 5V pin,
capacitors at the USB input and at that pin, and the XIAO moved 2 mm clear of
an LCD standoff, meant new parts. That is what `netlist.py` was written for;
`rebuild.sh`, `drc.sh` and its self-test, `refs.py` and `fabcheck.py` came
with it, and `check.py` gained its checks six to eight. The board was rebuilt
whole on an Ubuntu 26.04 virtual machine, because the machine the work was
done on has a KiCad with no Python module. The routing is therefore not the
routing of the first layout.

`sameboard.py` was written the same day, to say whether a rebuild gives the
committed board again. It did not: the copper and the holes came back the
same every time, and the labels of K1 and K2 came back in one of two places
by turns. `silk.py` kept each label clear of where it had last been put (see
"Things that bite"). With that fixed, a rebuild of the committed board is the
committed board, and `battery.sh` requires it.
