---
name: web-research
description: "Look up how other papers draw the same method, task, and things before writing the brief: the closest prior work or a baseline, and each concrete thing the figure shows. Use it in every spec session, first."
metadata:
  phases: spec, style
---

# Web research: look at how others drew it

The paper says what the method is; it rarely says how to draw it. Related
papers, especially the baselines it compares with, show how their authors
drew the same robots, data, and modules, and that is the best guide to a rich,
recognizable figure.

## What every spec session looks up

Before writing `notes/brief.md`, every time, even when the paper seems clear:

1. **The closest prior work or a baseline.** Find the paper the method builds
   on or compares with, open its method figure, and look at it: how many
   parts it draws, what is pictured inside each, how dense it is. This sets
   the level of detail the image prompts ask for.
2. **Each concrete thing the figure draws.** A robot, a sensor, a scene, a
   kind of data (a point cloud, a trajectory, a feature map, a molecule):
   find one real figure that draws it.
3. **The key mechanism**, when the paper has no figure of it: one picture
   idea from a related figure.

Do not search for what the paper already states, and do not take the paper's
own figure: what counts is how others drew it. Search before you ask the user
a question the web can answer; ask what only the user knows.

A session has 8 searches and 6 opened pages; choose the queries that answer
the three points above.

## How

1. **Find papers** with `web_search(query, kind="papers")`: OpenAlex returns
   titles, years, venues, landing pages, and open PDFs. Search for a
   baseline's name or the method's terms.
2. **Find pages** with `web_search(query, kind="pages")` when you need a
   project page or a paper's HTML page; it answers from Bing.
3. **Open a result** with `web_fetch`: the page is saved under `notes/web/`
   and its text comes back with its figures, each one's image URLs and
   caption. Open a figure's image URL with `web_fetch` to see it; there is no
   need to parse a saved page yourself.
4. **Read text** of a page when you need a fact; keep it short.

When the run also has MCP search tools (`mcp__*`), use them first for pages:
they answer in one call. figo's own tools above are always there.

## What to take, and what to write down

- **Drawing ideas** (how a robot, a scene, a feature map, a comparison is
  drawn; what makes a figure rich) go straight into the summary's `Drawing`
  and the image prompts. Describe them in your own words; never copy another
  figure's layout whole, its labels, or its text.
- **Content** the paper does not state (a module of a baseline, how a
  baseline is wired) may enter the figure only through the summary: write it
  there with its source and list it under `## Assumptions`, so the user
  confirms it. In the spec, its `ref` is `web:<n>`.
- Keep `notes/sources.md`: one line per source used, `<n>. <title> — <url> —
  what you took`.

## In the style session

The spec is frozen; the web cannot change which components the figure has.
Look up how other papers draw this layout when the library is thin, but the
style contract still cites only the library figures in the set.

## Done

`notes/sources.md` cites at least one other paper's figure or page that you
opened with `web_fetch`; `submit_spec` notes it when none is. If nothing useful
exists (no network, no related work), add a `## Searched` section that lists
each query and why its results were not used.

Every baseline the figure draws has been looked up, every concrete thing it
draws has a picture idea from a real figure or the paper, and every web fact
the figure uses is in `notes/sources.md` and, if it is content, confirmed in
the summary.
