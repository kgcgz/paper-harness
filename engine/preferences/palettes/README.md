# Palette cards

One card per palette: a PNG preview and a Markdown file with the `PALETTE` block.
To activate a card, run from the checkout root:

```bash
python preferences/palettes/use.py <name>
```

It replaces only the `PALETTE` section of `preferences/preferences.md`;
`COLOR USE` and `TEXT` stay. Without that file (the default: figo draws in its
default look), it writes one holding the palette alone. You can also copy the
block by hand.

Base colors are the source palette; pastel fills are 70% white mixes for large
shapes with `#222222` text. Use the base for accents, outlines, and small marks.
Cards marked fills-only (for example Xiaohongshu Pastel) use the source colors
directly as fills.

![all cards](cards.png)

| group | name | title | source | preview |
| --- | --- | --- | --- | --- |
| pastel | `studio-pastel` | Studio Pastel (current) | your screenshot | [png](pastel/studio-pastel.png) |
| pastel | `ltc-paloma` | Paloma | loukesio/ltc-color-palettes | [png](pastel/ltc-paloma.png) |
| pastel | `ltc-olga` | Olga | loukesio/ltc-color-palettes | [png](pastel/ltc-olga.png) |
| pastel | `ltc-mterese` | M. Terese | loukesio/ltc-color-palettes | [png](pastel/ltc-mterese.png) |
| pastel | `ltc-sylvie` | Sylvie | loukesio/ltc-color-palettes | [png](pastel/ltc-sylvie.png) |
| pastel | `colorbrewer-set2` | ColorBrewer Set2 | ColorBrewer / d3-scale-chromatic | [png](pastel/colorbrewer-set2.png) |
| pastel | `colorbrewer-set3` | ColorBrewer Set3 | ColorBrewer / d3-scale-chromatic | [png](pastel/colorbrewer-set3.png) |
| journals | `ggsci-npg` | NPG (Nature journals) | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-npg.png) |
| journals | `ggsci-aaas` | AAAS (Science) | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-aaas.png) |
| journals | `ggsci-lancet` | Lancet Oncology | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-lancet.png) |
| journals | `ggsci-nejm` | NEJM | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-nejm.png) |
| journals | `ggsci-jama` | JAMA | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-jama.png) |
| journals | `ggsci-bmj` | BMJ | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-bmj.png) |
| journals | `ggsci-jco` | JCO | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-jco.png) |
| journals | `ggsci-frontiers` | Frontiers | nanxstats/ggsci — R/palettes.R | [png](journals/ggsci-frontiers.png) |
| accessible | `okabe-ito` | Okabe-Ito | JLSteenwyk/ggpubfigs — ito_seven | [png](accessible/okabe-ito.png) |
| accessible | `tol-bright` | Paul Tol bright | JLSteenwyk/ggpubfigs — bright_seven | [png](accessible/tol-bright.png) |
| accessible | `tol-muted` | Paul Tol muted | JLSteenwyk/ggpubfigs — tol_eight | [png](accessible/tol-muted.png) |
| accessible | `ibm-colorblind` | IBM colorblind-safe | JLSteenwyk/ggpubfigs — ibm_five | [png](accessible/ibm-colorblind.png) |
| accessible | `tableau-10` | Tableau 10 | JLSteenwyk/ggpubfigs — tableau_ten | [png](accessible/tableau-10.png) |
| accessible | `colorbrewer-dark2` | ColorBrewer Dark2 | ColorBrewer / d3-scale-chromatic | [png](accessible/colorbrewer-dark2.png) |
| pastel | `xiaohongshu-pastel` | Xiaohongshu Pastel | Xiaohongshu (XHS) | [png](pastel/xiaohongshu-pastel.png) |
