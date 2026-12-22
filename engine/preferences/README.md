# Preferences

- `*.png` directly in this folder are **favorites**: every run sends them to
  the image models as style references (`figo/figure/style.py`).
  `/figo-pack favorite <pack>` adds a pack's figure here.
- `preferences.md` is **optional and written by hand**; the repository ships
  none, so figo draws in its default look (`figo/figure/guides/image_look.md`).
  When present, every image request carries it as `The user's standing
  preferences: ...`, ahead of the default look. It holds the palette and the
  rules for using it. Edit it whenever you like; the next run picks it up.
- `palettes/` holds the palette card library: one Markdown card and one PNG
  preview per palette. `python preferences/palettes/use.py --list` lists
  them; `python preferences/palettes/use.py <name>` replaces the `PALETTE`
  section of `preferences.md`. You can also copy a card's block by hand.
