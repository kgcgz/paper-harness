"""Build the palette cards under ``preferences/palettes/``.

Each card is a Markdown file with a ``PALETTE`` block (what
``preferences/preferences.md`` uses) and a PNG preview. The palette data lives
here; add a card to ``CARDS`` and run this file to regenerate the set.

    python preferences/palettes/build.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
CHECKOUT = ROOT.parents[1]
FONT_REG = CHECKOUT / "figo" / "fonts" / "data" / "DejaVuSans.ttf"
FONT_BOLD = CHECKOUT / "figo" / "fonts" / "data" / "DejaVuSans-Bold.ttf"
INK = "#222222"
WHITE = "#FFFFFF"
CARD_W = 1400
MARGIN = 28
GAP = 10
ROW_H = 76
LABEL_H = 22
TITLE_H = 88
FOOTER_H = 42

#: The palettes as named sets: base colors from the source, or explicit rows.
CARDS: list[dict[str, Any]] = [
    {
        "name": "studio-pastel",
        "title": "Studio Pastel (current)",
        "group": "pastel",
        "source": "your screenshot",
        "url": "",
        "rows": [
            ["#E6DDEC", "#D9E2F2", "#D8EBE7", "#FFF9E7", "#FBE7DA", "#F8E2E3"],
            ["#BEA5CC", "#9BB2DE", "#99CBC1", "#FFF0C1", "#F4C09E", "#EDB4B5"],
            ["#9E78B3", "#6589CC", "#6CB4A6", "#EFD37C", "#EB945B", "#DE7476"],
            ["#795190", "#3961AD", "#499082", "#DBB336", "#D06925", "#CD3134"],
        ],
        "row_labels": ["row 1", "row 2 (default)", "row 3", "row 4"],
        "note": "The current default: row 2 fills, the same six hues in four depths.",
    },
    {
        "name": "ltc-paloma",
        "title": "Paloma",
        "group": "pastel",
        "source": "loukesio/ltc-color-palettes",
        "url": "https://github.com/loukesio/ltc-color-palettes",
        "base": ["#83AF9B", "#C8C8A9", "#F8DA8A", "#F7BF95", "#FE8CA1"],
        "note": "Nature-inspired; already pastel, so it is fill-safe with #222 text.",
    },
    {
        "name": "ltc-olga",
        "title": "Olga",
        "group": "pastel",
        "source": "loukesio/ltc-color-palettes",
        "url": "https://github.com/loukesio/ltc-color-palettes",
        "base": ["#C9E3C2", "#8BC8CB", "#ECCD80", "#F5AB70", "#9C87A1"],
        "note": "Soft green, teal, sand and mauve; fill-safe.",
    },
    {
        "name": "ltc-mterese",
        "title": "M. Terese",
        "group": "pastel",
        "source": "loukesio/ltc-color-palettes",
        "url": "https://github.com/loukesio/ltc-color-palettes",
        "base": ["#F7DDAA", "#FAC3AD", "#F897A1", "#9298BA", "#9CBEED"],
        "note": "Warm cream and coral with blue accents; fill-safe.",
    },
    {
        "name": "ltc-sylvie",
        "title": "Sylvie",
        "group": "pastel",
        "source": "loukesio/ltc-color-palettes",
        "url": "https://github.com/loukesio/ltc-color-palettes",
        "base": ["#E8B961", "#E88170", "#C6BDE8", "#5DB7C4", "#FD95BC"],
        "note": "Golden, coral, lilac, teal and pink; louder than the others but still light.",
    },
    {
        "name": "colorbrewer-set2",
        "title": "ColorBrewer Set2",
        "group": "pastel",
        "source": "ColorBrewer / d3-scale-chromatic",
        "url": "https://github.com/d3/d3-scale-chromatic",
        "base": [
            "#66C2A5",
            "#FC8D62",
            "#8DA0CB",
            "#E78AC3",
            "#A6D854",
            "#FFD92F",
            "#E5C494",
            "#B3B3B3",
        ],
        "note": "The classic qualitative set; already light enough for fills.",
    },
    {
        "name": "colorbrewer-set3",
        "title": "ColorBrewer Set3",
        "group": "pastel",
        "source": "ColorBrewer / d3-scale-chromatic",
        "url": "https://github.com/d3/d3-scale-chromatic",
        "base": [
            "#8DD3C7",
            "#FFFFB3",
            "#BEBADA",
            "#FB8072",
            "#80B1D3",
            "#FDB462",
            "#B3DE69",
            "#FCCDE5",
            "#D9D9D9",
            "#BC80BD",
            "#CCEBC5",
            "#FFED6F",
        ],
        "note": "Twelve light hues; pick 5-8 for a figure.",
    },
    {
        "name": "ggsci-npg",
        "title": "NPG (Nature journals)",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#E64B35",
            "#4DBBD5",
            "#00A087",
            "#3C5488",
            "#F39B7F",
            "#8491B4",
            "#91D1C2",
            "#DC0000",
            "#7E6148",
            "#B09C85",
        ],
        "note": "Journal-derived; base for accents, pastel fills for large shapes.",
    },
    {
        "name": "ggsci-aaas",
        "title": "AAAS (Science)",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#3B4992",
            "#EE0000",
            "#008B45",
            "#631879",
            "#008280",
            "#BB0021",
            "#5F559B",
            "#A20056",
            "#808180",
            "#1B1919",
        ],
        "note": "Journal-derived; high contrast; keep the base for accents.",
    },
    {
        "name": "ggsci-lancet",
        "title": "Lancet Oncology",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#00468B",
            "#ED0000",
            "#42B540",
            "#0099B4",
            "#925E9F",
            "#FDAF91",
            "#AD002A",
            "#ADB6B6",
            "#1B1919",
        ],
        "note": "Journal-derived; strong blue and red; pastel fills for shapes.",
    },
    {
        "name": "ggsci-nejm",
        "title": "NEJM",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#BC3C29",
            "#0072B5",
            "#E18727",
            "#20854E",
            "#7876B1",
            "#6F99AD",
            "#FFDC91",
            "#EE4C97",
        ],
        "note": "Journal-derived; red, blue, orange, green, purple.",
    },
    {
        "name": "ggsci-jama",
        "title": "JAMA",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#374E55",
            "#DF8F44",
            "#00A1D5",
            "#B24745",
            "#79AF97",
            "#6A6599",
            "#80796B",
        ],
        "note": "Journal-derived; muted slate, orange, cyan and red.",
    },
    {
        "name": "ggsci-bmj",
        "title": "BMJ",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#2A6EBB",
            "#F0AB00",
            "#C50084",
            "#7D5CC6",
            "#E37222",
            "#69BE28",
            "#00B2A9",
            "#CD202C",
            "#747678",
        ],
        "note": "BMJ living style guide; nine clear hues.",
    },
    {
        "name": "ggsci-jco",
        "title": "JCO",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#0073C2",
            "#EFC000",
            "#868686",
            "#CD534C",
            "#7AA6DC",
            "#003C67",
            "#8F7700",
            "#3B3B3B",
            "#A73030",
            "#4A6990",
        ],
        "note": "Journal of Clinical Oncology; blue/gold/red family.",
    },
    {
        "name": "ggsci-frontiers",
        "title": "Frontiers",
        "group": "journals",
        "source": "nanxstats/ggsci — R/palettes.R",
        "url": "https://github.com/nanxstats/ggsci",
        "base": [
            "#D51317",
            "#F39200",
            "#EFD500",
            "#95C11F",
            "#007B3D",
            "#31B7BC",
            "#0094CD",
            "#164194",
            "#6F286A",
            "#706F6F",
        ],
        "note": "Journal-derived; warm-to-cool spectrum.",
    },
    {
        "name": "okabe-ito",
        "title": "Okabe-Ito",
        "group": "accessible",
        "source": "JLSteenwyk/ggpubfigs — ito_seven",
        "url": "https://github.com/JLSteenwyk/ggpubfigs",
        "base": [
            "#0072B2",
            "#D55E00",
            "#009E73",
            "#CC79A7",
            "#56B4E9",
            "#E69F00",
            "#F0E442",
        ],
        "note": "The standard colorblind-safe palette; base for accents.",
    },
    {
        "name": "tol-bright",
        "title": "Paul Tol bright",
        "group": "accessible",
        "source": "JLSteenwyk/ggpubfigs — bright_seven",
        "url": "https://github.com/JLSteenwyk/ggpubfigs",
        "base": [
            "#4477AA",
            "#EE6677",
            "#228833",
            "#CCBB44",
            "#66CCEE",
            "#AA3377",
            "#BBBBBB",
        ],
        "note": "Colorblind-safe; seven clear hues.",
    },
    {
        "name": "tol-muted",
        "title": "Paul Tol muted",
        "group": "accessible",
        "source": "JLSteenwyk/ggpubfigs — tol_eight",
        "url": "https://github.com/JLSteenwyk/ggpubfigs",
        "base": [
            "#332288",
            "#117733",
            "#44AA99",
            "#88CCEE",
            "#DDCC77",
            "#CC6677",
            "#AA4499",
            "#882255",
        ],
        "note": "Colorblind-safe and softer; good for many categories.",
    },
    {
        "name": "ibm-colorblind",
        "title": "IBM colorblind-safe",
        "group": "accessible",
        "source": "JLSteenwyk/ggpubfigs — ibm_five",
        "url": "https://github.com/JLSteenwyk/ggpubfigs",
        "base": ["#648FFF", "#785EF0", "#DC267F", "#FE6100", "#FFB000"],
        "note": "Five accessible hues; strong contrast.",
    },
    {
        "name": "tableau-10",
        "title": "Tableau 10",
        "group": "accessible",
        "source": "JLSteenwyk/ggpubfigs — tableau_ten",
        "url": "https://github.com/JLSteenwyk/ggpubfigs",
        "base": [
            "#4E79A7",
            "#F28E2B",
            "#E15759",
            "#76B7B2",
            "#59A14F",
            "#EDC948",
            "#B07AA1",
            "#FF9DA7",
            "#9C755F",
            "#BAB0AC",
        ],
        "note": "Familiar categorical set; accessible enough for most figures.",
    },
    {
        "name": "colorbrewer-dark2",
        "title": "ColorBrewer Dark2",
        "group": "accessible",
        "source": "ColorBrewer / d3-scale-chromatic",
        "url": "https://github.com/d3/d3-scale-chromatic",
        "base": [
            "#1B9E77",
            "#D95F02",
            "#7570B3",
            "#E7298A",
            "#66A61E",
            "#E6AB02",
            "#A6761D",
            "#666666",
        ],
        "note": "Saturated; use the base for small marks and the pastel row for fills.",
    },
    {
        "name": "xiaohongshu-pastel",
        "title": "Xiaohongshu Pastel",
        "group": "pastel",
        "source": "Xiaohongshu (XHS)",
        "url": "",
        "base": [
            "#FBB770",
            "#C9E4FD",
            "#DBEED3",
            "#FBF5C3",
            "#FACDE2",
            "#8DD38D",
            "#EA9F80",
            "#A0CCEF",
        ],
        "fills_only": True,
        "note": "From Xiaohongshu (小红书); already pastel, use the eight hues directly as fills.",
    },
]


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _pastel(hex_color: str, amount: float = 0.7) -> str:
    """Mix a color with white: 0.7 is a light fill, 0.0 the base color."""
    rgb = _rgb(hex_color)
    return _hex(tuple(round(255 * amount + channel * (1 - amount)) for channel in rgb))


def _prepared(card: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(card)
    if card.get("fills_only"):
        base = list(card["base"])
        prepared["card_rows"] = [base]
        prepared["card_labels"] = ["fills"]
        prepared["base"] = base
        prepared["pastel"] = base
    elif "rows" in card:
        prepared["card_rows"] = [list(row) for row in card["rows"]]
        prepared["card_labels"] = list(card["row_labels"])
        prepared["base"] = card["rows"][1]
        prepared["pastel"] = card["rows"][0]
    else:
        base = list(card["base"])
        prepared["card_rows"] = [base, [_pastel(color) for color in base]]
        prepared["card_labels"] = ["base", "fills (70% white)"]
        prepared["base"] = base
        prepared["pastel"] = prepared["card_rows"][1]
    return prepared


def _block(card: dict[str, Any]) -> str:
    if card.get("fills_only"):
        base = " ".join(card["base"])
        return "\n".join(
            [
                "PALETTE",
                "- Use this palette directly for the figure's main fills.",
                f"- Fill colors: {base}",
            ]
        )
    if card["name"] == "studio-pastel":
        rows = card["rows"]
        lines = [
            "PALETTE",
            "- Start from this six-hue family for the figure's main fills.",
            "- Default fill colors, row 2: " + " ".join(rows[1]),
            "- The same six hues have four depth rows:",
        ]
        lines += [
            f"  row {index}: " + " ".join(row) for index, row in enumerate(rows, 1)
        ]
        lines.append("- Rows 1-4 work well for fills.")
        return "\n".join(lines)
    base = " ".join(card["base"])
    pastel = " ".join(_pastel(color) for color in card["base"])
    return "\n".join(
        [
            "PALETTE",
            "- Start from this palette for the figure's main fills.",
            f"- Base colors (accents, outlines, small marks): {base}",
            f"- Pastel fills (large shapes; text {INK}): {pastel}",
        ]
    )


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def _card_image(card: dict[str, Any], path: Path) -> None:
    rows = card["card_rows"]
    labels = card["card_labels"]
    columns = max(len(row) for row in rows)
    swatch = (CARD_W - 2 * MARGIN - (columns - 1) * GAP) / columns
    row_height = ROW_H + LABEL_H + 26
    height = TITLE_H + len(rows) * row_height + FOOTER_H
    image = Image.new("RGB", (CARD_W, height), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (2, 2, CARD_W - 3, height - 3), radius=18, outline="#D5D9DF", width=2
    )
    draw.text((MARGIN, 18), card["title"], font=_font(FONT_BOLD, 26), fill="#1F2933")
    group = f"{card['group']}  ·  {card['source']}"
    draw.text((MARGIN, 52), group, font=_font(FONT_REG, 13), fill="#6B7280")
    label_font = _font(FONT_REG, 13)
    swatch_font = _font(FONT_REG, 9 if columns > 8 else 11)
    for r, (row, label) in enumerate(zip(rows, labels, strict=True)):
        top = TITLE_H + r * row_height
        draw.text((MARGIN, top), label, font=label_font, fill="#4B5563")
        y = top + LABEL_H
        for c, color in enumerate(row):
            x = MARGIN + c * (swatch + GAP)
            draw.rounded_rectangle(
                (x, y, x + swatch, y + ROW_H),
                radius=9,
                fill=color,
                outline="#C9CED6",
                width=1,
            )
            text = color.upper()
            width = draw.textlength(text, font=swatch_font)
            draw.text(
                (x + (swatch - width) / 2, y + ROW_H + 4),
                text,
                font=swatch_font,
                fill="#374151",
            )
    footer = f"White background   ·   Ink {INK}   ·   " + (
        "already pastel; use as fills"
        if card.get("fills_only")
        else "base for accents, pastel for fills"
    )
    draw.text((MARGIN, height - 30), footer, font=_font(FONT_REG, 11), fill="#6B7280")
    image.save(path, optimize=True)


def _write_markdown(card: dict[str, Any], path: Path) -> None:
    lines = [
        f"# {card['title']}",
        "",
        f"- Group: `{card['group']}`",
        f"- Source: {card['source']}"
        + (f" — <{card['url']}>" if card.get("url") else ""),
        "",
    ]
    if card.get("fills_only"):
        lines += [f"**Fills**: {' '.join(card['base'])}", ""]
    else:
        lines += [
            f"**Base**: {' '.join(card['base'])}",
            "",
            f"**Pastel fills** (70% white): {' '.join(card['pastel'])}",
            "",
        ]
    lines += [
        f"**Background**: white · **Ink**: `{INK}`",
        "",
        card["note"],
        "",
        "## Palette block (copy into `preferences/preferences.md`)",
        "",
        "```text",
        _block(card),
        "```",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_index(cards: list[dict[str, Any]], path: Path) -> None:
    lines = [
        "# Palette cards",
        "",
        "One card per palette: a PNG preview and a Markdown file with the `PALETTE` block.",
        "To activate a card, run from the checkout root:",
        "",
        "```bash",
        "python preferences/palettes/use.py <name>",
        "```",
        "",
        "It replaces only the `PALETTE` section of `preferences/preferences.md`;",
        "`COLOR USE` and `TEXT` stay. You can also copy the block by hand.",
        "",
        "Base colors are the source palette; pastel fills are 70% white mixes for large",
        "shapes with `#222222` text. Use the base for accents, outlines, and small marks.",
        "Cards marked fills-only (for example Xiaohongshu Pastel) use the source colors",
        "directly as fills.",
        "",
        "![all cards](cards.png)",
        "",
        "| group | name | title | source | preview |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| {card['group']} | `{card['name']}` | {card['title']} | "
        f"{card['source']} | [png]({card['group']}/{card['name']}.png) |"
        for card in cards
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_sheet(cards: list[dict[str, Any]], path: Path) -> None:
    images = [
        Image.open(ROOT / card["group"] / f"{card['name']}.png") for card in cards
    ]
    columns = 2
    gap = 24
    top = 84
    rows = (len(images) + columns - 1) // columns
    widths = CARD_W * columns + gap * (columns + 1)
    heights = [0] * rows
    for index, image in enumerate(images):
        heights[index // columns] = max(heights[index // columns], image.height)
    sheet = Image.new("RGB", (widths, top + sum(heights) + gap * (rows + 1)), "#EEF1F4")
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (32, 24),
        "Scientific figure palettes — cards",
        font=_font(FONT_BOLD, 30),
        fill="#1F2933",
    )
    y = top + gap
    for index, image in enumerate(images):
        row, column = divmod(index, columns)
        x = gap + column * (CARD_W + gap)
        sheet.paste(image, (x, y))
        if column == columns - 1:
            y += heights[row] + gap
    sheet.save(path, optimize=True)


def main() -> None:
    cards = [_prepared(card) for card in CARDS]
    for card in cards:
        directory = ROOT / card["group"]
        directory.mkdir(parents=True, exist_ok=True)
        _write_markdown(card, directory / f"{card['name']}.md")
        _card_image(card, directory / f"{card['name']}.png")
    _write_index(cards, ROOT / "README.md")
    _write_sheet(cards, ROOT / "cards.png")
    print(f"built {len(cards)} cards under {ROOT}")


if __name__ == "__main__":
    main()
