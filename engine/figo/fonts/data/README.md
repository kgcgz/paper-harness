# Fonts

Fonts that ship in the package, so a run needs no system fonts. All are
free to redistribute; each family's license sits beside it.

| Files | Family | License | Used for |
|---|---|---|---|
| `texgyretermes-{regular,bold}.ttf` | TeX Gyre Termes 2.004 (Times-like serif), converted to TrueType | `GUST-FONT-LICENSE.txt` | The figure task's text, the reconstruction's `serif` (Roman) choice |
| `latinmodern-{regular,bold}.ttf` | Latin Modern Roman 10 (Computer Modern), converted to TrueType | `GUST-FONT-LICENSE.txt` | Reconstruction `latin-modern` |
| `Arimo-{Regular,Bold}.ttf` | Arimo 1.33 (sans-serif, Arial's widths) | `Arimo-LICENSE.txt` (SIL OFL 1.1) | Reconstruction `sans` |
| `DejaVuSans{,-Bold}.ttf` | DejaVu Sans (sans-serif) | `DejaVu-LICENSE.txt` (Bitstream Vera) | Reconstruction `dejavu-sans` |
| `Carlito-Regular.ttf`, `Carlito-Bold.ttf` | Carlito (Calibri-like sans-serif) | `Carlito-LICENSE.txt` (SIL OFL 1.1) | Reconstruction `carlito` |
| `Inter-{Regular,Italic,SemiBold,Bold,BoldItalic,ExtraBold}.ttf` | Inter 4.0 (sans-serif) | `Inter-LICENSE.txt` (SIL OFL 1.1) | Reconstruction `sans-modern` |

The figure task sets every label in Termes. A reconstruction chooses one of the
six `Layout.font` faces closest to its original's text; the chosen face's files
are copied into the pack and embedded with `@font-face`
(`figo/fonts/faces.py`). The formula font set (`--font`) is separate.

Arimo and Inter come from ResearchStudio-Reel's poster assets
(`paper2poster/assets/fonts` in <https://github.com/microsoft/ResearchStudio>);
they are TrueType already, so Chromium embeds them in a PDF as they are.

The Termes and Latin Modern files are converted from their OpenType releases
(CTAN `fonts/tex-gyre/opentype/`, or `kpsewhich texgyretermes-regular.otf`;
`fonts/opentype/public/lm/lmroman10-regular.otf`), whose CFF outlines Chromium
would print as Type 3 fonts. The conversion, with `pip install fonttools`,
turns cubic curves into quadratics within 1 font unit:

```python
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

font = TTFont("texgyretermes-regular.otf")
glyphs, order = font.getGlyphSet(), font.getGlyphOrder()
outlines = {}
for name in order:
    pen = TTGlyphPen(glyphs)
    # TrueType winds outer contours clockwise, CFF counterclockwise.
    glyphs[name].draw(Cu2QuPen(pen, max_err=1.0, reverse_direction=True))
    outlines[name] = pen.glyph()
del font["CFF "]
glyf = newTable("glyf")
glyf.glyphOrder, glyf.glyphs = order, outlines
font["glyf"], font["loca"] = glyf, newTable("loca")
maxp = font["maxp"]  # version 1.0 carries the TrueType limits, no hints
maxp.tableVersion, maxp.maxZones = 0x00010000, 1
for field in (
    "maxTwilightPoints",
    "maxStorage",
    "maxFunctionDefs",
    "maxInstructionDefs",
    "maxStackElements",
    "maxSizeOfInstructions",
    "maxComponentElements",
):
    setattr(maxp, field, 0)
font["head"].glyphDataFormat = 0
post = font["post"]  # format 2 names the glyphs, as the CFF table did
post.formatType, post.extraNames, post.mapping, post.glyphOrder = 2.0, [], {}, order
font.sfntVersion = "\x00\x01\x00\x00"
font.save("texgyretermes-regular.ttf")
```
