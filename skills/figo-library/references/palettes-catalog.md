# PaperHarness Curated Palettes (22) & Built-in Style Presets (8)

Activate any palette via `scripts/agy-figo palette apply <name>` or pass `--palette <name>` / `--style-preset <preset>` to `scripts/agy-figo paper init`.

## Built-in Style Presets (`--style-preset`)

```toml
# Built-in styles (docs/design.md §9): one image-prompt fragment each, used
# only when a run has neither reference images nor favorites. DRAFT:
# names and fragments await review; example images are not made yet.

[clean-pastel]
title = "Clean Pastel"
prompt = """White background; soft pastel fills (light blue, light green, light peach) \
with one hue per stage; thin dark-gray outlines; square-cornered rectangles; flat, \
compact, evenly spaced."""

[mono-accent]
title = "Mono Accent"
prompt = """Grayscale structure (white, light and mid grays, near-black text) with a \
single saturated accent color reserved for the paper's contribution; everything else \
stays neutral."""

[bold-blocks]
title = "Bold Blocks"
prompt = """Saturated solid color blocks with white text inside, thick arrows, strong \
contrast, few large shapes; confident and poster-like but still clean."""

[soft-cards]
title = "Soft Cards"
prompt = """White cards with a subtle offset shadow on lightly tinted stage panels; \
almost no outlines; square corners; calm, modern, product-like."""

[line-art]
title = "Line Art"
prompt = """No fills: black and gray lines only on white, thin uniform strokes, \
classic textbook diagram; emphasis by line weight, not color."""

[iconic]
title = "Iconic"
prompt = """Every component carries a small flat icon beside its label; light fills; \
friendly and pictorial while the structure stays clear."""

[warm-earth]
title = "Warm Earth"
prompt = """Muted warm palette (terracotta, sand, olive, warm gray) on white; thin \
outlines; quiet and refined."""

[cool-tech]
title = "Cool Tech"
prompt = """Navy and teal palette with a light gradient only on accent elements; \
crisp thin lines; precise, engineering feel."""
```

## 22 Scientific, Journal, Accessible & Pastel Palettes (`--palette`)

### Group: `journals`

#### `ggsci-aaas`

```markdown
# AAAS (Science)

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #3B4992 #EE0000 #008B45 #631879 #008280 #BB0021 #5F559B #A20056 #808180 #1B1919

**Pastel fills** (70% white): #C4C8DE #FAB2B2 #B2DCC7 #D0BAD7 #B2DAD9 #EBB2BC #CFCCE1 #E3B2CC #D9D9D9 #BBBABA

**Background**: white · **Ink**: `#222222`

Journal-derived; high contrast; keep the base for accents.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #3B4992 #EE0000 #008B45 #631879 #008280 #BB0021 #5F559B #A20056 #808180 #1B1919
- Pastel fills (large shapes; text #222222): #C4C8DE #FAB2B2 #B2DCC7 #D0BAD7 #B2DAD9 #EBB2BC #CFCCE1 #E3B2CC #D9D9D9 #BBBABA
```
```

#### `ggsci-bmj`

```markdown
# BMJ

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #2A6EBB #F0AB00 #C50084 #7D5CC6 #E37222 #69BE28 #00B2A9 #CD202C #747678

**Pastel fills** (70% white): #BFD4EB #FAE6B2 #EEB2DA #D8CEEE #F7D5BD #D2ECBE #B2E8E5 #F0BCC0 #D5D6D6

**Background**: white · **Ink**: `#222222`

BMJ living style guide; nine clear hues.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #2A6EBB #F0AB00 #C50084 #7D5CC6 #E37222 #69BE28 #00B2A9 #CD202C #747678
- Pastel fills (large shapes; text #222222): #BFD4EB #FAE6B2 #EEB2DA #D8CEEE #F7D5BD #D2ECBE #B2E8E5 #F0BCC0 #D5D6D6
```
```

#### `ggsci-frontiers`

```markdown
# Frontiers

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #D51317 #F39200 #EFD500 #95C11F #007B3D #31B7BC #0094CD #164194 #6F286A #706F6F

**Pastel fills** (70% white): #F2B8B9 #FBDEB2 #FAF2B2 #DFECBC #B2D7C5 #C1E9EB #B2DFF0 #B9C6DF #D4BED2 #D4D4D4

**Background**: white · **Ink**: `#222222`

Journal-derived; warm-to-cool spectrum.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #D51317 #F39200 #EFD500 #95C11F #007B3D #31B7BC #0094CD #164194 #6F286A #706F6F
- Pastel fills (large shapes; text #222222): #F2B8B9 #FBDEB2 #FAF2B2 #DFECBC #B2D7C5 #C1E9EB #B2DFF0 #B9C6DF #D4BED2 #D4D4D4
```
```

#### `ggsci-jama`

```markdown
# JAMA

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #374E55 #DF8F44 #00A1D5 #B24745 #79AF97 #6A6599 #80796B

**Pastel fills** (70% white): #C3CACC #F5DDC7 #B2E3F2 #E8C8C7 #D7E7E0 #D2D1E0 #D9D7D3

**Background**: white · **Ink**: `#222222`

Journal-derived; muted slate, orange, cyan and red.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #374E55 #DF8F44 #00A1D5 #B24745 #79AF97 #6A6599 #80796B
- Pastel fills (large shapes; text #222222): #C3CACC #F5DDC7 #B2E3F2 #E8C8C7 #D7E7E0 #D2D1E0 #D9D7D3
```
```

#### `ggsci-jco`

```markdown
# JCO

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #0073C2 #EFC000 #868686 #CD534C #7AA6DC #003C67 #8F7700 #3B3B3B #A73030 #4A6990

**Pastel fills** (70% white): #B2D5ED #FAECB2 #DBDBDB #F0CBC9 #D7E4F4 #B2C4D1 #DDD6B2 #C4C4C4 #E5C1C1 #C9D2DE

**Background**: white · **Ink**: `#222222`

Journal of Clinical Oncology; blue/gold/red family.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #0073C2 #EFC000 #868686 #CD534C #7AA6DC #003C67 #8F7700 #3B3B3B #A73030 #4A6990
- Pastel fills (large shapes; text #222222): #B2D5ED #FAECB2 #DBDBDB #F0CBC9 #D7E4F4 #B2C4D1 #DDD6B2 #C4C4C4 #E5C1C1 #C9D2DE
```
```

#### `ggsci-lancet`

```markdown
# Lancet Oncology

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #00468B #ED0000 #42B540 #0099B4 #925E9F #FDAF91 #AD002A #ADB6B6 #1B1919

**Pastel fills** (70% white): #B2C8DC #FAB2B2 #C6E9C6 #B2E0E8 #DECFE2 #FEE7DE #E6B2BF #E6E9E9 #BBBABA

**Background**: white · **Ink**: `#222222`

Journal-derived; strong blue and red; pastel fills for shapes.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #00468B #ED0000 #42B540 #0099B4 #925E9F #FDAF91 #AD002A #ADB6B6 #1B1919
- Pastel fills (large shapes; text #222222): #B2C8DC #FAB2B2 #C6E9C6 #B2E0E8 #DECFE2 #FEE7DE #E6B2BF #E6E9E9 #BBBABA
```
```

#### `ggsci-nejm`

```markdown
# NEJM

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #BC3C29 #0072B5 #E18727 #20854E #7876B1 #6F99AD #FFDC91 #EE4C97

**Pastel fills** (70% white): #EBC4BF #B2D5E9 #F6DBBE #BCDACA #D6D6E8 #D4E0E6 #FFF4DE #FAC9E0

**Background**: white · **Ink**: `#222222`

Journal-derived; red, blue, orange, green, purple.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #BC3C29 #0072B5 #E18727 #20854E #7876B1 #6F99AD #FFDC91 #EE4C97
- Pastel fills (large shapes; text #222222): #EBC4BF #B2D5E9 #F6DBBE #BCDACA #D6D6E8 #D4E0E6 #FFF4DE #FAC9E0
```
```

#### `ggsci-npg`

```markdown
# NPG (Nature journals)

- Group: `journals`
- Source: nanxstats/ggsci — R/palettes.R — <https://github.com/nanxstats/ggsci>

**Base**: #E64B35 #4DBBD5 #00A087 #3C5488 #F39B7F #8491B4 #91D1C2 #DC0000 #7E6148 #B09C85

**Pastel fills** (70% white): #F8C9C2 #CAEBF2 #B2E2DB #C4CCDB #FBE1D9 #DADEE8 #DEF1ED #F4B2B2 #D8D0C8 #E7E1DA

**Background**: white · **Ink**: `#222222`

Journal-derived; base for accents, pastel fills for large shapes.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #E64B35 #4DBBD5 #00A087 #3C5488 #F39B7F #8491B4 #91D1C2 #DC0000 #7E6148 #B09C85
- Pastel fills (large shapes; text #222222): #F8C9C2 #CAEBF2 #B2E2DB #C4CCDB #FBE1D9 #DADEE8 #DEF1ED #F4B2B2 #D8D0C8 #E7E1DA
```
```

### Group: `accessible`

#### `colorbrewer-dark2`

```markdown
# ColorBrewer Dark2

- Group: `accessible`
- Source: ColorBrewer / d3-scale-chromatic — <https://github.com/d3/d3-scale-chromatic>

**Base**: #1B9E77 #D95F02 #7570B3 #E7298A #66A61E #E6AB02 #A6761D #666666

**Pastel fills** (70% white): #BBE2D6 #F4CFB3 #D6D4E8 #F8BFDC #D1E4BC #F8E6B3 #E4D6BB #D1D1D1

**Background**: white · **Ink**: `#222222`

Saturated; use the base for small marks and the pastel row for fills.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #1B9E77 #D95F02 #7570B3 #E7298A #66A61E #E6AB02 #A6761D #666666
- Pastel fills (large shapes; text #222222): #BBE2D6 #F4CFB3 #D6D4E8 #F8BFDC #D1E4BC #F8E6B3 #E4D6BB #D1D1D1
```
```

#### `ibm-colorblind`

```markdown
# IBM colorblind-safe

- Group: `accessible`
- Source: JLSteenwyk/ggpubfigs — ibm_five — <https://github.com/JLSteenwyk/ggpubfigs>

**Base**: #648FFF #785EF0 #DC267F #FE6100 #FFB000

**Pastel fills** (70% white): #D0DDFF #D6CFFA #F4BED9 #FFD0B2 #FFE7B2

**Background**: white · **Ink**: `#222222`

Five accessible hues; strong contrast.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #648FFF #785EF0 #DC267F #FE6100 #FFB000
- Pastel fills (large shapes; text #222222): #D0DDFF #D6CFFA #F4BED9 #FFD0B2 #FFE7B2
```
```

#### `okabe-ito`

```markdown
# Okabe-Ito

- Group: `accessible`
- Source: JLSteenwyk/ggpubfigs — ito_seven — <https://github.com/JLSteenwyk/ggpubfigs>

**Base**: #0072B2 #D55E00 #009E73 #CC79A7 #56B4E9 #E69F00 #F0E442

**Pastel fills** (70% white): #B2D5E8 #F2CFB2 #B2E2D5 #F0D7E5 #CCE8F8 #F8E2B2 #FAF7C6

**Background**: white · **Ink**: `#222222`

The standard colorblind-safe palette; base for accents.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #0072B2 #D55E00 #009E73 #CC79A7 #56B4E9 #E69F00 #F0E442
- Pastel fills (large shapes; text #222222): #B2D5E8 #F2CFB2 #B2E2D5 #F0D7E5 #CCE8F8 #F8E2B2 #FAF7C6
```
```

#### `tableau-10`

```markdown
# Tableau 10

- Group: `accessible`
- Source: JLSteenwyk/ggpubfigs — tableau_ten — <https://github.com/JLSteenwyk/ggpubfigs>

**Base**: #4E79A7 #F28E2B #E15759 #76B7B2 #59A14F #EDC948 #B07AA1 #FF9DA7 #9C755F #BAB0AC

**Pastel fills** (70% white): #CAD7E5 #FBDDBF #F6CDCD #D6E9E8 #CDE3CA #FAEFC8 #E7D7E3 #FFE2E5 #E1D6CF #EAE7E6

**Background**: white · **Ink**: `#222222`

Familiar categorical set; accessible enough for most figures.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #4E79A7 #F28E2B #E15759 #76B7B2 #59A14F #EDC948 #B07AA1 #FF9DA7 #9C755F #BAB0AC
- Pastel fills (large shapes; text #222222): #CAD7E5 #FBDDBF #F6CDCD #D6E9E8 #CDE3CA #FAEFC8 #E7D7E3 #FFE2E5 #E1D6CF #EAE7E6
```
```

#### `tol-bright`

```markdown
# Paul Tol bright

- Group: `accessible`
- Source: JLSteenwyk/ggpubfigs — bright_seven — <https://github.com/JLSteenwyk/ggpubfigs>

**Base**: #4477AA #EE6677 #228833 #CCBB44 #66CCEE #AA3377 #BBBBBB

**Pastel fills** (70% white): #C7D6E6 #FAD1D6 #BDDBC2 #F0EBC7 #D1F0FA #E6C2D6 #EBEBEB

**Background**: white · **Ink**: `#222222`

Colorblind-safe; seven clear hues.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #4477AA #EE6677 #228833 #CCBB44 #66CCEE #AA3377 #BBBBBB
- Pastel fills (large shapes; text #222222): #C7D6E6 #FAD1D6 #BDDBC2 #F0EBC7 #D1F0FA #E6C2D6 #EBEBEB
```
```

#### `tol-muted`

```markdown
# Paul Tol muted

- Group: `accessible`
- Source: JLSteenwyk/ggpubfigs — tol_eight — <https://github.com/JLSteenwyk/ggpubfigs>

**Base**: #332288 #117733 #44AA99 #88CCEE #DDCC77 #CC6677 #AA4499 #882255

**Pastel fills** (70% white): #C2BDDB #B8D6C2 #C7E6E0 #DBF0FA #F5F0D6 #F0D1D6 #E6C7E0 #DBBDCC

**Background**: white · **Ink**: `#222222`

Colorblind-safe and softer; good for many categories.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #332288 #117733 #44AA99 #88CCEE #DDCC77 #CC6677 #AA4499 #882255
- Pastel fills (large shapes; text #222222): #C2BDDB #B8D6C2 #C7E6E0 #DBF0FA #F5F0D6 #F0D1D6 #E6C7E0 #DBBDCC
```
```

### Group: `pastel`

#### `colorbrewer-set2`

```markdown
# ColorBrewer Set2

- Group: `pastel`
- Source: ColorBrewer / d3-scale-chromatic — <https://github.com/d3/d3-scale-chromatic>

**Base**: #66C2A5 #FC8D62 #8DA0CB #E78AC3 #A6D854 #FFD92F #E5C494 #B3B3B3

**Pastel fills** (70% white): #D1EDE4 #FEDDD0 #DDE2EF #F8DCED #E4F3CC #FFF4C1 #F7EDDF #E8E8E8

**Background**: white · **Ink**: `#222222`

The classic qualitative set; already light enough for fills.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #66C2A5 #FC8D62 #8DA0CB #E78AC3 #A6D854 #FFD92F #E5C494 #B3B3B3
- Pastel fills (large shapes; text #222222): #D1EDE4 #FEDDD0 #DDE2EF #F8DCED #E4F3CC #FFF4C1 #F7EDDF #E8E8E8
```
```

#### `colorbrewer-set3`

```markdown
# ColorBrewer Set3

- Group: `pastel`
- Source: ColorBrewer / d3-scale-chromatic — <https://github.com/d3/d3-scale-chromatic>

**Base**: #8DD3C7 #FFFFB3 #BEBADA #FB8072 #80B1D3 #FDB462 #B3DE69 #FCCDE5 #D9D9D9 #BC80BD #CCEBC5 #FFED6F

**Pastel fills** (70% white): #DDF2EE #FFFFE8 #ECEAF4 #FED9D5 #D9E8F2 #FEE8D0 #E8F5D2 #FEF0F7 #F4F4F4 #EBD9EB #F0F9EE #FFFAD4

**Background**: white · **Ink**: `#222222`

Twelve light hues; pick 5-8 for a figure.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #8DD3C7 #FFFFB3 #BEBADA #FB8072 #80B1D3 #FDB462 #B3DE69 #FCCDE5 #D9D9D9 #BC80BD #CCEBC5 #FFED6F
- Pastel fills (large shapes; text #222222): #DDF2EE #FFFFE8 #ECEAF4 #FED9D5 #D9E8F2 #FEE8D0 #E8F5D2 #FEF0F7 #F4F4F4 #EBD9EB #F0F9EE #FFFAD4
```
```

#### `ltc-mterese`

```markdown
# M. Terese

- Group: `pastel`
- Source: loukesio/ltc-color-palettes — <https://github.com/loukesio/ltc-color-palettes>

**Base**: #F7DDAA #FAC3AD #F897A1 #9298BA #9CBEED

**Pastel fills** (70% white): #FDF5E6 #FEEDE6 #FDE0E3 #DEE0EA #E1ECFA

**Background**: white · **Ink**: `#222222`

Warm cream and coral with blue accents; fill-safe.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #F7DDAA #FAC3AD #F897A1 #9298BA #9CBEED
- Pastel fills (large shapes; text #222222): #FDF5E6 #FEEDE6 #FDE0E3 #DEE0EA #E1ECFA
```
```

#### `ltc-olga`

```markdown
# Olga

- Group: `pastel`
- Source: loukesio/ltc-color-palettes — <https://github.com/loukesio/ltc-color-palettes>

**Base**: #C9E3C2 #8BC8CB #ECCD80 #F5AB70 #9C87A1

**Pastel fills** (70% white): #EFF7ED #DCEEEF #F9F0D9 #FCE6D4 #E1DBE3

**Background**: white · **Ink**: `#222222`

Soft green, teal, sand and mauve; fill-safe.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #C9E3C2 #8BC8CB #ECCD80 #F5AB70 #9C87A1
- Pastel fills (large shapes; text #222222): #EFF7ED #DCEEEF #F9F0D9 #FCE6D4 #E1DBE3
```
```

#### `ltc-paloma`

```markdown
# Paloma

- Group: `pastel`
- Source: loukesio/ltc-color-palettes — <https://github.com/loukesio/ltc-color-palettes>

**Base**: #83AF9B #C8C8A9 #F8DA8A #F7BF95 #FE8CA1

**Pastel fills** (70% white): #DAE7E1 #EEEEE5 #FDF4DC #FDECDF #FFDCE3

**Background**: white · **Ink**: `#222222`

Nature-inspired; already pastel, so it is fill-safe with #222 text.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #83AF9B #C8C8A9 #F8DA8A #F7BF95 #FE8CA1
- Pastel fills (large shapes; text #222222): #DAE7E1 #EEEEE5 #FDF4DC #FDECDF #FFDCE3
```
```

#### `ltc-sylvie`

```markdown
# Sylvie

- Group: `pastel`
- Source: loukesio/ltc-color-palettes — <https://github.com/loukesio/ltc-color-palettes>

**Base**: #E8B961 #E88170 #C6BDE8 #5DB7C4 #FD95BC

**Pastel fills** (70% white): #F8EAD0 #F8D9D4 #EEEBF8 #CEE9ED #FEDFEB

**Background**: white · **Ink**: `#222222`

Golden, coral, lilac, teal and pink; louder than the others but still light.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this palette for the figure's main fills.
- Base colors (accents, outlines, small marks): #E8B961 #E88170 #C6BDE8 #5DB7C4 #FD95BC
- Pastel fills (large shapes; text #222222): #F8EAD0 #F8D9D4 #EEEBF8 #CEE9ED #FEDFEB
```
```

#### `studio-pastel`

```markdown
# Studio Pastel (current)

- Group: `pastel`
- Source: your screenshot

**Base**: #BEA5CC #9BB2DE #99CBC1 #FFF0C1 #F4C09E #EDB4B5

**Pastel fills** (70% white): #E6DDEC #D9E2F2 #D8EBE7 #FFF9E7 #FBE7DA #F8E2E3

**Background**: white · **Ink**: `#222222`

The current default: row 2 fills, the same six hues in four depths.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Start from this six-hue family for the figure's main fills.
- Default fill colors, row 2: #BEA5CC #9BB2DE #99CBC1 #FFF0C1 #F4C09E #EDB4B5
- The same six hues have four depth rows:
  row 1: #E6DDEC #D9E2F2 #D8EBE7 #FFF9E7 #FBE7DA #F8E2E3
  row 2: #BEA5CC #9BB2DE #99CBC1 #FFF0C1 #F4C09E #EDB4B5
  row 3: #9E78B3 #6589CC #6CB4A6 #EFD37C #EB945B #DE7476
  row 4: #795190 #3961AD #499082 #DBB336 #D06925 #CD3134
- Rows 1-4 work well for fills.
```
```

#### `xiaohongshu-pastel`

```markdown
# Xiaohongshu Pastel

- Group: `pastel`
- Source: Xiaohongshu (XHS)

**Fills**: #FBB770 #C9E4FD #DBEED3 #FBF5C3 #FACDE2 #8DD38D #EA9F80 #A0CCEF

**Background**: white · **Ink**: `#222222`

From Xiaohongshu (小红书); already pastel, use the eight hues directly as fills.

## Palette block (copy into `preferences/preferences.md`)

```text
PALETTE
- Use this palette directly for the figure's main fills.
- Fill colors: #FBB770 #C9E4FD #DBEED3 #FBF5C3 #FACDE2 #8DD38D #EA9F80 #A0CCEF
```
```
