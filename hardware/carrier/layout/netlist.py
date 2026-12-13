"""Bring the board's footprints into line with carrier.net: what KiCad's
*File -> Import -> Netlist* does, as a script, so a schematic change needs no
hand in the board editor.

    python3 layout/run.py layout/netlist.py     # from hardware/carrier, KiCad closed

For every part in the netlist: its footprint is on the board (added from
KiCad's library if it was not), carries the netlist's reference, value and
fields, and every pad has the net and pin type the netlist gives it, or none.
A footprint on the board for a part the netlist no longer has is removed.
Parts are matched by their path, the netlist's own ID for them, so a part
whose reference was renumbered keeps its footprint.

It does not place anything (a new footprint is parked beside the board for
place.py) and it does not touch tracks: it refuses a board that has any,
since a track keeps the net it was drawn on. Run it after strip.py.

A footprint already on the board is kept as it is, not reloaded from the
library, so the copper under a part only changes when someone means it to:
by giving the part another footprint in carrier.py, which replaces it here
and says so.

check.py's fifth check reads the result back as text and compares every pad
with the schematic, which is what says this script did its job."""

import os
import re
import sys

import pcbnew

BOARD = "carrier.kicad_pcb"
NETLIST = "carrier.net"
FPDIR = os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")
# Fields the netlist does not own: KiCad's own two, and the footprint's name.
OWN = ("Reference", "Value", "Footprint")

TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)')


def sexpr(text):
    stack = [[]]
    for quoted, paren, bare in TOKEN.findall(text):
        if paren == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif paren == ")":
            stack.pop()
        else:
            stack[-1].append(bare or re.sub(r"\\(.)", r"\1", quoted))
    return stack[0][0]


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def text(node, name):
    found = kids(node, name)
    return found[0][1] if found and len(found[0]) > 1 else ""


tree = sexpr(open(NETLIST).read())
parts = {}  # path -> what the netlist says of the part
for comp in kids(kids(tree, "components")[0], "comp"):
    fields = {}
    for f in kids(kids(comp, "fields")[0], "field"):
        fields[text(f, "name")] = f[2] if len(f) > 2 else ""
    # A comp's own tstamps is its UUID; the one inside sheetpath is the sheet's.
    path = "/" + text(comp, "tstamps")
    assert path not in parts, f"two parts share the path {path}"
    parts[path] = {"ref": text(comp, "ref"), "value": text(comp, "value"),
                   "fpid": text(comp, "footprint"), "fields": fields}
nodes = {}  # (ref, pad number) -> (net, pin type, pin function)
for net in kids(kids(tree, "nets")[0], "net"):
    for node in kids(net, "node"):
        key = (text(node, "ref"), text(node, "pin"))
        assert key not in nodes, f"{key} is on two nets"
        nodes[key] = (text(net, "name"), text(node, "pintype"), text(node, "pinfunction"))
# Every field name the netlist uses on any part: on a part it gives no such
# field, one left on the board is stale.
managed = {name for p in parts.values() for name in p["fields"]} - set(OWN) - {"Datasheet", "Description"}

b = pcbnew.LoadBoard(BOARD)
assert not list(b.GetTracks()), "the board has tracks: run layout/strip.py first"
on_board = {}
for f in b.GetFootprints():
    path = f.GetPath().AsString()
    assert path not in on_board, f"two footprints share the path {path}"
    on_board[path] = f
dropped = [f for path, f in on_board.items() if path not in parts]


def net(name):
    found = b.FindNet(name)
    if found is None:
        found = pcbnew.NETINFO_ITEM(b, name)
        b.Add(found)
    return found


added, replaced, outgoing, renumbered, rewired = [], [], [], [], 0
for path, part in parts.items():
    f = old = on_board.get(path)
    if old is not None and old.GetFPIDAsString() != part["fpid"]:
        replaced.append(f"{part['ref']} {old.GetFPIDAsString()} -> {part['fpid']}")
        outgoing.append(old)
        f = None
    if f is None:
        lib, name = part["fpid"].split(":", 1)
        f = pcbnew.FootprintLoad(f"{FPDIR}/{lib}.pretty", name)
        assert f is not None, f"{part['ref']}: no footprint {part['fpid']} under {FPDIR}"
        f.SetFPIDAsString(part["fpid"])  # the library hands it over without its library's name
        f.SetPath(pcbnew.KIID_PATH(path))
        f.SetSheetname("/")
        f.SetPosition(pcbnew.VECTOR2I_MM(250 + (len(added) + len(replaced)) * 12, 220))
        b.Add(f)
        if old is None:
            added.append(part["ref"])
    if f.GetReference() != part["ref"]:
        if f is old:
            renumbered.append(f"{f.GetReference()}->{part['ref']}")
        f.SetReference(part["ref"])
    f.SetValue(part["value"])
    for name, value in part["fields"].items():
        if name in OWN or (not value and not f.HasField(name)):
            continue
        new = not f.HasField(name)
        f.SetField(name, value)
        if new:  # as the import makes them: unseen, on the part's fabrication layer
            field = f.GetField(name)
            field.SetVisible(False)
            field.SetLayer(pcbnew.B_Fab if f.IsFlipped() else pcbnew.F_Fab)
            field.SetPosition(f.GetPosition())
    for name in managed - set(n for n, v in part["fields"].items() if v):
        if f.HasField(name):
            f.Remove(f.GetField(name))

    numbers = set()
    for pad in f.Pads():
        number = pad.GetNumber()
        numbers.add(number)
        want, pintype, pinfunction = nodes.get((part["ref"], number), ("", "", ""))
        if pad.GetNetname() != want:
            rewired += 1
        if want:
            pad.SetNet(net(want))
        else:
            pad.SetNetCode(0)
        pad.SetPinType(pintype)
        pad.SetPinFunction(pinfunction)
    padless = sorted(pin for ref, pin in nodes if ref == part["ref"] and pin not in numbers)
    assert not padless, f"{part['ref']} ({part['fpid']}): the netlist connects pins {padless}, which have no pad"

unknown = sorted({ref for ref, _ in nodes} - {p["ref"] for p in parts.values()})
assert not unknown, f"the netlist's nets name parts it does not list: {unknown}"

removed = [f.GetReference() + " " + f.GetFieldText("SKiDL Tag") for f in dropped]
for f in dropped + outgoing:  # last: after a Remove, the board's lists come back untyped
    b.Remove(f)
pcbnew.SaveBoard(BOARD, b)
print(f"netlist: {len(parts)} parts; added {added or 'none'}; removed {removed or 'none'}; "
      f"footprint replaced {replaced or 'none'}; renumbered {renumbered or 'none'}; {rewired} pads changed net")
