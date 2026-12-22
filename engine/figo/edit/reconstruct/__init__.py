"""The reconstruct stage: an image redrawn as an editable SVG, with no spec.

- :mod:`.gate`: the reconstruct's gate, held to the image.
- :mod:`.prompts`: the session's prompts.
- :mod:`.session`: the agent session, held to the original.
- :mod:`.pipeline`: the pack and delivery.
"""

#: The reconstruct session's phase name, for the skills it lists.
PHASE = "reconstruct"
