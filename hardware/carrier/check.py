"""Checks the carrier's schematic against the firmware, and against its own
footprints (#25). `uv run python check.py`; exits non-zero on any failure.

1. **The pin map.** For every pin role in the firmware's board file
   (toolguard-fw/boards/c5-xiao-carrier.toml), the net named for that role
   must reach the XIAO pad whose GPIO the board file names -- and only that
   pad. Every XIAO pad the board wires must be a role the firmware has.
   Either side moving without the other fails here.
2. **Pins against pads.** Every connected pin of every part must exist as a
   pad on its footprint, read from KiCad's own .kicad_mod. A symbol and a
   footprint numbered differently would otherwise make a board whose wires
   go to the wrong legs.
3. **ERC is clean**: no errors and no warnings. Intentional exceptions are
   declared in carrier.py, so a new warning always means something.
4. **The layout matches the schematic.** Every part is on carrier.kicad_pcb
   under the ID the netlist gives it, with the same footprint, reference and
   tag, and not excluded from the BOM or placement; and the board has nothing
   the schematic doesn't. A footprint that differs is one KiCad's "Update PCB
   from Schematic" replaces or orphans. Read as text, so no pcbnew is needed.
5. **Every pad carries its pin's net.** Each pad of each footprint on the
   board has the net the schematic gives that pin; a pad whose pin is
   unconnected, or that has no pin, has none. A layout made from an older
   netlist has every part and still wires some of them wrongly.
6. **The ideal diodes block reverse current.** Each LM66100 has its enable
   on its own output and its status pin grounded, as its datasheet asks. With
   the enable grounded the part is a closed switch, and two of them join
   their two supplies together.
7. **The modules fit the way they plug in.** The RC522's socket and the
   XIAO's two sockets are checked pad by pad, by position on the board,
   against each module's own pin order as written down here. The netlist
   cannot see a socket turned end for end: every net still reaches a pad.
   The RC522's socket is also held to where the header is on the module,
   measured from the two mounting holes beside it: a socket in the right
   order and half a millimetre off does not let the module's screws in.
   The module's other two holes are held to nothing here.
   This does not prove the tables below match the modules. The RC522's
   order and its header's place were read off one module on the bench; the
   XIAO's are Seeed's as published.
8. **The Qwiic port is in Qwiic's order**: GND, 3.3 V, SDA, SCL from the
   connector's pin 1. A cable is keyed and cannot be turned, so a port in
   another order puts 3.3 V across whatever is plugged in.
"""

import io
import math
import os
import re
import sys
import tomllib
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD = os.path.join(HERE, "..", "..", "toolguard-fw", "boards", "c5-xiao-carrier.toml")
FOOTPRINTS = os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")
LAYOUT = os.path.join(HERE, "carrier.kicad_pcb")

failures = []


def fail(msg):
    failures.append(msg)


def pin_map(design, board):
    roles, xiao = design["roles"], design["xiao"]
    pins, pads = board["pins"], board["pads"]
    gpio_to_pad = {gpio: pad for pad, gpio in pads.items()}
    seen_pads = set()
    for role, gpio in pins.items():
        pad = gpio_to_pad.get(gpio)
        if pad is None:
            # On the XIAO itself, not an edge pad: setup is its BOOT button.
            continue
        net = roles.get(role.upper())
        if net is None:
            fail(f"pin map: the firmware's `{role}` (GPIO{gpio}, XIAO {pad}) has no net "
                 f"`{role.upper()}` on the board")
            continue
        reached = sorted(p for p, socket_pin in xiao.items()
                         if socket_pin.net is not None and socket_pin.net is net)
        if reached != [pad]:
            fail(f"pin map: `{role}` is GPIO{gpio}, XIAO {pad}, in the firmware, but its net "
                 f"reaches XIAO {reached or 'nothing'} on the board")
        seen_pads.add(pad)
    for pad, socket_pin in xiao.items():
        if pad in ("5V", "GND", "3V3") or pad in seen_pads:
            continue
        if socket_pin.net is not None and socket_pin.is_connected():
            fail(f"pin map: XIAO {pad} (GPIO{pads.get(pad)}) is wired on the board "
                 f"(net {socket_pin.net.name}) but is no role in the firmware")


def footprint_pads(fp):
    lib, name = fp.split(":", 1)
    path = os.path.join(FOOTPRINTS, f"{lib}.pretty", f"{name}.kicad_mod")
    with open(path) as f:
        text = f.read()
    return set(re.findall(r'\(pad\s+"([^"]*)"', text))


def pins_against_pads(circuit):
    for part in circuit.parts:
        if not part.footprint:
            fail(f"pads: {part.ref} ({part.name}) has no footprint")
            continue
        try:
            pads = footprint_pads(part.footprint)
        except FileNotFoundError:
            fail(f"pads: {part.ref}'s footprint {part.footprint} is not in KiCad's library")
            continue
        for p in part.pins:
            if p.is_connected() and str(p.num) not in pads:
                fail(f"pads: {part.ref} pin {p.num} ({p.name}) is connected, but "
                     f"{part.footprint} has no pad {p.num} (pads: {sorted(pads)})")


def layout_footprints():
    """The layout's footprints, read as text (no pcbnew needed): by path, the
    netlist ID KiCad links each to its part."""
    with open(LAYOUT) as fh:
        text = fh.read()
    found = {}
    for block in re.split(r"\n\t\(footprint ", text)[1:]:
        prop = dict(re.findall(r'\(property "([^"]+)" "([^"]*)"', block))
        path = re.search(r'\(path "/([^"]+)"\)', block)
        found[path.group(1) if path else None] = {
            "fpid": re.match(r'"([^"]+)"', block).group(1),
            "ref": prop.get("Reference"),
            "tag": prop.get("SKiDL Tag"),
            "value": prop.get("Value"),
            "MPN": prop.get("MPN", ""),
            "Note": prop.get("Note", ""),
            "DNP": prop.get("DNP", ""),
            "excluded": bool(re.search(r"\(attr [^)]*exclude_from_(bom|pos_files)", block)),
        }
    return found


def layout_matches(circuit):
    """Every part is on the layout as the netlist describes it, and nothing
    else is. A footprint that differs (library, reference, tag) is one that
    KiCad's "Update PCB from Schematic" replaces or orphans, losing its place.
    Its value, part number, note and not-fitted mark are what fab.py writes
    the order from, and it reads them off the board, not from here."""
    import uuid

    from skidl.tools.kicad10.gen_netlist import namespace_uuid

    layout = layout_footprints()
    expected = set()
    for part in circuit.parts:
        path = str(uuid.uuid5(namespace_uuid, part.hiername))
        expected.add(path)
        fp = layout.get(path)
        if fp is None:
            fail(f"layout: {part.ref} ({part.tag}) is not on the board")
            continue
        for what, want in (("fpid", part.footprint), ("ref", part.ref), ("tag", part.tag),
                           ("value", str(part.value)), ("MPN", part.fields.get("MPN", "")),
                           ("Note", part.fields.get("Note", "")), ("DNP", part.fields.get("DNP", ""))):
            if fp[what] != want:
                fail(f"layout: {part.ref}'s {what} is {fp[what]!r} on the board, {want!r} in the schematic")
        if fp["excluded"]:
            fail(f"layout: {part.ref} is excluded from the BOM or placement on the board")
    for path, fp in layout.items():
        if path not in expected:
            fail(f"layout: {fp['ref']} ({fp['fpid']}) is on the board but not in the schematic")


TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)')


def sexpr(text):
    """A KiCad file as nested lists; every atom a string."""
    stack = [[]]
    for quoted, paren, bare in TOKEN.findall(text):
        if paren == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif paren == ")":
            stack.pop()
        else:
            stack[-1].append(bare or quoted)
    return stack[0][0]


def children(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def layout_pads():
    """Each footprint on the board, by its netlist ID: its reference, its side
    and its pads, each with its number, its net and where it is on the board
    in mm. A pad is stored relative to its footprint, which is stored with a
    rotation; KiCad's y axis points down and its angles run anticlockwise."""
    with open(LAYOUT) as fh:
        tree = sexpr(fh.read())
    found = {}
    for fp in children(tree, "footprint"):
        at = children(fp, "at")[0]
        x, y, turn = float(at[1]), float(at[2]), math.radians(float(at[3]) if len(at) > 3 else 0)
        prop = {p[1]: p[2] for p in children(fp, "property")}
        path = children(fp, "path")
        pads = []
        for pad in children(fp, "pad"):
            px, py = (float(v) for v in children(pad, "at")[0][1:3])
            net = children(pad, "net")
            pads.append({
                "num": pad[1],
                "net": net[0][-1] if net else None,
                "x": x + px * math.cos(turn) + py * math.sin(turn),
                "y": y - px * math.sin(turn) + py * math.cos(turn),
            })
        found[path[0][1].lstrip("/") if path else None] = {
            "ref": prop.get("Reference"),
            "tag": prop.get("SKiDL Tag"),
            "front": children(fp, "layer")[0][1] == "F.Cu",
            "pads": pads,
        }
    return found


def part_path(part):
    import uuid

    from skidl.tools.kicad10.gen_netlist import namespace_uuid

    return str(uuid.uuid5(namespace_uuid, part.hiername))


def net_of(pin):
    return pin.net.name if pin.is_connected() else None


def pad_nets(circuit, layout):
    """Every pad on the board carries the net of its pin, and nothing else
    carries one. KiCad names the pad of an unconnected pin `unconnected-...`
    when it names it at all."""
    for part in circuit.parts:
        fp = layout.get(part_path(part))
        if fp is None:
            continue  # layout_matches has said so
        want = {str(p.num): net_of(p) for p in part.pins}
        seen = set()
        for pad in fp["pads"]:
            seen.add(pad["num"])
            net, have = want.get(pad["num"]), pad["net"]
            if net is None and have is not None and not have.startswith("unconnected-"):
                fail(f"nets: {part.ref} pad {pad['num']!r} is on {have} on the board, "
                     f"and on nothing in the schematic")
            elif net is not None and have != net:
                fail(f"nets: {part.ref} pad {pad['num']} is on {have or 'nothing'} on the board, "
                     f"{net} in the schematic")
        for num, net in want.items():
            if net is not None and num not in seen:
                fail(f"nets: {part.ref} pin {num} ({net}) has no pad on the board")


def ideal_diodes(circuit):
    """TI SLVSEZ8A: ~CE on VOUT is the reverse-current-blocking connection
    (8.3.2); ~CE on GND is a switch that is always closed (8.3.1) and conducts
    both ways; ~CE must not float; an unused ST goes to GND (pin table)."""
    found = 0
    for part in circuit.parts:
        if not part.name.startswith("LM66100"):
            continue
        found += 1
        pins = {p.name: net_of(p) for p in part.pins}
        if pins["~{CE}"] is None or pins["~{CE}"] != pins["VOUT"]:
            fail(f"ideal diode: {part.ref} ({part.tag}) has ~CE on {pins['~{CE}'] or 'nothing'}, "
                 f"not on its own output ({pins['VOUT']}): it would not block reverse current")
        if pins["ST"] != "GND":
            fail(f"ideal diode: {part.ref} ({part.tag}) has ST on {pins['ST'] or 'nothing'}, not GND")
        if pins["VIN"] is None or pins["VIN"] == pins["VOUT"] or pins["GND"] != "GND":
            fail(f"ideal diode: {part.ref} ({part.tag}) is wired VIN {pins['VIN']}, "
                 f"VOUT {pins['VOUT']}, GND {pins['GND']}")
    if not found:
        fail("ideal diode: the board has no LM66100, so this check checked nothing")


# The RC522 module (the common blue board) seen from its component side with
# its antenna to the right: the header runs down its left edge, and reads from
# the top. Written out here, and the signals' nets with it, rather than read
# from carrier.py or layout/place.py: those are what is being checked.
RC522_HEADER = ("SDA", "SCK", "MOSI", "MISO", "IRQ", "GND", "RST", "3.3V")
RC522_NETS = {"SDA": "RC_SDA", "SCK": "RC_SCK", "MOSI": "RC_MOSI", "MISO": "RC_MISO",
              "IRQ": None, "GND": "GND", "RST": "+3V3", "3.3V": "+3V3"}
# Where that header is on the module, from the two mounting holes at the
# header's end, which is what the fit depends on. Measured on one module,
# off two photographs scaled by the header's own pitch (the README has the
# figures and what they were checked against).
RC522_ROW_TO_HOLES = 13.65  # mm, towards the antenna
RC522_HOLE_TO_SDA = 7.7  # mm, down the header from the hole on SDA's side
RC522_HOLES_APART = 34.15  # mm, those two holes, by caliper and by the photographs
# The XIAO seen from its component side with its USB-C at the top: the left
# row and the right row, each from the USB end (Seeed's pinout). The rows are
# 15.24 mm apart and the pins 2.54 mm.
XIAO_LEFT = ("D0", "D1", "D2", "D3", "D4", "D5", "D6")
XIAO_RIGHT = ("5V", "GND", "3V3", "D10", "D9", "D8", "D7")
NEAR = 0.05  # mm


def by_tag(layout, tag):
    hits = [fp for fp in layout.values() if fp["tag"] == tag]
    if len(hits) != 1:
        fail(f"modules: {len(hits)} footprints tagged {tag} on the board")
        return None
    return hits[0]


def centre(pads):
    return sum(p["x"] for p in pads) / len(pads), sum(p["y"] for p in pads) / len(pads)


def rc522_fits(layout):
    """The module sits on the front, face up, its antenna over its four
    standoff holes. So, looking at the front of the board with the antenna
    to the right of the socket, the socket's pads read SDA..3.3V downwards;
    and the same turned with the board, whichever way the antenna points."""
    socket = by_tag(layout, "J_RC522")
    holes = [by_tag(layout, f"H_RC{i}") for i in (1, 2, 3, 4)]
    if socket is None or None in holes:
        return
    if not socket["front"]:
        fail("modules: the RC522's socket is on the back; its module is read from the front")
        return
    # The module's own axes, from its holes. The two holes at the header's
    # end are the two nearest the socket, and they are level with each other
    # on the module, so the line through them runs along the header. The
    # antenna is towards the other two.
    sx, sy = centre(socket["pads"])
    spots = sorted((h["pads"][0] for h in holes),
                   key=lambda h: math.hypot(h["x"] - sx, h["y"] - sy))
    near, far = spots[:2], spots[2:]
    dx, dy = near[1]["x"] - near[0]["x"], near[1]["y"] - near[0]["y"]
    span = math.hypot(dx, dy)
    ax, ay = -dy / span, dx / span
    (nx, ny), (fx, fy) = centre(near), centre(far)
    if (fx - nx) * ax + (fy - ny) * ay < 0:
        ax, ay = -ax, -ay
    # "Down the header" for an antenna pointing right (1, 0) is (0, 1): y is down.
    down = (-ay, ax)
    pads = sorted(socket["pads"], key=lambda p: p["x"] * down[0] + p["y"] * down[1])
    across = max(abs((p["x"] - sx) * ax + (p["y"] - sy) * ay) for p in pads)
    if len(pads) != 8 or across > NEAR:
        fail(f"modules: the RC522's socket is not a row of 8 square to its antenna "
             f"({len(pads)} pads, {across:.2f} mm out of line)")
        return
    for signal, pad in zip(RC522_HEADER, pads):
        want, have = RC522_NETS[signal], pad["net"]
        if have != want and not (want is None and have.startswith("unconnected-")):
            fail(f"modules: the RC522's {signal} pin lands on J_RC522 pad {pad['num']}, "
                 f"which is {have or 'unconnected'}, not {want or 'unconnected'}: "
                 f"the socket is the wrong way round for the module")
    near.sort(key=lambda h: h["x"] * down[0] + h["y"] * down[1])  # SDA's side first
    if abs(span - RC522_HOLES_APART) > NEAR:
        fail(f"modules: the two mounting holes at the RC522's header end are {span:.2f} mm "
             f"apart, and the module's are {RC522_HOLES_APART} mm")
    # Each end of the row against the line through the two holes. The row's
    # middle would do for a socket moved bodily, and would let through a hole
    # out of place by twice what either end does.
    for signal, pad in ((RC522_HEADER[0], pads[0]), (RC522_HEADER[-1], pads[-1])):
        along = (near[0]["x"] - pad["x"]) * ax + (near[0]["y"] - pad["y"]) * ay
        if abs(along - RC522_ROW_TO_HOLES) > NEAR:
            fail(f"modules: the RC522's {signal} pad is {along:.2f} mm from the line of the two "
                 f"mounting holes at its end of the module, and the module's header is "
                 f"{RC522_ROW_TO_HOLES} mm from it")
    drop = (pads[0]["x"] - near[0]["x"]) * down[0] + (pads[0]["y"] - near[0]["y"]) * down[1]
    if abs(drop - RC522_HOLE_TO_SDA) > NEAR:
        fail(f"modules: the RC522's SDA pad is {drop:.2f} mm down from the mounting hole on its "
             f"side, and the module's SDA pin is {RC522_HOLE_TO_SDA} mm down from its")


def xiao_fits(design, layout):
    """Each XIAO pad's socket pin is where the XIAO's pad is: two rows of
    seven, in the XIAO's order, the right row to the right of the left one
    as seen from the side of the board the XIAO is on."""
    spot, sides = {}, set()
    for name, pin in design["xiao"].items():
        fp = layout.get(part_path(pin.part))
        pads = [p for p in fp["pads"] if p["num"] == str(pin.num)] if fp else []
        if len(pads) != 1:
            fail(f"modules: XIAO {name} has {len(pads)} pads on the board")
            return
        spot[name] = (pads[0]["x"], pads[0]["y"])
        sides.add(fp["front"])
    if len(sides) != 1 or set(spot) != set(XIAO_LEFT + XIAO_RIGHT):
        fail(f"modules: the XIAO's sockets are on both sides of the board, or its pads are "
             f"not the fourteen expected ({sorted(spot)})")
        return
    front = sides.pop()
    # Towards the USB end, from the board's own pads.
    ux, uy = spot["D0"][0] - spot["D6"][0], spot["D0"][1] - spot["D6"][1]
    span = math.hypot(ux, uy)
    ux, uy = ux / span, uy / span
    # To the right of "up" (0, -1) on the front is (1, 0); from the back it mirrors.
    rx, ry = (-uy, ux) if front else (uy, -ux)
    for row, names in ((0, XIAO_LEFT), (1, XIAO_RIGHT)):
        for i, name in enumerate(names):
            x = spot["D0"][0] + row * 15.24 * rx - i * 2.54 * ux
            y = spot["D0"][1] + row * 15.24 * ry - i * 2.54 * uy
            off = math.hypot(spot[name][0] - x, spot[name][1] - y)
            if off > NEAR:
                fail(f"modules: XIAO {name}'s socket pin is {off:.2f} mm from where the XIAO "
                     f"has that pad ({'front' if front else 'back'} of the board)")


# SparkFun's Qwiic, on a JST SH: pin 1 black GND, 2 red 3.3 V, 3 blue SDA,
# 4 yellow SCL. The firmware's roles SDA and SCL are those nets' names.
QWIIC = ("GND", "+3V3", "SDA", "SCL")


def qwiic_order(circuit):
    ports = [part for part in circuit.parts if part.tag == "J_QWIIC"]
    if len(ports) != 1:
        fail(f"qwiic: {len(ports)} parts tagged J_QWIIC")
        return
    have = tuple(net_of(ports[0][n]) for n in (1, 2, 3, 4))
    if have != QWIIC:
        fail(f"qwiic: pins 1-4 are {have}, and a Qwiic cable brings {QWIIC}")


def main():
    with open(BOARD, "rb") as f:
        board = tomllib.load(f)

    sink = io.StringIO()
    with redirect_stdout(sink), redirect_stderr(sink):
        import builtins

        import carrier
        from skidl import erc_logger

        # Installed as a builtin by SKiDL, like NC; not exported.
        default_circuit = builtins.default_circuit

        design = carrier.build()
        default_circuit.ERC()

    pin_map(design, board)
    pins_against_pads(default_circuit)
    layout_matches(default_circuit)
    layout = layout_pads()
    pad_nets(default_circuit, layout)
    ideal_diodes(default_circuit)
    rc522_fits(layout)
    xiao_fits(design, layout)
    qwiic_order(default_circuit)
    errors, warnings = erc_logger.error.count, erc_logger.warning.count
    if errors or warnings:
        fail(f"ERC: {errors} errors and {warnings} warnings; run carrier.py to see them")

    if failures:
        print(f"{len(failures)} problem(s):")
        for msg in failures:
            print("  -", msg)
        sys.exit(1)
    print(f"ok: pin map matches {os.path.relpath(BOARD, HERE)}; "
          f"{len(default_circuit.parts)} parts' pins all exist as pads; ERC clean; "
          f"the layout has every part, as the schematic describes it, and every pad its net; "
          f"the ideal diodes block; the RC522 and the XIAO fit their sockets; "
          f"the Qwiic port is in order")


if __name__ == "__main__":
    main()
