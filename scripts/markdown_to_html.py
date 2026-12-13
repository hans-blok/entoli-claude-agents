#!/usr/bin/env python3
"""
Markdown to HTML — standalone page per Markdown document.

Converts one Markdown file, or every `*.md` file in a directory, into a
standalone HTML page next to the source (`<name>.md` becomes `<name>.html`),
or into the file or directory given with `--output`.

This is a REPRESENTATION transformation only. The Markdown source stays
authoritative and is never changed.

Supported:

- YAML frontmatter: removed from the body; `name` (or `title`) becomes the
  page title, otherwise the first `#` heading or the file name is used.
- GitHub-style heading anchors, so that a table of contents with links such
  as `#52-eén-structuur-twee-verschijningsvormen` keeps working.
- Nested lists indented with two spaces (Python-Markdown expects four).
- Tables, fenced code blocks, footnotes, attribute lists and definition lists.
- A list that directly follows a line of text is still read as a list.
- Emoji and other pictographs are left out of the page; arrows stay.
- Chapters and levels collapse: every `#` and `##` section after the title
  becomes a `<details>` element. Top-level sections start open, nested ones
  closed; a link to an anchor opens the sections around it.
- A `##` heading marked `{: .group }` is a group between its `#` chapter and
  the `##` sections after it: those sections nest inside it, up to the next
  group or chapter. A group starts open.
- The body of a `### Definition` section is set as a quotation.
- A register page (`*.register.md`) gets a favicon: the green square of the
  doctrine pages, with the letter R.
- A register page (frontmatter `canon`) shows the Element-key of every
  Element with its Element id, and of every Position Element under its
  definition. The value is the register's own `**Element-key:**` line after
  the declaration block (written by scripts/compile_semantic_graph.py), or
  else the key in the Canon's Semantic Graph; a difference is reported.
- ```mermaid blocks: rendered in the browser with Mermaid from a CDN. A block
  whose frontmatter sets `layout: elk` is rendered with Mermaid 11 and the ELK
  layout, which also honours subgraph styles and dotted links; every other
  block keeps Mermaid 10.
- `--omit KOP` (repeatable) leaves out every section with that heading, and
  every paragraph that opens with that bold lead (`**KOP.**`). A register page
  names what it leaves out, in its frontmatter (`omitted-sections`) and in the
  visible notice.
- `--fold KOP` (repeatable) keeps those sections and lead paragraphs, but shows
  each one collapsed, under its heading or lead as a summary. A register page
  names what it folds, in its frontmatter (`folded-sections`) and in the
  visible notice.

The page has light and dark themes and no other external dependencies.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from pathlib import Path

try:
    import markdown
except ImportError:  # pragma: no cover - environment check
    sys.exit("Python-Markdown ontbreekt. Installeer het met: pip install markdown")

try:
    import yaml
except ImportError:  # pragma: no cover - optional dependency
    yaml = None

FRONTMATTER = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n", re.DOTALL)
FENCE = re.compile(r"^\s*(```|~~~)")
LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")
MERMAID = re.compile(
    r'<pre><code class="language-mermaid">(.*?)</code></pre>', re.DOTALL
)
H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
BOLD_LEAD = re.compile(r"^\*\*(.+?)\*\*")
# Pictographs only; arrows (U+2190-21FF) and dashes carry meaning and stay.
EMOJI = "[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌚⌛⏩-⏺️‍]"
EMOJI_WITH_SPACE = re.compile(f" *{EMOJI}+")
SECTION_HEADING = re.compile(r"^<h([12])\b", re.MULTILINE)
GROUP_HEADING = re.compile(r'^<h2 class="group"')
ANCHOR_LINE = re.compile(r'^<a id="[^"]+"></a>\s*$')
RULE_LINE = re.compile(r"^-{3,}\s*$")
ANCHOR_PARAGRAPH = re.compile(r'(?:<hr>\s*)?<p><a id="([^"]+)"></a></p>\s*$')
TRAILING_RULE = re.compile(r"(?:\s*<hr>)+\s*$")
DEFINITION = re.compile(
    r'(<h3 id="[^"]*">\s*(?:Definition|Definitie)\s*</h3>\n)(.*?)(?=^<h[1-6]\b|^<hr>|\Z)',
    re.DOTALL | re.MULTILINE,
)
META_PARAGRAPH = re.compile(r"<p>(<strong>[^<]+:</strong>.*?)</p>", re.DOTALL)
# The Register Authoring Contract grammar (scripts/compile_semantic_graph.py):
# an Element is a `##` heading, one blank line and a block of `**Key:** value`
# lines; a Position Element is a line `- **Name** `id` — definition` under
# `### Positions`.
ELEMENT_ID_LINE = re.compile(r"^\*\*Element id:\*\*\s*(\S+)\s*$")
UUID_LINE = re.compile(r"^\*\*Element-(?:key|UUID):\*\*\s*`?([^`\s]+)`?\s*$")
POSITION_LINE = re.compile(r"^- \*\*[^*]+\*\*\s+`(?P<id>[^`]+)`\s*—\s*.+$")

MERMAID_VERSION = "10.9.1"
MERMAID_ELK_VERSION = "11.4.1"
LAYOUT_ELK_VERSION = "0.1.7"
ELK_LAYOUT = re.compile(r"^\s*layout:\s*elk\s*$", re.MULTILINE)

# Calm reading typography: one weight (600) for headings and emphasis, small
# size steps, colour only for links and the collapse markers. Section labels
# such as `### Definition` are set as small labels, not as headings that
# compete with the lemma title.
CSS = """\
:root { --bg:#fff; --fg:#1d2327; --muted:#5b6670; --line:#dde2e6; --accent:#215732; --code:#f3f5f6; }
@media (prefers-color-scheme: dark) { :root { --bg:#14181b; --fg:#e1e5e8; --muted:#9aa5ad; --line:#2c3439; --accent:#6cc08a; --code:#1e2428; } }
html { font-size:clamp(100%, .85rem + .25vw, 111.11%); }
body { background:var(--bg); color:var(--fg); font:1rem/1.6 system-ui,-apple-system,"Segoe UI",sans-serif; margin:0; }
main { max-width:38rem; margin:0 auto; padding:2rem 1rem 4rem; }
p, ul, ol, dl, table, pre, blockquote { margin:0 0 .9rem; }
p, li, dd, td { hyphens:manual; overflow-wrap:break-word; text-wrap:pretty; }
td { hyphens:auto; hyphenate-limit-chars:12 5 5; }
@media (max-width:36em) { p, li, dd { hyphens:auto; hyphenate-limit-chars:12 5 5; } }
ul, ol { padding-left:1.4rem; }
li + li { margin-top:.2rem; }
li > ul, li > ol { margin:.2rem 0; }
strong, b, th { font-weight:600; }
h1, h2, h3, h4 { font-weight:600; line-height:1.3; text-wrap:balance; }
h1 { font-size:1.6rem; margin:1.5rem 0 1rem; letter-spacing:-.005em; }
h2 { font-size:1.2rem; margin:2rem 0 .6rem; }
h3 { font-size:.78rem; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:1.6rem 0 .4rem; }
h4 { font-size:1rem; margin:1.2rem 0 .4rem; }
:target { scroll-margin-top:1rem; }
a { color:var(--accent); text-decoration-thickness:1px; text-underline-offset:.15em; }
a:hover { text-decoration-thickness:2px; }
a:focus-visible, summary:focus-visible, button:focus-visible { outline:2px solid var(--accent); outline-offset:2px; border-radius:2px; }
hr { border:0; border-top:1px solid var(--line); margin:1.5rem 0; }
img { max-width:100%; height:auto; display:block; margin:1rem auto; }
table { border-collapse:collapse; width:100%; font-size:.9rem; line-height:1.45; display:block; overflow-x:auto; }
th, td { border:1px solid var(--line); padding:.35rem .55rem; text-align:left; vertical-align:top; }
th { background:var(--code); }
td code { overflow-wrap:anywhere; }
blockquote { border-left:2px solid var(--line); padding:0 0 0 1rem; }
blockquote > :last-child { margin-bottom:0; }
code { font-family:ui-monospace,"Cascadia Mono",Consolas,"SF Mono",Menlo,monospace; background:var(--code); padding:.05em .25em; border-radius:3px; font-size:.86em; }
pre { background:var(--code); padding:.8rem 1rem; overflow-x:auto; border-radius:4px; line-height:1.45; }
pre code { background:none; padding:0; font-size:.86rem; }
pre.mermaid, pre.mermaid-elk { background:transparent; text-align:center; }
blockquote.definition { border-left:2px solid var(--accent); padding:.1rem 0 .1rem 1rem; font-size:1.05rem; line-height:1.55; }
blockquote.definition p { margin:0 0 .4rem; }
blockquote.definition p:last-child { margin-bottom:0; }
p.meta { color:var(--muted); font-size:.82rem; line-height:1.55; margin-bottom:1rem; }
p.meta strong { font-weight:500; }
.element-key { display:block; color:var(--muted); font-size:.82rem; }
details.section > summary { cursor:pointer; list-style:none; display:flex; align-items:baseline; gap:.55rem; border-radius:2px; }
details.section > summary::-webkit-details-marker { display:none; }
details.section > summary::before { content:"\\25B8"; flex:none; width:.8rem; font-size:.8rem; color:var(--muted); transition:transform .15s; }
details.section[open] > summary::before { transform:rotate(90deg); }
details.section > summary:hover::before { color:var(--accent); }
details.section > summary > h1, details.section > summary > h2 { margin:0; border:0; padding:0; }
details.level-1 > summary { margin:2.75rem 0 .5rem; padding-bottom:.4rem; border-bottom:1px solid var(--line); }
details.level-1 > summary > h1 { font-size:1.3rem; }
details.level-group > summary { margin:1.6rem 0 .3rem; }
details.level-group > summary > h2 { font-size:.82rem; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); }
details.level-group > summary:hover > h2 { color:var(--fg); }
details.fold { margin:.4rem 0 .9rem; }
details.fold > summary { cursor:pointer; font-size:.78rem; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:1.2rem 0 .4rem; }
details.fold > summary:hover { color:var(--fg); }
details.fold[open] > summary { margin-bottom:.4rem; }
details.level-2 > summary { padding:.45rem 0; border-bottom:1px solid var(--line); }
details.level-2 > summary > h2 { font-size:1.05rem; }
details.level-2[open] > summary { border-bottom-color:transparent; }
details.level-2[open] { padding:0 0 1rem 1.35rem; border-bottom:1px solid var(--line); }
details.level-2[open] > summary { margin-left:-1.35rem; }
details.level-2 > summary + * { margin-top:.2rem; }
@media (max-width:36em) { details.level-2[open] { padding-left:.6rem; } details.level-2[open] > summary { margin-left:-.6rem; } }
.section-toolbar { display:flex; gap:.4rem; justify-content:flex-end; margin:1rem 0 0; }
.section-toolbar button { font:inherit; font-size:.8rem; color:var(--muted); background:transparent; border:1px solid var(--line); border-radius:4px; padding:.15rem .55rem; cursor:pointer; }
.section-toolbar button:hover { color:var(--fg); border-color:var(--muted); }
.derived-notice { border:1px solid var(--line); border-radius:4px; padding:.45rem .8rem; color:var(--muted); font-size:.82rem; line-height:1.5; }
.derived-notice code { font-size:.95em; }
@media print {
  body { font-size:10.5pt; background:#fff; color:#000; }
  main { max-width:none; padding:0; }
  a { color:inherit; }
  details.section > summary::before, .section-toolbar { display:none; }
  details.level-2[open], details.level-2[open] > summary { padding-left:0; margin-left:0; }
  h1, h2, h3, summary { break-after:avoid; }
  blockquote, pre, tr { break-inside:avoid; }
}"""

SECTION_TOOLBAR = (
    '<div class="section-toolbar">'
    '<button type="button" data-sections="open">Alles uitklappen</button>'
    '<button type="button" data-sections="close">Alles inklappen</button>'
    "</div>\n"
)

SECTION_SCRIPT = """\
<script>
(() => {
  const sections = () => document.querySelectorAll("details.section, details.fold");
  document.querySelectorAll("[data-sections]").forEach(button =>
    button.addEventListener("click", () => {
      const open = button.dataset.sections === "open";
      sections().forEach(d => { d.open = open; });
    }));
  const reveal = () => {
    const id = decodeURIComponent(location.hash.slice(1));
    const target = id && document.getElementById(id);
    if (!target) return;
    for (let d = target.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    target.scrollIntoView();
  };
  addEventListener("hashchange", reveal);
  // A link to the current hash fires no hashchange; reopen its sections anyway.
  document.addEventListener("click", event => {
    const link = event.target.closest('a[href^="#"]');
    if (link && link.hash === location.hash) { event.preventDefault(); reveal(); }
  });
  reveal();
  addEventListener("beforeprint", () => sections().forEach(d => { d.open = true; }));
})();
</script>
"""

MERMAID_SCRIPT = f"""\
<script type="module">
import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.esm.min.mjs";
const dark = matchMedia("(prefers-color-scheme: dark)").matches;
mermaid.initialize({{ startOnLoad: false, theme: dark ? "dark" : "default" }});
await mermaid.run({{ querySelector: "pre.mermaid" }});
if (document.querySelector("pre.mermaid-elk")) {{
  const {{ default: mermaidElk }} = await import("https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_ELK_VERSION}/dist/mermaid.esm.min.mjs");
  const {{ default: elkLayouts }} = await import("https://cdn.jsdelivr.net/npm/@mermaid-js/layout-elk@{LAYOUT_ELK_VERSION}/dist/mermaid-layout-elk.esm.min.mjs");
  mermaidElk.registerLayoutLoaders(elkLayouts);
  mermaidElk.initialize({{ startOnLoad: false, theme: dark ? "dark" : "default" }});
  await mermaidElk.run({{ querySelector: "pre.mermaid-elk" }});
}}
</script>
"""


def github_slug(value: str, separator: str = "-") -> str:
    """Anchor as GitHub derives it: lower case, punctuation removed, each space a hyphen."""
    value = re.sub(r"<[^>]+>", "", value)  # heading text may contain inline HTML
    value = html.unescape(value).strip().lower()
    value = re.sub(r"[^\w\s-]", "", value)
    return re.sub(r"\s", separator, value)


def split_frontmatter(text: str) -> tuple[dict, str]:
    match = FRONTMATTER.match(text)
    if not match:
        return {}, text
    meta: dict = {}
    if yaml is not None:
        try:
            loaded = yaml.safe_load(match.group(1))
            if isinstance(loaded, dict):
                meta = loaded
        except yaml.YAMLError:
            meta = {}
    return meta, text[match.end():]


def strip_emoji(text: str) -> str:
    """Remove pictographs, and the spaces that separated them from the text before."""
    return EMOJI_WITH_SPACE.sub("", text)


def _omit_key(value: str) -> str:
    return re.sub(r"[\s.:]+$", "", value).strip().casefold()


def omit_sections(text: str, names: list[str]) -> str:
    """Leave out sections and lead paragraphs whose heading is one of `names`.

    A heading section runs up to the next heading of the same or a higher level.
    A lead paragraph starts with a bold lead such as `**Name.**` and runs up to
    the next blank line. Matching ignores case and a closing full stop or colon.
    """
    keys = {_omit_key(name) for name in names}
    if not keys:
        return text
    out: list[str] = []
    in_fence = False
    skip_level = 0  # > 0 while a heading section is being left out
    skip_paragraph = False
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            skip_paragraph = False
            if skip_level and level <= skip_level:
                skip_level = 0
            if not skip_level and _omit_key(heading.group(2)) in keys:
                skip_level = level
        elif not in_fence and not skip_level and not skip_paragraph:
            lead = BOLD_LEAD.match(line)
            skip_paragraph = bool(lead and _omit_key(lead.group(1)) in keys)
        if skip_paragraph and not line.strip():
            skip_paragraph = False
        if skip_level or skip_paragraph:
            continue
        out.append(line)
    return "".join(out)


def fold_sections(text: str, names: list[str]) -> str:
    """Show sections and lead paragraphs whose heading is one of `names` collapsed.

    The same sections as `omit_sections` matches, but kept: a heading section
    becomes a `<details>` with the heading text as its summary; a lead
    paragraph is wrapped whole, with the lead as summary. A folded section also
    ends at a horizontal rule or an anchor line, so that it never takes in the
    separator or the anchor of the next lemma.
    """
    keys = {_omit_key(name) for name in names}
    if not keys:
        return text

    def opening(label: str) -> str:
        return f'<details class="fold" markdown="1">\n<summary>{html.escape(label)}</summary>\n\n'

    closing = "\n</details>\n\n"
    out: list[str] = []
    in_fence = False
    fold_level = 0  # > 0 while inside a folded heading section
    in_paragraph = False
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else HEADING.match(line)
        ends_section = heading or (not in_fence and (RULE_LINE.match(line) or ANCHOR_LINE.match(line)))
        if fold_level and ends_section and (not heading or len(heading.group(1)) <= fold_level):
            out.append(closing)
            fold_level = 0
        if in_paragraph and (not line.strip() or heading):
            out.append(closing)
            in_paragraph = False
        if heading and not fold_level and _omit_key(heading.group(2)) in keys:
            fold_level = len(heading.group(1))
            out.append(opening(heading.group(2).strip()))
            continue
        if not in_fence and not fold_level and not in_paragraph:
            lead = BOLD_LEAD.match(line)
            if lead and _omit_key(lead.group(1)) in keys and (not out or not out[-1].strip()):
                in_paragraph = True
                out.append(opening(re.sub(r"[\s.:]+$", "", lead.group(1))))
        out.append(line)
    if fold_level or in_paragraph:
        out.append(closing)
    return "".join(out)


def widen_list_indent(text: str) -> str:
    """Double the indentation inside lists, so two-space nesting becomes four-space nesting.

    A list item that directly follows a line of text gets a blank line before it;
    otherwise Python-Markdown reads the list as part of that paragraph.
    """
    out: list[str] = []
    in_fence = False
    in_list = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        if not line.strip():
            out.append(line)
            continue
        indent = len(line) - len(line.lstrip(" "))
        if LIST_ITEM.match(line):
            previous = out[-1] if out else ""
            if not in_list and not indent and previous.strip() and not previous.lstrip().startswith(("|", "<", ">")):
                out.append("")
            in_list = True
        elif indent == 0:
            in_list = False
        if in_list and indent:
            line = " " * indent + line
        out.append(line)
    return "\n".join(out) + "\n"


def quote_definitions(content: str) -> str:
    """Set the body of every `### Definition` section as a quotation."""
    def wrap(match: re.Match) -> str:
        body = match.group(2).strip()
        if not body:
            return match.group(0)
        return f'{match.group(1)}<blockquote class="definition">\n{body}\n</blockquote>\n'
    return DEFINITION.sub(wrap, content)


def element_keys(meta: dict, source: Path) -> dict[str, str]:
    """Element id -> Element key for the Canon a register page names in `canon`.

    The keys come from the Canon's Semantic Graph, which issues them: the graph
    scripts/compile_semantic_graph.py writes for the authoritative register. A
    page without `canon`, or without that graph, has no keys.
    """
    canon = meta.get("canon")
    if not canon:
        return {}
    try:
        from compile_semantic_graph import derive_output_path
        path = derive_output_path(source, canon)
    except (ImportError, SystemExit, Exception):  # noqa: BLE001 - a page renders without keys
        return {}
    if not path.is_file():
        return {}
    graph = json.loads(path.read_text(encoding="utf-8"))
    return {e["id"]: e["key"] for e in graph.get("elements", []) if e.get("key")}


def show_element_keys(text: str, keys: dict[str, str], source: Path) -> str:
    """Show the Element-key of every Element and Position Element of a register.

    An `**Element-key:**` line the register writes after a declaration block
    joins that block, so that it is set with the Element id; where the register
    writes none, the key from the Canon's Semantic Graph is added. A Position Element
    gets its key on a line of its own under its definition. The Markdown source
    is not changed.
    """
    if not keys:
        return text
    lines = text.split("\n")
    out: list[str] = []
    in_fence = in_positions = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if FENCE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else HEADING.match(line)
        if heading:
            in_positions = heading.group(1) == "###" and heading.group(2).strip() == "Positions"
        element = None if in_fence else ELEMENT_ID_LINE.match(line)
        if element and i >= 2 and not lines[i - 1].strip() and lines[i - 2].startswith("## "):
            while i < len(lines) and lines[i].strip():
                out.append(lines[i])
                i += 1
            authored = None
            if i + 1 < len(lines) and UUID_LINE.match(lines[i + 1]):
                authored = UUID_LINE.match(lines[i + 1]).group(1)
                i += 2
            key = keys.get(element.group(1))
            if authored and key and authored != key:
                print(f"waarschuwing: {source}: Element-key van `{element.group(1)}` wijkt af van de "
                      f"Semantic Graph ({authored} / {key}); de registerwaarde wordt getoond", file=sys.stderr)
            if authored or key:
                out.append(f"**Element-key:** `{authored or key}`")
            continue
        position = POSITION_LINE.match(line) if in_positions and not in_fence else None
        if position and position.group("id") in keys:
            line += f' <span class="element-key">Element-key: <code>{keys[position.group("id")]}</code></span>'
        out.append(line)
        i += 1
    return "\n".join(out)


def mark_meta_lines(content: str) -> str:
    """Put each line of a paragraph of `**Label:** value` lines on its own line."""
    def wrap(match: re.Match) -> str:
        lines = match.group(1).split("\n")
        if len(lines) < 2 or not all(line.startswith("<strong>") for line in lines):
            return match.group(0)
        return '<p class="meta">' + "<br>\n".join(lines) + "</p>"
    return META_PARAGRAPH.sub(wrap, content)


def collapse_sections(content: str) -> tuple[str, bool]:
    """Wrap every `<h1>` and `<h2>` section after the title in a `<details>` element.

    The title is a first `<h1>` with no heading before it; it stays outside. An
    anchor paragraph (`<a id>`) directly before a heading moves onto its
    `<details>`, so links to the anchor still land on the section. Returns the
    content and whether any section was made collapsible.
    """
    starts = [m.start() for m in SECTION_HEADING.finditer(content)]
    if not starts:
        return content, False
    pieces = [content[:starts[0]]] + [content[a:b] for a, b in zip(starts, starts[1:] + [len(content)])]
    if pieces[1].startswith("<h1") and not re.search(r"<h[1-6]\b", pieces[0]):
        pieces[0] += pieces.pop(1)
    if len(pieces) == 1:
        return content, False
    # Nesting rank: a `{: .group }` h2 sits between h1 (rank 2) and h2 (rank 4).
    levels = [3 if GROUP_HEADING.match(piece) else 2 * int(piece[2]) for piece in pieces[1:]]
    top = min(levels)

    out: list[str] = []
    stack: list[int] = []
    anchor = None
    for index, piece in enumerate(pieces):
        if index:
            level = levels[index - 1]
            while stack and stack[-1] >= level:
                out.append("</details>\n")
                stack.pop()
            heading_end = piece.index("</h") + 5
            id_attr = f' id="{html.escape(anchor)}"' if anchor else ""
            open_attr = " open" if level in (top, 3) else ""
            css_level = "group" if level == 3 else str(level // 2)
            out.append(
                f'<details class="section level-{css_level}"{id_attr}{open_attr}>\n'
                f"<summary>{piece[:heading_end]}</summary>"
            )
            stack.append(level)
            piece = piece[heading_end:]
        anchor = None
        if index + 1 < len(pieces):
            match = ANCHOR_PARAGRAPH.search(piece)
            if match:
                anchor, piece = match.group(1), piece[:match.start()]
            piece = TRAILING_RULE.sub("\n", piece)
        out.append(piece)
    out.extend("</details>\n" for _ in stack)
    return "".join(out), True


def page_title(meta: dict, body: str, source: Path) -> str:
    for key in ("name", "title"):
        if meta.get(key):
            return str(meta[key])
    match = H1.search(body)
    if match:
        return re.sub(r"[*_`]", "", match.group(1))
    return source.stem


DERIVED_HEADER_SUFFIX = ".register.md"


def source_link(source: Path, target: Path) -> str:
    # relpath raises on Windows when source and target are on different drives.
    try:
        return os.path.relpath(source, target.parent).replace(os.sep, "/")
    except ValueError:
        return source.name


def derived_notice(source: Path, target: Path, omit: list[str], fold: list[str] | None = None) -> str:
    """Visible notice that names the Markdown source as the authoritative form."""
    if not source.name.endswith(DERIVED_HEADER_SUFFIX):
        return ""
    href = html.escape(source_link(source, target))
    omitted = ""
    if omit:
        names = ", ".join(f"<em>{html.escape(name)}</em>" for name in omit)
        omitted = f" Deze pagina laat weg wat in de bron staat onder: {names}."
    folded = ""
    if fold:
        names = ", ".join(f"<em>{html.escape(name)}</em>" for name in fold)
        folded = f" Ingeklapt weergegeven, en met een klik te openen: {names}."
    return (
        '<p class="derived-notice"><strong>Afgeleid bestand.</strong> '
        f'De leidende bron is <a href="{href}"><code>{html.escape(source.name)}</code></a>. '
        "Wijzig deze pagina niet met de hand; wijzig de bron en genereer de pagina opnieuw "
        f"met <code>scripts/markdown_to_html.py</code>.{omitted}{folded}</p>\n"
    )


# Favicon of a register page: the green square of the doctrine pages, with an R.
REGISTER_FAVICON = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='6' fill='%23009432'/%3E"
    "%3Ctext x='16' y='23.5' font-family='Arial,Helvetica,sans-serif' font-size='22' "
    "font-weight='700' text-anchor='middle' fill='%23fff'%3ER%3C/text%3E%3C/svg%3E"
)


def favicon_link(source: Path) -> str:
    """Icon link for a register page (`*.register.md`); every other source gets none."""
    if not source.name.endswith(DERIVED_HEADER_SUFFIX):
        return ""
    return f'<link rel="icon" href="{REGISTER_FAVICON}">\n'


def derived_header(source: Path, target: Path, omit: list[str], fold: list[str] | None = None) -> str:
    """Frontmatter block that declares the page as derived from its Markdown source.

    For now only registers (`*.register.md`) get it; every other source gets none.
    """
    if not source.name.endswith(DERIVED_HEADER_SUFFIX):
        return ""
    quoted = json.dumps(source_link(source, target), ensure_ascii=False).replace("</", "<\\/")
    omitted = ""
    if omit:
        omitted = "omitted-sections:\n" + "".join(
            f"  - {json.dumps(name, ensure_ascii=False)}\n" for name in omit
        )
    if fold:
        omitted += "folded-sections:\n" + "".join(
            f"  - {json.dumps(name, ensure_ascii=False)}\n" for name in fold
        )
    return (
        '<script type="application/yaml" id="frontmatter">\n'
        "type: derived-representation\n"
        f"derived-from: {quoted}\n"
        f"authoritative-form: {quoted}\n"
        "generated-by: scripts/markdown_to_html.py\n"
        f"{omitted}"
        "note: >\n"
        "  Dit bestand is een afgeleid artefact. De Markdown-bron is gezaghebbend; wijzig deze\n"
        "  pagina niet met de hand, maar de bron, en genereer de pagina opnieuw.\n"
        "</script>\n"
    )


def convert(source: Path, target: Path, omit: list[str] | None = None, fold: list[str] | None = None) -> None:
    omit = omit or []
    fold = fold or []
    meta, body = split_frontmatter(source.read_text(encoding="utf-8"))
    md = markdown.Markdown(
        extensions=["extra", "sane_lists", "toc"],
        extension_configs={"toc": {"slugify": github_slug}},
        output_format="html",
    )
    body = show_element_keys(strip_emoji(body), element_keys(meta, source), source)
    content = md.convert(widen_list_indent(fold_sections(omit_sections(body, omit), fold)))
    content = mark_meta_lines(quote_definitions(content))
    content, collapsible = collapse_sections(content)
    content, mermaid_count = MERMAID.subn(
        lambda m: '<pre class="{}">{}</pre>'.format(
            "mermaid-elk" if ELK_LAYOUT.search(m.group(1)) else "mermaid", m.group(1)
        ),
        content,
    )
    lang = str(meta.get("lang") or meta.get("language") or "nl")
    page = (
        "<!doctype html>\n"
        f'<html lang="{html.escape(lang)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"{derived_header(source, target, omit, fold)}"
        f"<title>{html.escape(strip_emoji(page_title(meta, body, source)))}</title>\n"
        f"{favicon_link(source)}"
        f"<style>\n{CSS}\n</style>\n"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        f"{derived_notice(source, target, omit, fold)}"
        f"{SECTION_TOOLBAR if collapsible else ''}"
        f"{content}\n"
        "</main>\n"
        f"{SECTION_SCRIPT if collapsible else ''}"
        f"{MERMAID_SCRIPT if mermaid_count else ''}"
        "</body>\n"
        "</html>\n"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8", newline="\n")


def plan(source: Path, output: Path | None) -> list[tuple[Path, Path]]:
    if source.is_dir():
        files = sorted(source.glob("*.md"))
        if not files:
            raise SystemExit(f"Geen Markdown-bestanden in {source}")
        out_dir = output or source
        if out_dir.suffix.lower() == ".html":
            raise SystemExit("--output moet een map zijn als --input een map is")
        return [(f, out_dir / f"{f.stem}.html") for f in files]
    if source.suffix.lower() != ".md":
        raise SystemExit(f"Geen Markdown-bestand: {source}")
    if output is None:
        return [(source, source.with_suffix(".html"))]
    if output.suffix.lower() == ".html":
        return [(source, output)]
    return [(source, output / f"{source.stem}.html")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--input", required=True, type=Path, help="Markdown-bestand of map met Markdown-bestanden")
    parser.add_argument("--output", type=Path, help="HTML-bestand of doelmap (standaard: naast de bron)")
    parser.add_argument(
        "--omit",
        action="append",
        default=[],
        metavar="KOP",
        help="laat de sectie of vetgedrukte aanloopalinea met deze kop weg (herhaalbaar)",
    )
    parser.add_argument(
        "--fold",
        action="append",
        default=[],
        metavar="KOP",
        help="toon de sectie of vetgedrukte aanloopalinea met deze kop ingeklapt (herhaalbaar)",
    )
    args = parser.parse_args(argv)

    if not args.input.exists():
        print(f"Bestaat niet: {args.input}", file=sys.stderr)
        return 1
    for source, target in plan(args.input, args.output):
        convert(source, target, args.omit, args.fold)
        print(f"{source} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
