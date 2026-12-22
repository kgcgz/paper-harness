"""The measurement environment: scene model, browser rendering, raster
measurement, checks, diffs.

Each capture runs one pass through the modules: ``svg`` reads the source's
annotations, ``render`` measures every element in the browser, ``svg`` merges
the two into a ``scene`` (boxes from ``geometry``), and ``checks`` reports
findings on it, grouped by the gate's classes. ``diff`` compares two scenes
object by object, and ``overlay`` draws object IDs over a render for the agent.

``measure`` reads styles off an image's pixels (with ``colors``, ``fills``,
``outline``, and ``text_metrics``); ``regions`` compares two pictures region
by region.
"""

from figo.canvas.checks import (
    CHECKS,
    GATE_CLASSES,
    SCENE_CHECKS,
    CheckContext,
    CheckReport,
    Finding,
    register_check,
    run_checks,
)
from figo.canvas.diff import SceneDiff, diff_scenes
from figo.canvas.geometry import BBox
from figo.canvas.render import Renderer, RenderOutput, open_renderer
from figo.canvas.scene import Scene, SceneObject, TextRun
from figo.canvas.svg import SvgParseError, parse_svg

__all__ = [
    "CHECKS",
    "GATE_CLASSES",
    "SCENE_CHECKS",
    "BBox",
    "CheckContext",
    "CheckReport",
    "Finding",
    "RenderOutput",
    "Renderer",
    "Scene",
    "SceneDiff",
    "SceneObject",
    "SvgParseError",
    "TextRun",
    "diff_scenes",
    "open_renderer",
    "parse_svg",
    "register_check",
    "run_checks",
]
