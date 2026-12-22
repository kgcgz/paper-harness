"""The ``figo`` command groups, in the order pi lists them.

Each module holds a group's parsers (``register``), its handlers, and its
:class:`~figo.cli.catalog.Action` entries (``ACTIONS``) for pi. ``figure``
(``new``, ``resume``) has none: pi runs it as ``/figo-paper``; nor has
``edit``'s ``figo edit``, which pi runs as ``/figo-edit``; nor ``poster``
(``figo poster fill``, pi's ``/figo-poster``); nor ``web``, which drives pi.
"""

from figo.cli.groups import (
    doctor,
    edit,
    figure,
    icons,
    image,
    library,
    pack,
    poster,
    web,
)

GROUPS = (figure, pack, image, edit, poster, icons, library, doctor, web)
