"""The labels exemplars are filed under: a topic and a structure; and a
poster's layout (:data:`POSTER_LAYOUTS`).

**Topics** are PaperBanana-Bench's four categories for now, which its data
already carries, so importing it needs no topic labeling. A finer set of 17,
unifying the tracks of the CCF-A AI conferences, is drafted; it would
replace these once retrieval by topic shows it pays off.

**Structures** say how a figure is composed. PaperBanana found that matching
a figure's visual structure helps more than matching its topic, so retrieval
ranks by structure within a topic (:mod:`figo.library.search`). The
ids come from a study of PaperBanana's 298 reference figures;
the first four, which compose 82% of
them, are the layout directions a blueprint is drawn in (the
``image-prompt`` skill), so a direction's exemplars are searched by its id.
"""

from __future__ import annotations

from typing import Literal, get_args

#: Topic and structure ids as types: a tool taking one publishes its choices
#: in its schema (an enum), so an agent never guesses a name.
Topic = Literal[
    "agent_reasoning",
    "vision_perception",
    "generative_learning",
    "science_applications",
]
Structure = Literal[
    "stage_panels", "stacked_rows", "pipeline_with_inset", "method_shaped",
    "linear_pipeline", "comparison", "hierarchy", "other",
]  # fmt: skip

#: Topic id -> Chinese name: PaperBanana-Bench's categories.
TOPICS = {
    "agent_reasoning": "智能体与推理",
    "vision_perception": "视觉感知",
    "generative_learning": "生成与学习",
    "science_applications": "科学应用",
}

#: Structure id -> what the composition looks like, as the labeler and the
#: agent read it.
STRUCTURES = {
    "stage_panels": "side-by-side framed panels, one per stage or part, read in order",
    "stacked_rows": "horizontal bands stacked top to bottom, e.g. training above inference",
    "pipeline_with_inset": "a main flow plus a zoomed-in breakout of one module",
    "method_shaped": "drawn in the method's own shape: a closed loop, parallel branches that fork or merge, or a hub with spokes",
    "linear_pipeline": "one row of stages without panels or an inset",
    "comparison": "prior methods and ours, or conditions, side by side",
    "hierarchy": "levels or a tree, coarse to fine",
    "other": "none of the above",
}


# The types and the tables name the same ids.
assert set(get_args(Topic)) == set(TOPICS) and set(get_args(Structure)) == set(
    STRUCTURES
)


#: How a conference poster is laid out, read from the picture. The ids follow
#: what the posters of ICLR and ICML 2026 do: most stack cards in
#: columns; the rest give the method figure a wide column or a full-width band
#: (figo's poster layouts ``half`` and ``full``), or read in rows.
PosterLayout = Literal["columns", "wide_center", "hero_band", "rows", "other"]
POSTER_LAYOUTS = {
    "columns": "columns of about equal width, cards stacked in each, read column by column",
    "wide_center": "one column clearly wider than the others, holding the main figure",
    "hero_band": "a full-width band, usually the method figure, with columns above or below it",
    "rows": "horizontal rows of panels across the poster, read row by row",
    "other": "none of the above",
}
assert set(get_args(PosterLayout)) == set(POSTER_LAYOUTS)
