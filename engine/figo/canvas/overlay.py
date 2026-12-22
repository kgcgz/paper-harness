"""Set-of-Mark style overlays: draw object IDs and boxes over a render.

The overlay lets the agent connect what it sees to the IDs it edits. For SVG
the overlay is an extra layer appended to a copy of the source and rendered
by the same renderer, so it shares the figure's coordinate system exactly.
Each semantic object gets a dashed outline of its frame (or box) with its ID
on a tag above the top-left corner; edges also get a dot at each endpoint.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from figo.canvas.scene import EDGE_ROLES, Scene
from figo.canvas.svg import canvas_box, parse_tree, serialize, sub_element
from figo.utils.images import encode_png, open_rgb, scale_png

#: Outline and tag color per role (Tableau 10); unknown roles are drawn in red.
ROLE_COLORS = {
    "node": "#1f77b4",
    "extra": "#17becf",
    "edge": "#ff7f0e",
    "extra-edge": "#ffbb78",
    "group": "#2ca045",
    "label": "#9467bd",
    "title": "#8c564b",
    "legend": "#7f7f7f",
}


def overlay_svg(svg_text: str, scene: Scene) -> str:
    """Return a copy of ``svg_text`` with a labelled box for every semantic object."""
    root = parse_tree(svg_text)
    canvas, _ = canvas_box(root)
    # Stroke and font sizes are proportional to the canvas's longer side, with
    # floors for small canvases.
    unit = max(canvas.w, canvas.h) or 1000.0
    stroke = max(1.0, unit / 600)
    font = max(9.0, unit / 90)
    # Appended last, the layer draws on top of everything in the figure.
    layer = sub_element(root, "g", id="ph-overlay", pointer_events="none")

    def add(tag: str, **attributes: object) -> ET.Element:
        return sub_element(layer, tag, **attributes)

    # Scene coordinates start at the viewBox origin; the layer lives in the
    # root's user units, so every position adds the origin back.
    for obj in scene.semantic():
        color = ROLE_COLORS.get(obj.role, "#d62728")
        if obj.role in EDGE_ROLES and obj.endpoints:
            for x, y in obj.endpoints:
                add(
                    "circle", cx=x + canvas.x, cy=y + canvas.y, r=stroke * 3, fill=color
                )
        box = obj.shape
        if box is None:
            continue
        x, y = box.x + canvas.x, box.y + canvas.y
        add(
            "rect", x=x, y=y, width=box.w, height=box.h, fill="none", stroke=color,
            stroke_width=stroke, stroke_dasharray=f"{stroke * 4} {stroke * 3}",
        )  # fmt: skip
        # Tag width fits the ID in monospace (about 0.62 em per character at
        # 0.9 x font) plus padding.
        tag_width = len(obj.id) * font * 0.9 * 0.62 + font * 0.6
        add(
            "rect",
            x=x,
            y=y - font * 1.25,
            width=tag_width,
            height=font * 1.25,
            fill=color,
            opacity=0.85,
        )
        text = add(
            "text", x=x + font * 0.3, y=y - font * 0.3, fill="#ffffff",
            font_size=font * 0.9, font_family="monospace",
        )  # fmt: skip
        text.text = obj.id
    return serialize(root)


#: Height, in pixels, of each half of a side-by-side comparison: enough to
#: read labels, small enough that the pair stays one modest image.
COMPARE_HEIGHT = 720
#: Gap between the halves; a gray rule in its middle marks the border.
COMPARE_GAP = 24


def side_by_side(left: bytes, right: bytes) -> bytes:
    """Two images scaled to :data:`COMPARE_HEIGHT` and placed left and right.

    The draw session sees the blueprint (left) next to the figure's render
    (right) after every edit, so drift from the blueprint shows at a glance.
    An input already at that height is used as is.
    """
    from PIL import Image, ImageDraw

    halves = [
        open_rgb(scale_png(data, height=COMPARE_HEIGHT)) for data in (left, right)
    ]
    width = halves[0].width + COMPARE_GAP + halves[1].width
    canvas = Image.new("RGB", (width, COMPARE_HEIGHT), "#ffffff")
    canvas.paste(halves[0], (0, 0))
    canvas.paste(halves[1], (halves[0].width + COMPARE_GAP, 0))
    rule = halves[0].width + COMPARE_GAP // 2
    ImageDraw.Draw(canvas).line(
        [(rule, 0), (rule, COMPARE_HEIGHT)], fill=(160, 160, 160)
    )
    return encode_png(canvas)
