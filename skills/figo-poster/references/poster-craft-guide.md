# Conference Poster Spec, Writing & Fill Levers Reference

## 1. The 7 Poster Cards & Layout Orientation

Ask the user via `ask_question`:
1. **`q-canvas` (Orientation)**: `portrait` (A0 portrait: `portrait/full` or `portrait/half`) vs `landscape` (60×36 in landscape: `landscape/full`, `landscape/half`, or `landscape/3col` [note: `landscape/3col` omits `ablation-study`]). Check `available_layouts` returned by `poster init` for the exact card IDs of each layout!
2. **`q-method-figure`**: Which figure in `figures/` fills the prominent Method hero band (`header.json` → `method_figure`)? If the project already has a `figo-*.png` blueprint, offer it first vs the paper's original figure.
3. **Links & Logos**: `code_url`, `project_url`, or institution logo files (never invent URLs; `paper_url` and `code_url` automatically become QR code tiles via `segno`!).

### The 7 Card Roles (`SECTIONS`)
- `problem`: Concrete gap/failure mode in numbers and why prior work falls short.
- `motivation`: Key insight making the method possible.
- `method`: Core steps ("what it does → what it buys"), paired beside the Method band's hero figure.
- `key-result`: Main experimental evidence + primary results figure from `figures/`.
- `ablation-study`: Component contributions or key parameter/comparison study.
- `headline-numbers`: 2–4 memorable metrics copied **verbatim** from the paper's tables.
- `takeaway`: 1–2 repeatable closing sentences (+ scope/limitation if stated).

## 2. `poster_spec.json` & `header.json` Schemas

Every string in a claim's `numbers` list **must appear verbatim in `extracted/paper.md`** (`78.8`, never rounded or reformatted to `78.80`; `submit-spec` rejects unsupported numbers!). No figure may appear in two cards or duplicate `header.json`'s `method_figure`.

### `<poster_pack>/poster_spec.json`
```json
{
  "orientation": "landscape",
  "sections": [
    {
      "id": "problem",
      "claims": [
        {
          "id": "claim-mem",
          "text": " Multi-task RL policies violate safety constraints under shifting budgets.",
          "numbers": []
        }
      ],
      "figures": []
    },
    {
      "id": "key-result",
      "claims": [
        {
          "id": "claim-main",
          "text": "Achieves highest safe return across 12 benchmarks with zero budget tuning.",
          "numbers": ["78.8", "0.054"]
        }
      ],
      "figures": ["fig3.png"]
    }
  ]
}
```

### `<poster_pack>/header.json`
```json
{
  "title": "Exact Paper Title as Printed",
  "authors": "Alice Smith<sup>1</sup>, Bob Lee<sup>2</sup>",
  "affiliations": "<sup>1</sup>Lab A, <sup>2</sup>University B",
  "contact": "alice@example.edu",
  "venue": "NeurIPS",
  "year": "2026",
  "venue_link": "",
  "paper_url": "https://arxiv.org/abs/2501.00000",
  "code_url": "https://github.com/example/repo",
  "project_url": "",
  "logos": [],
  "method_figure": "fig1.png",
  "method_caption": "Concise 1-line caption of the method overview."
}
```

## 3. Card HTML Rules & Poster Writing Voice (`cards/<card-id>.html`)

- **Whitelisted clean HTML fragments ONLY** (no `style="..."` inline attributes, no `<script>`, no raw LaTeX `\cite`/`\textbf`, no `[1]` citations, no `TODO`/`TBD` placeholders!).
- **Every claim** in `poster_spec.json` MUST be represented by an element carrying `data-spec-id="<claim-id>"` containing all of that claim's `numbers` verbatim!
- **Every assigned figure** in `section.figures` MUST appear as `<figure><img src="figures/<name>" alt=""><figcaption>Short caption</figcaption></figure>`.
- **Poster writing voice**:
  - Standing-distance scannability: short bullets leading with the metric/point (`<li><strong>8.6× lower memory</strong> than prior SNN baselines while preserving accuracy.</li>`), bolding at most one key phrase per bullet.
  - Strict faithfulness to `paper.md`: when expanding an underfilled card, pull real mechanisms, ablations, setups, or numbers from `paper.md`—never pad with vague filler or repeat another card!
  - End cards with plain `<p>` or `<ul>`, avoiding tinted callout boxes at the very bottom (which poke into card bottom padding).

## 4. Browser Fill Loop, Row Coupling & Levers

`poster call "<pack>" render` reports exact pixel/line deltas per card (`FULL`, `SPARSE` [add X px / ~N lines], `SPILLAGE`, `OVERFLOW`, `INNER_VOID`):

- **> 3 lines off**: Add or trim substantive text in `cards/<id>.html` within the card's `[low, high]` word capacity.
- **Rows move together**: Cards in the same row share height, and rows share the page—edit **all** off-band cards in a single pass before re-rendering!
- **<= 1 line off (fine-tuning levers via `set_lever`)**:
  - `gap` (`0..60` px on `<card-id>`): spreads vertical space between blocks for the last ~1 line (never use >1 line gap or the gate flags `"spread, not filled"` inner void!).
  - `figure_scale` (`0.8..1.0` on `<card-id>`): slightly shrinks a card's figure to free text lines when overflowing.
  - `font_scale` (`0.9..1.1` on `"poster"`): scales body text across **all** cards together when most cards miss the band in the same direction.
