"""Draw-session tools that place icons, blueprint crops, and generated pictures.

The blueprint's illustrations are cropped when the layout compiles; these
tools fill what it lacks or crops badly. Each places its element into the
figure itself (through :class:`~figo.vector.object_tools.ObjectTools`), so the
agent never copies an icon's paths or a picture's bytes, and records where it
came from in ``assets/provenance.json``, which the gate requires of every
embedded picture.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from figo.assets import background
from figo.assets.generated import AssetError, Generate, generate_asset
from figo.assets.icons import IconLibrary, icon_element
from figo.assets.provenance import Provenance
from figo.canvas.geometry import BBox
from figo.canvas.measure import Pixels
from figo.canvas.svg import iter_elements
from figo.imagegen import ImageModel, generate_image
from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.io import write_bytes_atomic
from figo.vector.compile import ASSET_DIR
from figo.vector.object_tools import ObjectTools, parse_fragment

if TYPE_CHECKING:
    from figo.vector.toolkit import FigureToolkit

#: Ids of placed assets: ``icon-``, ``illus-``, or ``asset-`` and lowercase words.
ASSET_ID = re.compile(r"(icon|illus|asset)-[a-z0-9][a-z0-9-]*")
#: Icon color unless the call names one: the figure's near-black text ink.
DEFAULT_ICON_COLOR = "#1f2937"


class AssetTools:
    """``find_icons``, ``place_icon``, ``place_crop``, and ``generate_asset``, bound to a figure toolkit."""

    def __init__(
        self,
        toolkit: FigureToolkit,
        ops: ObjectTools,
        *,
        icons: IconLibrary,
        model: ImageModel | None,
        generate: Generate | None = None,
    ) -> None:
        self._pack = toolkit.pack
        self._renderer = toolkit.renderer
        self._ops = ops
        self._icons = icons
        #: The image model that draws assets: the first configured one.
        self._model = model
        self._generate = generate or generate_image
        self._provenance = Provenance(toolkit.pack.provenance_path)

    @tool(readonly=True)
    def find_icons(self, query: str) -> ToolResult:
        """Search the local icon library (line icons, logos, colored illustrations, biology and chemistry) and see the hits as a numbered sheet. Pick by looking, then place one with `place_icon`; prefer an icon to a generated picture for a simple symbol.

        Args:
            query: One to three words of what it shows, e.g. 'database', 'neural network', 'cell membrane', 'pytorch'.
        """
        hits = self._icons.search(query)
        if not hits:
            hint = (
                ""
                if self._icons.built
                else " The icons folder has no index: `figo icons curate`."
            )
            return ToolResult(
                data={
                    "icons": [],
                    "note": f"no icon matches {query!r}; try other or fewer words.{hint}",
                }
            )
        listed = [
            {"n": n, "icon": icon.ref, "category": icon.category or None,
             "recolor": icon.recolor}
            for n, icon in enumerate(hits, start=1)
        ]  # fmt: skip
        sheet = self._icons.sheet(hits, self._renderer)
        data = {
            "icons": listed,
            "note": "Numbers match the sheet. recolor: true icons take `color`; the others keep their own colors.",
        }
        return ToolResult(data=data, images=[sheet] if sheet else [])

    @tool
    def place_icon(
        self,
        id: str,
        icon: str,
        into: str,
        x: float,
        y: float,
        size: float,
        color: str = DEFAULT_ICON_COLOR,
    ) -> ToolResult:
        """Place a vector icon into an element of figure.svg, recolored; placing the same id again replaces it.

        Args:
            id: The icon element's id, `icon-` plus lowercase words.
            icon: A `<set>/<name>` ref from `find_icons`.
            into: Id of the element (usually the component's node group) it belongs to.
            x: Left edge, in canvas units.
            y: Top edge, in canvas units.
            size: Width and height, in canvas units.
            color: Stroke color, e.g. the outline color of the node.
        """
        if problem := _check_id(id, "icon"):
            return tool_error("invalid_id", problem)
        try:
            svg, found = self._icons.svg(icon)
            text = icon_element(
                svg,
                element_id=id,
                source=f"icon:{icon}",
                box=(x, y, size, size),
                color=color,
            )
        except ValueError as exc:
            return tool_error("no_icon", str(exc))
        result = self._place(id, into, text)
        if result is None:
            self._provenance.add(
                id, kind="icon", icon=icon, source=found.url,
                license=found.license, author=found.author,
            )  # fmt: skip
            return ToolResult(data={"placed": id, "icon": icon})
        return result

    @tool
    def place_crop(
        self,
        id: str,
        region: list[float],
        into: str,
        x: float,
        y: float,
        width: float,
        height: float,
        clear_background: bool = False,
    ) -> ToolResult:
        """Place a region of the blueprint into an element of figure.svg as a picture: a plot, a diagram, or a drawing the figure lacks or redrew poorly (the region warnings name such regions). Text in the region stays in the picture; placing the same id again replaces it.

        Args:
            id: The picture element's id, `illus-` plus lowercase words.
            region: [x, y, w, h] in blueprint pixels.
            into: Id of the element it belongs to.
            x: Left edge, in canvas units.
            y: Top edge, in canvas units.
            width: Width, in canvas units.
            height: Height, in canvas units.
            clear_background: Make the plain backdrop around the drawing transparent (the colour along the region's border), for an object on a panel's fill: an icon, a stack of maps, a small drawing. Not for a plot, heatmap, photo, or grid, which are content edge to edge. Check the render; place again without it if the drawing lost pieces.
        """
        if problem := _check_id(id, "illus"):
            return tool_error("invalid_id", problem)
        if not self._pack.blueprint_path.is_file():
            return tool_error("no_blueprint", "No blueprint has been chosen.")
        if (
            len(region) != 4
            or region[2] <= 1
            or region[3] <= 1
            or width <= 0
            or height <= 0
        ):
            return tool_error(
                "invalid_box",
                "region is [x, y, w, h] with an area, and the size positive",
            )
        crop = BBox.from_list(region)
        path = self._pack.root / ASSET_DIR / f"{id}.png"
        png = Pixels(self._pack.blueprint_path.read_bytes()).crop_png(crop)
        if clear_background:
            png = background.clear_background(png)
        write_bytes_atomic(path, png)
        file = self._pack.relative(path)
        source = ",".join(str(round(v)) for v in crop.to_list(0))
        element = (
            f'<image id="{id}" href="{file}" x="{x:g}" y="{y:g}" width="{width:g}" '
            f'height="{height:g}" preserveAspectRatio="none" '
            f'ph-source="blueprint/blueprint.png#xywh={source}"/>'
        )
        return self._place(id, into, element) or ToolResult(
            data={"placed": id, "file": file}
        )

    @tool
    def generate_asset(
        self,
        id: str,
        prompt: str,
        into: str,
        x: float,
        y: float,
        width: float,
        height: float,
    ) -> ToolResult:
        """Draw one isolated picture with the image model (a small illustration, a photo-like object, a 3D icon) and place it into an element of figure.svg, transparent around the subject. Takes a minute and costs money: use it for what an icon or the blueprint cannot give. The picture may hold no text.

        Args:
            id: The picture element's id, `asset-` plus lowercase words.
            prompt: What to draw, e.g. 'a red coffee mug on a desk, flat style'; no text.
            into: Id of the element it belongs to.
            x: Left edge, in canvas units.
            y: Top edge, in canvas units.
            width: Width, in canvas units.
            height: Height, in canvas units.
        """
        if problem := _check_id(id, "asset"):
            return tool_error("invalid_id", problem)
        if self._model is None:
            return tool_error(
                "no_model", "No image model is configured in config.toml."
            )
        if width <= 0 or height <= 0:
            return tool_error("invalid_box", "width and height must be positive")
        try:
            asset = generate_asset(
                prompt,
                model=self._model,
                aspect_ratio=width / height,
                generate=self._generate,
            )
        except AssetError as exc:
            return tool_error("asset_failed", str(exc))
        path = self._pack.generated_dir / f"{id}.png"
        write_bytes_atomic(path, asset.png)
        file = self._pack.relative(path)
        # ``meet`` keeps the picture's own proportions inside the box.
        element = (
            f'<image id="{id}" href="{file}" x="{x:g}" y="{y:g}" width="{width:g}" '
            f'height="{height:g}" preserveAspectRatio="xMidYMid meet" '
            f'ph-source="generated:{id}"/>'
        )
        result = self._place(id, into, element)
        if result is None:
            self._provenance.add(id, kind="generated", file=file, **asset.provenance)
            return ToolResult(data={"placed": id, "file": file})
        return result

    def _place(self, element_id: str, into: str, text: str) -> ToolResult | None:
        """Put ``text`` (one SVG element) into ``into``, replacing an element
        of the same id; ``None`` once placed, else the tool error."""
        root = self._ops.load()
        parents = {child: parent for parent in iter_elements(root) for child in parent}
        target = next((e for e in iter_elements(root) if e.get("id") == into), None)
        if target is None:
            return tool_error("unknown_id", f"no element with id {into!r}")
        for element in [e for e in parents if e.get("id") == element_id]:
            parents[element].remove(element)
        target.append(parse_fragment(root, text))
        self._ops.save(root)
        return None


def _check_id(element_id: str, kind: str) -> str | None:
    if ASSET_ID.fullmatch(element_id) and element_id.startswith(f"{kind}-"):
        return None
    return (
        f"{element_id!r}: the id is {kind}- plus lowercase words, e.g. {kind}-database"
    )
