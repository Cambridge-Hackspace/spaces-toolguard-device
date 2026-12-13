"""Put a logo on the back silkscreen, from an SVG.

    uv run --no-project --with svgelements==1.9.6 python layout/logo.py flatten LOGO.svg layout/work/logo.json
    python3 layout/logo.py place layout/work/logo.json

Two steps because they need different Pythons: svgelements is not in KiCad's,
and pcbnew is not in uv's. The logo goes on as board graphics, not as a
footprint, which a netlist import would delete. Run from hardware/carrier."""

import json
import sys

CENTRE = (164.0, 154.5)   # KiCad coordinates (board + 100 mm): in the antenna area
SIZE = 14.0               # mm across the SVG's viewBox


def flatten(svg_path, out):
    """The SVG's filled paths as polygons, in the SVG's own units."""
    from svgelements import SVG, Close, Move, Path, Shape
    svg = SVG.parse(svg_path)
    paths = []
    for el in svg.elements():
        if not isinstance(el, Shape) or el.fill is None or el.fill.value is None:
            continue
        p = Path(el)
        p.reify()
        subs, cur = [], []
        for seg in p:
            if isinstance(seg, (Move, Close)):
                if len(cur) > 2:
                    subs.append(cur)
                cur = [(seg.end.x, seg.end.y)] if isinstance(seg, Move) else []
                continue
            n = 1 if seg.__class__.__name__ == "Line" else 24   # curves as 24 chords
            for i in range(1, n + 1):
                pt = seg.point(i / n)
                cur.append((pt.x, pt.y))
        if len(cur) > 2:
            subs.append(cur)
        paths.append({"fill": str(el.fill), "subpaths": subs})
    vb = svg.viewbox
    json.dump({"viewbox": [vb.x, vb.y, vb.width, vb.height], "paths": paths}, open(out, "w"))
    print(len(paths), "filled paths;", sum(len(p["subpaths"]) for p in paths), "subpaths")


def place(logo_json, board="carrier.kicad_pcb"):
    import pcbnew
    d = json.load(open(logo_json))
    vx, vy, vw, vh = d["viewbox"]
    k = SIZE / vw

    def pt(x, y):
        # Centred, scaled, and mirrored left-right: it is read from the back.
        return pcbnew.VECTOR2I(pcbnew.FromMM(CENTRE[0] - (x - (vx + vw / 2)) * k),
                               pcbnew.FromMM(CENTRE[1] + (y - (vy + vh / 2)) * k))

    b = pcbnew.LoadBoard(board)
    for g in b.GetDrawings():
        if g.GetLayer() == pcbnew.B_SilkS and isinstance(g, pcbnew.PCB_SHAPE) and g.GetShape() == pcbnew.SHAPE_T_POLY:
            sys.exit("a polygon is already on the back silkscreen; not adding the logo twice")
    total = pcbnew.SHAPE_POLY_SET()
    for path in d["paths"]:
        shape = pcbnew.SHAPE_POLY_SET()
        for sub in path["subpaths"]:
            ring = pcbnew.SHAPE_POLY_SET()
            ring.NewOutline()
            for x, y in sub:
                p = pt(x, y)
                ring.Append(p.x, p.y)
            shape.BooleanXor(ring)        # even-odd: an icon inside a circle is a hole
        total.BooleanAdd(shape)
    total.Fracture()                      # holes into slits: one outline per piece, as silkscreen needs
    for i in range(total.OutlineCount()):
        s = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_POLY)
        one = pcbnew.SHAPE_POLY_SET()
        one.AddOutline(total.Outline(i))
        s.SetPolyShape(one)
        s.SetLayer(pcbnew.B_SilkS)
        s.SetFilled(True)
        s.SetWidth(0)
        b.Add(s)
    pcbnew.SaveBoard(board, b)
    print("logo:", total.OutlineCount(), "polygons")


if __name__ == "__main__":
    {"flatten": flatten, "place": place}[sys.argv[1]](*sys.argv[2:])
