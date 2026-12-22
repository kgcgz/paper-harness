"""The revise stage of an edit: one round from the user's request to a checked
repaint.

- :mod:`.plan`: the plan of one edit and what keeps it from being drawn.
- :mod:`.plan_tools`: the plan session's tools, and its gate.
- :mod:`.prompts`: the plan session's prompts.
- :mod:`.session`: the plan session's runner.
- :mod:`.paste`: the canvas sent to the image model, pasting back, registration.
- :mod:`.gate`: the gate of one edited image.
- :mod:`.pipeline`: one round's drawing, from plan to checked edit.
- :mod:`.models`: the image models of ``[[edit.models]]`` (gpt-image, Gemini).
"""

#: The plan session's phase name, for the skills it lists.
PHASE = "plan"
