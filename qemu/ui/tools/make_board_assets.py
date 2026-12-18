#!/usr/bin/env python3
"""Build the UI's board drawing and geometry from the mainboard's KiCad files.

Writes ui/assets/pcb-front.svg (the front of the board: substrate, copper,
mask openings, silkscreen and holes, in board millimetres) and
ui/assets/board.json (board size and the centres of the parts the UI puts
controls over). Run it after changing the PCB; needs kicad-cli (KiCad 8+).

    python3 ui/tools/make_board_assets.py [--kicad-cli PATH]
"""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kicad_sexpr import find, first, parse  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PCB = os.path.join(REPO, "hardware", "mainboard", "gbc-cm4-aio.kicad_pcb")
ASSETS = os.path.abspath(os.path.join(HERE, "..", "assets"))

# Parts the UI places controls or lights over, by reference designator
PARTS = {
    "SW2": "up", "SW5": "down", "SW7": "left", "SW6": "right",
    "SW9": "a", "SW8": "b", "SW13": "x", "SW12": "y",
    "SW10": "start", "SW11": "select",
    "SW3": "nav", "SW1": "power", "SW4": "rpiboot",
    "P1": "usb", "J2": "jack", "J7": "speaker",
    "D11": "led_3v3", "D10": "led_5v", "D5": "led_pwr", "D6": "led_act",
    "D3": "led_pg", "D7": "led_chg", "D4": "led_full",
}

# Blue solder mask and white silkscreen, as in the board's stackup
STYLE = (".substrate{fill:#1f4f96}"
         ".copper path{fill:#2b62ad}"
         ".openings path{fill:#d8b25a}"
         ".silk path{fill:#f2f2ee}"
         ".holes path{fill:#15171c}"
         "path.line{fill:none!important;stroke-linecap:round}"
         ".copper path.line{stroke:#2b62ad}"
         ".openings path.line{stroke:#d8b25a}"
         ".silk path.line{stroke:#f2f2ee}")

LAYERS = {
    "copper": "F.Cu",
    "openings": "F.Mask",
    "silk": "F.Silkscreen",
}


def kicad_cli_path(arg):
    if arg:
        return arg
    for cand in (shutil.which("kicad-cli"),
                 "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"):
        if cand and os.path.exists(cand):
            return cand
    sys.exit("kicad-cli not found; pass --kicad-cli")


def export_layer(cli, layer, out):
    subprocess.run([cli, "pcb", "export", "svg", "--layers", layer,
                    "--mode-single", "--page-size-mode", "2",
                    "--exclude-drawing-sheet", "--black-and-white",
                    "--drill-shape-opt", "2", "-o", out, PCB],
                   check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def layer_paths(svg_text):
    """The layer's shapes as (kind, d) pairs; kind is fill, stroke or hole."""
    out = []
    group_fill = None
    for tok in re.finditer(r'<g style="fill:(#[0-9A-Fa-f]{6})|</g>|'
                           r'<path style="([^"]*)"\s*d="([^"]*)"', svg_text):
        if tok.group(1):
            group_fill = tok.group(1).upper()
        elif tok.group(0) == "</g>":
            group_fill = None
        else:
            style, d = tok.group(2), " ".join(tok.group(3).split())
            if "fill:none" in style:
                kind = "stroke"
                width = re.search(r"stroke-width:([\d.]+)", style)
                out.append((kind, d, width.group(1) if width else "0.1"))
                continue
            fill = re.search(r"fill:(#[0-9A-Fa-f]{6})", style)
            colour = (fill.group(1) if fill else group_fill or "#000000")
            kind = "hole" if colour.upper() == "#FFFFFF" else "fill"
            out.append((kind, d, None))
    return out


def edge_items(pcb):
    for kind in ("gr_line", "gr_arc", "gr_circle", "gr_rect", "gr_poly"):
        for it in find(pcb, kind):
            if first(it, "layer")[1] == "Edge.Cuts":
                yield kind, it


def xy(node, key):
    p = first(node, key)
    return (float(p[1]), float(p[2])) if p else None


def arc_svg(s, m, e):
    """SVG arc from start through mid to end."""
    (ax, ay), (bx, by), (cx, cy) = s, m, e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
          + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
          + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    sweep = 1 if cross > 0 else 0
    a0 = math.atan2(ay - uy, ax - ux)
    a1 = math.atan2(cy - uy, cx - ux)
    span = (a1 - a0) % (2 * math.pi) if sweep else (a0 - a1) % (2 * math.pi)
    large = 1 if span > math.pi else 0
    return r, large, sweep


def outline_path(pcb, ox, oy):
    """Chain Edge.Cuts into closed SVG subpaths, board-relative."""
    segs, extra = [], []
    for kind, it in edge_items(pcb):
        if kind == "gr_line":
            segs.append(("L", xy(it, "start"), xy(it, "end"), None))
        elif kind == "gr_arc":
            segs.append(("A", xy(it, "start"), xy(it, "end"), xy(it, "mid")))
        elif kind == "gr_circle":
            (cx, cy), (ex, ey) = xy(it, "center"), xy(it, "end")
            r = math.hypot(ex - cx, ey - cy)
            extra.append(f"M {cx - ox - r:.4f},{cy - oy:.4f} "
                         f"a {r:.4f},{r:.4f} 0 1 0 {2 * r:.4f},0 "
                         f"a {r:.4f},{r:.4f} 0 1 0 {-2 * r:.4f},0 Z")
        elif kind == "gr_rect":
            (x0, y0), (x1, y1) = xy(it, "start"), xy(it, "end")
            extra.append(f"M {x0 - ox:.4f},{y0 - oy:.4f} H {x1 - ox:.4f} "
                         f"V {y1 - oy:.4f} H {x0 - ox:.4f} Z")
        elif kind == "gr_poly":
            pts = [(float(p[1]), float(p[2]))
                   for p in find(first(it, "pts"), "xy")]
            extra.append("M " + " ".join(f"{x - ox:.4f},{y - oy:.4f}"
                                         for x, y in pts) + " Z")

    def close(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1]) < 0.01

    paths = []
    while segs:
        kind, s, e, m = segs.pop(0)
        start, cur = s, e
        d = [f"M {s[0] - ox:.4f},{s[1] - oy:.4f}"]
        pending = [(kind, s, e, m)]
        while pending:
            kind, s, e, m = pending.pop()
            if kind == "L":
                d.append(f"L {e[0] - ox:.4f},{e[1] - oy:.4f}")
            else:
                r, large, sweep = arc_svg(s, m, e)
                d.append(f"A {r:.4f},{r:.4f} 0 {large} {sweep} "
                         f"{e[0] - ox:.4f},{e[1] - oy:.4f}")
            cur = e
            if close(cur, start):
                break
            for i, (k2, s2, e2, m2) in enumerate(segs):
                if close(s2, cur):
                    pending.append((k2, s2, e2, m2))
                    segs.pop(i)
                    break
                if close(e2, cur):
                    pending.append((k2, e2, s2, m2))
                    segs.pop(i)
                    break
        paths.append(" ".join(d) + " Z")
    return paths + extra


def board_geometry(pcb):
    xs, ys = [], []
    for kind, it in edge_items(pcb):
        for key in ("start", "end", "mid", "center"):
            p = xy(it, key)
            if p:
                xs.append(p[0])
                ys.append(p[1])
        if kind == "gr_circle":
            (cx, cy), (ex, ey) = xy(it, "center"), xy(it, "end")
            r = math.hypot(ex - cx, ey - cy)
            xs += [cx - r, cx + r]
            ys += [cy - r, cy + r]
        pts = first(it, "pts")
        if pts:
            for p in find(pts, "xy"):
                xs.append(float(p[1]))
                ys.append(float(p[2]))
    ox, oy = min(xs), min(ys)
    parts = {}
    for fp in find(pcb, "footprint"):
        ref = next((p[2] for p in find(fp, "property")
                    if p[1] == "Reference"), None)
        if ref not in PARTS:
            continue
        at = first(fp, "at")
        fx, fy = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        pads = []
        for pad in find(fp, "pad"):
            pa = first(pad, "at")
            px, py = float(pa[1]), float(pa[2])
            a = math.radians(-rot)
            pads.append((fx + px * math.cos(a) - py * math.sin(a),
                         fy + px * math.sin(a) + py * math.cos(a)))
        cx = sum(p[0] for p in pads) / len(pads)
        cy = sum(p[1] for p in pads) / len(pads)
        parts[PARTS[ref]] = {
            "ref": ref,
            "side": "front" if first(fp, "layer")[1] == "F.Cu" else "back",
            "x": round(cx - ox, 3), "y": round(cy - oy, 3), "rot": rot,
        }
    return ox, oy, max(xs) - ox, max(ys) - oy, parts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kicad-cli")
    args = ap.parse_args()
    cli = kicad_cli_path(args.kicad_cli)

    pcb = parse(open(PCB, encoding="utf-8").read())
    ox, oy, w, h, parts = board_geometry(pcb)

    groups = []
    with tempfile.TemporaryDirectory() as tmp:
        for cls, layer in LAYERS.items():
            out = os.path.join(tmp, layer + ".svg")
            export_layer(cli, layer, out)
            with open(out, encoding="utf-8") as f:
                shapes = layer_paths(f.read())
            fills = [d for k, d, _ in shapes if k == "fill"]
            strokes = [(d, sw) for k, d, sw in shapes if k == "stroke"]
            holes = [d for k, d, _ in shapes if k == "hole"]
            body = "".join(f'<path d="{d}"/>' for d in fills)
            body += "".join(f'<path class="line" d="{d}" stroke-width="{sw}"/>'
                            for d, sw in strokes)
            groups.append(f'<g class="{cls}">{body}</g>')
            if holes and cls == "copper":
                groups.append('<g class="holes">'
                              + "".join(f'<path d="{d}"/>' for d in holes)
                              + "</g>")

    outline = " ".join(outline_path(pcb, ox, oy))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" '
           f'viewBox="0 0 {w:.4f} {h:.4f}" width="{w:.4f}mm" '
           f'height="{h:.4f}mm">\n'
           f'<!-- generated by ui/tools/make_board_assets.py from '
           f'hardware/mainboard/gbc-cm4-aio.kicad_pcb; do not edit -->\n'
           f'<style>{STYLE}</style>\n'
           f'<defs><clipPath id="board-shape"><path fill-rule="evenodd" '
           f'clip-rule="evenodd" d="{outline}"/></clipPath></defs>\n'
           f'<path class="substrate" fill-rule="evenodd" d="{outline}"/>\n'
           f'<g clip-path="url(#board-shape)">\n' + "\n".join(groups) +
           '\n</g>\n</svg>\n')
    os.makedirs(ASSETS, exist_ok=True)
    with open(os.path.join(ASSETS, "pcb-front.svg"), "w",
              encoding="utf-8") as f:
        f.write(svg)
    with open(os.path.join(ASSETS, "board.json"), "w", encoding="utf-8") as f:
        json.dump({"source": "hardware/mainboard/gbc-cm4-aio.kicad_pcb",
                   "width": round(w, 4), "height": round(h, 4),
                   "parts": parts}, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"board {w:.2f} x {h:.2f} mm, {len(parts)} parts, "
          f"svg {len(svg) // 1024} KiB")


if __name__ == "__main__":
    main()
