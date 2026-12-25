#!/usr/bin/env python3
"""
genereer_agentregister.py — bouwt het agentregister deterministisch uit .claude/agents/*.md.

Doel: Genereert de secties 1 tot en met 6 van het agentregister uit de agentdefinities. Doel, inzet, meegeven, mandaat, overdracht en Bash-lijst staan er letterlijk in; tools, model, aangeroepen scripts en templatenaleving zijn mechanisch bepaald. Oordelen (overlap, handmatige bevindingen) staan in een gemarkeerd blok in sectie 6 dat bij hergeneratie ongewijzigd blijft.
Herkomst: script-schrijver, 2026-12-25; opdracht om het agentregister deterministisch uit de definities te genereren.
Soort: CLI
Aanroep: python scripts/genereer_agentregister.py [--check] [--output PAD] [--register PAD] [--date JJJJ-MM-DD] [--root MAP] [--template PAD|none]
Invoer: .claude/agents/*.md; het bestaande register van --register (standaard docs/registers/agents.register.html), waaruit het style-blok, name, created, last-modified en het handmatige blok komen (zonder markeringen wordt de hele inhoud van sectie 6 het handmatige blok); zonder register het style-blok van docs/registers/scripts.register.html; verder templates/claude-agent.template.md, scripts/, README.md, CLAUDE.md en docs/ (buiten docs/registers/) via registers_feiten.py.
Uitvoer: het register als zelfstandig HTML-bestand (UTF-8, LF) in --output (standaard het pad van --register), met vaste sortering en zonder tijdstempel. last-modified blijft gelijk, tenzij --date is opgegeven en de inhoud verandert. Met --check alleen een melding op stdout. Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het bestand ontbreekt of verouderd is, 2 bij een gebruiksfout.
Afhankelijkheden: Python 3.11+, PyYAML, scripts/registers_feiten.py (import)
Wijzigt: het bestand van --output (standaard docs/registers/agents.register.html); met --check niets
Levenscyclus: herbruikbaar
Aanroeppunten: scripts/hooks/pre-push

Handmatig blok: alles tussen de regels "<!-- handmatig:begin ... -->" en "<!-- handmatig:einde -->"
in sectie 6. Het komt altijd uit --register, niet uit een ander --output-bestand.
"""

from __future__ import annotations

import argparse
import datetime
import html
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # de import hieronder mag geen __pycache__ schrijven

import registers_feiten as rf  # noqa: E402

SELF = "scripts/genereer_agentregister.py"
BEGIN = ("<!-- handmatig:begin (oordelen en handmatige bevindingen; "
         "deze inhoud blijft bij hergeneratie ongewijzigd) -->")
END = "<!-- handmatig:einde -->"
BEGIN_RE = re.compile(r"^<!-- handmatig:begin\b.*-->[ \t]*$", re.M)
END_RE = re.compile(r"^<!-- handmatig:einde -->[ \t]*$", re.M)
EMPTY_MANUAL = "<p>Geen handmatige bevindingen.</p>"
SENTENCE = re.compile(r"(?<=[.?!])\s+(?=[A-Z`\"])")
HANDOFF = re.compile(r"(?i)\bover aan\b|\blaat\b.*\bover\b|\bover te laten\b|\boverla(?:at|ten)\b|\bhoort bij\b|\baan de gebruiker\b")
SHELL_LANGS = {"", "bash", "sh", "shell", "powershell", "pwsh", "console", "bat", "cmd"}
SECTIONS = [("overzicht", "1. Overzicht"), ("inzet", "2. Inzet"), ("mandaat", "3. Mandaat"),
            ("overdracht", "4. Scripts en overdracht"), ("template", "5. Templatenaleving"),
            ("bevindingen", "6. Bevindingen")]


# ---------------------------------------------------------------- Markdown naar HTML

def esc(text: str) -> str:
    # url( en @import worden ontweken: de registercontrole leest elke regel als tekst
    return html.escape(text, quote=False).replace("url(", "url&#40;").replace("@import", "&#64;import")


def inline(text: str) -> str:
    """Letterlijke tekst met `code` en **vet**; een Markdown-link houdt alleen zijn tekst."""
    parts = re.split(r"(`[^`]*`)", text)
    out = []
    for part in parts:
        if len(part) > 1 and part.startswith("`") and part.endswith("`"):
            out.append(f"<code>{esc(part[1:-1])}</code>")
        else:
            part = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", part)
            out.append(re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc(part)))
    return "".join(out)


def blocks(lines: list[str], first: int, last: int) -> list[tuple[str, int, str]]:
    """(soort, beginregel, tekst) per opsommingsregel ('li') of alinea ('p') in het regelbereik (1-gebaseerd)."""
    out: list[list[Any]] = []
    open_block = False
    for n in range(first, last + 1):
        line = lines[n - 1]
        s = line.strip()
        if not s or rf.FENCE.match(line):
            open_block = False
            continue
        item = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)$", line)
        if item:
            out.append(["li", n, item.group(1).strip()])
        elif s.startswith(("|", "#")):
            out.append(["p", n, s])
        elif open_block:
            out[-1][2] += " " + s
        else:
            out.append(["p", n, s])
        open_block = True
    return [(k, n, t) for k, n, t in out]


def render_blocks(items: list[tuple[str, int, str]]) -> str:
    out, in_list = [], False
    for kind, _, text in items:
        if (kind == "li") != in_list:
            out.append("<ul>" if kind == "li" else "</ul>")
            in_list = kind == "li"
        out.append(f"<{kind}>{inline(text)}</{kind}>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


# ---------------------------------------------------------------- gegevens per agent

def split_description(description: str, name: str) -> tuple[str, str, str]:
    """(doel, inzet, meegeven): hele zinnen uit description, in de oorspronkelijke woorden."""
    sentences = [s for s in SENTENCE.split(description) if s]
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if sentences and norm(sentences[0]) == norm(name):
        sentences = sentences[1:]
    parts: list[list[str]] = [[], [], []]
    cur = 0
    for s in sentences:
        if re.match(r"Geef\b.*\bmee\b", s):
            cur = 2
        elif cur == 0 and s.startswith("Gebruik"):
            cur = 1
        parts[cur].append(s)
    return " ".join(parts[0]), " ".join(parts[1]), " ".join(parts[2])


def script_calls(lines: list[str], w0: int, w1: int) -> dict[str, list[int]]:
    """Scripts die in de sectie Werkwijze als opdracht (interpreter + pad) staan, met regelnummers."""
    found: dict[str, set[int]] = {}
    lang: str | None = None
    for n, line in enumerate(lines, 1):
        fence = rf.FENCE.match(line)
        if fence:
            lang = None if lang is not None else line.strip()[len(fence.group(1)):].strip().lower()
            continue
        if not w0 or not (w0 <= n <= w1) or (lang is not None and lang not in SHELL_LANGS):
            continue
        flat = re.sub(r"<[^<>`]+>/", "", line)  # <Tooling workspace>/scripts/x.py -> scripts/x.py
        for m in rf.PATH_TOKEN.finditer(flat):
            if rf.tail_is_call(flat[:m.start()], True):
                found.setdefault(m.group(1).replace("\\", "/"), set()).add(n)
    return {k: sorted(v) for k, v in sorted(found.items())}


def collect(tree: rf.Tree, template: str | None, excluded: set[str]) -> dict[str, Any]:
    report = rf.agents_report(tree, None, template)
    names = report["alle_agentnamen"]
    agents = []
    for info in report["agents"]:
        path = info["pad"]
        lines = tree.lines(path)
        fence = rf.fence_flags(lines)
        meta, fm_end = rf.split_frontmatter(lines)
        name = info["naam"] or Path(path).stem

        def section(title: str) -> tuple[int, int]:
            return rf.section_range(lines, fence, title)

        def key_line(key: str) -> int:
            return next((i + 1 for i in range(1, max(fm_end, 1)) if re.match(rf"^{key}\s*:", lines[i])), 1)

        r0, r1 = section("Rol en resultaat")
        m0, m1 = section("Mandaat")
        w0, w1 = section("Werkwijze")
        result = next((b for b in blocks(lines, r0 + 1, r1) if b[0] == "p"), None) if r0 else None
        mandate = blocks(lines, m0 + 1, m1) if m0 else []
        bash: list[tuple[str, int, str]] = []
        if info["bash_lijst_regel"]:
            for block in blocks(lines, info["bash_lijst_regel"] + 1, w1):
                if block[0] != "li" or re.match(r"^\s*\d+\.", lines[block[1] - 1]):
                    break
                bash.append(block)
        handoff = [(n, s) for _, n, text in mandate for s in SENTENCE.split(text) if HANDOFF.search(s)]
        others = [o for o in names if o != name
                  and any(re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", t) for _, _, t in mandate)]
        purpose, use, give = split_description(info["description"], name)
        agents.append({
            **info, "naam": name, "doel": purpose, "inzet": use, "meegeven": give,
            "resultaat": result, "mandaat": mandate, "mandaat_bereik": (m0, m1), "bash": bash,
            "overdracht": handoff, "genoemde_agents": others, "scripts": script_calls(lines, w0, w1),
            "regel": {k: key_line(k) for k in ("name", "description", "tools", "model")},
        })
    refs = [x for x in report["verwijzingen_naar_onbekende_agents"]
            if x["telt_als_afwijking"] and x["pad"] not in excluded and not x["pad"].startswith("docs/registers/")]
    return {"agents": sorted(agents, key=lambda a: (a["naam"], a["pad"])), "refs": refs,
            "template": template, "scripts": tree.scripts()}


# ---------------------------------------------------------------- render

def code(text: str) -> str:
    return f"<code>{esc(text)}</code>"


def ref(path: str, *numbers: int) -> str:
    return ", ".join([code(f"{path}:{numbers[0]}")] + [code(f":{n}") for n in numbers[1:]])


def tag(text: str, warn: bool = False) -> str:
    return f'<span class="tag{" warn" if warn else ""}">{text}</span>'


def table(heads: list[str], rows: list[list[str]]) -> list[str]:
    out = ['<div class="table-wrap"><table>', "<thead><tr>" + "".join(f"<th>{h}</th>" for h in heads) + "</tr></thead>",
           "<tbody>"]
    out += ["<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows]
    out.append("</tbody></table></div>")
    return out


def name_cell(a: dict[str, Any], warn: bool = False) -> str:
    return code(a["naam"]) + (" " + tag("let op", True) if warn else "")


def quoted(text: str, where: str) -> str:
    return f"<p>{inline(text)} ({where})</p>" if text else f"<p>Niet in {code('description')} vermeld.</p>"


def render_overview(data: dict[str, Any]) -> list[str]:
    rows = []
    for a in data["agents"]:
        p = a["pad"]
        goal = quoted(a["doel"], ref(p, a["regel"]["description"]))
        if a["resultaat"]:
            goal += f"<p>{inline(a['resultaat'][2])} ({ref(p, a['resultaat'][1])})</p>"
        else:
            goal += f"<p>Geen alinea onder {code('Rol en resultaat')}.</p>"
        tools = code(", ".join(a["tools"]) or "geen") + f" ({ref(p, a['regel']['tools'])})"
        if {"Write", "Edit"} & set(a["tools"]):
            tools += " " + tag("schrijft")
        if "Bash" in a["tools"]:
            tools += " " + tag("Bash")
        model = f"{code(a['model'])} ({ref(p, a['regel']['model'])})" if a["model"] else "niet opgegeven"
        rows.append([name_cell(a, bool(a["template_afwijkingen"] or a["ontbreekt_in"])),
                     f"{ref(p, a['regel']['name'])}; agentpagina {code('agents/' + Path(p).stem + '.md')}",
                     goal, tools, model])
    return table(["Agent", "Bestand en agentpagina", "Doel en resultaat", "Tools", "Model"], rows)


def render_use(data: dict[str, Any]) -> list[str]:
    rows = [[name_cell(a), quoted(a["inzet"], ref(a["pad"], a["regel"]["description"])),
             quoted(a["meegeven"], ref(a["pad"], a["regel"]["description"]))] for a in data["agents"]]
    return table(["Agent", "Wanneer, met voorbeeldverzoeken", "Wat de aanroeper meegeeft"], rows)


def render_mandate(data: dict[str, Any]) -> list[str]:
    rows = []
    for a in data["agents"]:
        p = a["pad"]
        m0, m1 = a["mandaat_bereik"]
        mandate = (render_blocks(a["mandaat"]) + f"<p>({code(f'{p}:{m0}-{m1}')})</p>") if m0 \
            else f"Geen kop {code('Mandaat')}."
        if "Bash" not in a["tools"]:
            bash = f"Geen: geen {code('Bash')} in {code('tools')} ({ref(p, a['regel']['tools'])})."
        elif a["bash"]:
            bash = render_blocks(a["bash"]) + f"<p>({ref(p, a['bash_lijst_regel'])})</p>"
        else:
            bash = f"{code('Bash')} in {code('tools')}, maar geen lijst met toegestane opdrachten gevonden."
        writes = " " + tag("schrijft") if {"Write", "Edit"} & set(a["tools"]) else ""
        rows.append([code(a["naam"]) + writes, mandate, bash])
    return table(["Agent", "Mandaat", f"Toegestane {code('Bash')}-opdrachten"], rows)


def render_handoff(data: dict[str, Any]) -> list[str]:
    rows = []
    for a in data["agents"]:
        p = a["pad"]
        calls = []
        for script, numbers in a["scripts"].items():
            outside = "" if script in data["scripts"] else f" (niet in {code('scripts/')} van deze repository)"
            calls.append(f"<li>{code(script)}{outside}: {ref(p, *numbers)}</li>")
        scripts = ("<ul>" + "".join(calls) + "</ul>") if calls else "Geen opdracht met een scriptpad in de werkwijze."
        parts = "".join(f"<li>{inline(s)} ({ref(p, n)})</li>" for n, s in a["overdracht"])
        handoff = f"<ul>{parts}</ul>" if parts else f"Geen zin over overdracht gevonden in {code('Mandaat')}."
        if a["genoemde_agents"]:
            handoff += "<p>Agents genoemd in het mandaat: " + ", ".join(code(o) for o in a["genoemde_agents"]) + ".</p>"
        rows.append([name_cell(a), scripts, handoff])
    return table(["Agent", "Aangeroepen scripts", "Overdracht: werk dat hij overlaat"], rows)


def render_template(data: dict[str, Any]) -> list[str]:
    template = data["template"]
    against = code(template) if template else "geen template (plaatshouders niet gecontroleerd)"
    intro = (f"<p>Mechanisch gecontroleerd door {code('scripts/registers_feiten.py')} tegen {against}: koppen in volgorde "
             f"({', '.join(code(h) for h in rf.REQUIRED_HEADINGS)}), frontmatter, naam, Nederlandse "
             f"{code('description')} die met de rolnaam begint, de {code('Bash')}-lijst, HTML-commentaar en "
             "plaatshouders. Een melding is niet beoordeeld; een oordeel erover staat in sectie 6.</p>")
    columns = [("koppen",), ("frontmatter", "naam"), ("description",), ("bash-lijst",), ("html-commentaar",),
               ("plaatshouder",)]
    rows = []
    for a in data["agents"]:
        p = a["pad"]
        cells = [name_cell(a)]
        for points in columns:
            hits = [x for x in a["template_afwijkingen"] if x["punt"] in points]
            doubts = [x for x in a["template_onzeker"] if x["punt"] in points]
            items = [inline(x["melding"]) + (f" ({ref(p, x['regel'])})" if x["regel"] else "") for x in hits]
            items += ["Onzeker: " + inline(x["melding"]) + (f" ({ref(p, x['regel'])})" if x["regel"] else "")
                      for x in doubts]
            if points == ("bash-lijst",) and "Bash" not in a["tools"] and not items:
                cells.append("Niet van toepassing")
            else:
                cells.append("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else "Geen melding")
        n = len(a["template_afwijkingen"])
        cells.append(tag("volgt template") if not n else tag("let op", True) + f" {n} melding(en)")
        rows.append(cells)
    return [intro] + table(["Agent", "Koppen", "Frontmatter en naam", code("description"), f"{code('Bash')}-lijst",
                            "HTML-commentaar", "Plaatshouders", "Uitkomst"], rows)


def render_findings(data: dict[str, Any], manual: str) -> list[str]:
    rows = []
    missing = [f"{code(a['naam'])}: niet in {', '.join(code(f) for f in a['ontbreekt_in'])}"
               for a in data["agents"] if a["ontbreekt_in"]]
    refs = [f"{code(x['naam'])} ({ref(x['pad'], x['regel'])})" for x in data["refs"]]
    deviating = [f"{code(a['naam'])}: {len(a['template_afwijkingen'])}" for a in data["agents"]
                 if a["template_afwijkingen"]]
    for label, items in (("Agentnaam niet in README.md of docs/index.md", missing),
                         ("Verwijzingen naar agents zonder definitie (buiten docs/registers/)", refs),
                         ("Meldingen van de templatecontrole, zie sectie 5", deviating)):
        rows.append([esc(label), "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else "Geen"])
    return (["<h3>Mechanisch bepaald</h3>"] + table(["Onderwerp", "Bevinding"], rows)
            + ["<h3>Handmatig</h3>",
               "<p>Het blok hieronder is met de hand geschreven en wordt niet uit de definities afgeleid; "
               "regelnummers en aantallen erin kunnen verouderd zijn.</p>",
               BEGIN, manual, END])


def render(data: dict[str, Any], shell: dict[str, str], date: str) -> str:
    names = [a["naam"] for a in data["agents"]]
    workspace = shell["name"].removeprefix("Agentregister ").strip()
    out = [
        "<!doctype html>", '<html lang="nl">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">', "<title>Agentregister</title>",
        '<script type="application/yaml" id="frontmatter">',
        "type: working-material", f"name: {shell['name']}", "status: concept", "language: nl",
        "authoritative-form: self", f"created: {shell['created'] or date}", f"last-modified: {date}",
        "change-summary: >",
        f"  Gegenereerd door {SELF} uit {len(names)} agentdefinities: {', '.join(names)}. "
        "Het handmatige blok in sectie 6 is ongewijzigd behouden.",
        "</script>", shell["style"], "</head>", "<body>", "<main>", "<h1>Agentregister</h1>",
        f'<p class="lead">Overzicht van de {len(names)} agentdefinities in <code>.claude/agents/</code> van de '
        f"workspace <code>{esc(workspace)}</code>, stand {date}: {', '.join(code(n) for n in names)}. "
        "Dit register staat in <code>docs/registers/</code> en wordt via de MkDocs-site gepubliceerd.</p>",
        "", '<div class="note">',
        "<strong>Status.</strong> Dit is ondersteunende documentatie bij de agents in deze workspace. "
        "Het heeft geen gezag en is geen bron voor besluiten.",
        "De definities in <code>.claude/agents/</code> gelden; wijkt dit register af, dan geldt de definitie. "
        f"De secties 1 tot en met 5 zijn door <code>{SELF}</code> letterlijk of mechanisch uit de definities "
        "overgenomen, met bestand en regel als bewijs; er is geen agent uitgevoerd.",
        "</div>", "",
        "<p><strong>Legenda.</strong>",
        f"{tag('schrijft')} de agent heeft <code>Write</code> of <code>Edit</code> ·",
        f"{tag('Bash')} de agent heeft <code>Bash</code>; de toegestane opdrachten staan in sectie 3 ·",
        f"{tag('volgt template')} de definitie volgt <code>templates/claude-agent.template.md</code> op alle "
        "punten van sectie 5 ·",
        f"{tag('let op', True)} bevinding, zie sectie 6.</p>", "",
        "<p><strong>Bewijs en verwijzingen.</strong> Elk bewijs is een pad met regelnummer. Elke agent heeft in de "
        "gebouwde site een pagina <code>agents/&lt;naam&gt;.md</code>; die maakt "
        "<code>scripts/mkdocs_agent_pages.py</code> bij de build uit de definitie. Dit register verwijst daarnaar "
        "alleen met tekst. Scripts die een agent aanroept: zie ook het scriptregister, sectie 8.</p>", "",
        "<nav>", "<strong>Inhoud</strong>", "<ul>",
        *[f'<li><a href="#{i}">{t}</a></li>' for i, t in SECTIONS], "</ul>", "</nav>",
    ]
    bodies = [render_overview(data), render_use(data), render_mandate(data), render_handoff(data),
              render_template(data), render_findings(data, shell["manual"])]
    for (ident, title), body in zip(SECTIONS, bodies):
        out += ["", f'<h2 id="{ident}">{title}</h2>', *body]
    out += ["</main>", "</body>", "</html>"]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- bestaand register

def read_text(path: Path) -> str:
    return "\n".join(rf.read_lines(path))


def front_value(text: str, key: str) -> str:
    block = re.search(r'<script type="application/yaml" id="frontmatter">\n(.*?)\n</script>', text, re.S)
    m = re.search(rf"^{key}:[ \t]*(\S.*?)[ \t]*$", block.group(1), re.M) if block else None
    return m.group(1) if m else ""


def manual_block(text: str, path: Path) -> str:
    begins, ends = list(BEGIN_RE.finditer(text)), list(END_RE.finditer(text))
    if begins or ends:
        if len(begins) != 1 or len(ends) != 1 or ends[0].start() < begins[0].end():
            raise rf.UsageError(f"{path}: de markeringen van het handmatige blok zijn niet precies één paar")
        return text[begins[0].end() + 1:ends[0].start() - 1]
    # eerste keer: de hele bestaande sectie 6 blijft behouden
    m = re.search(r'<h2 id="bevindingen">.*?</h2>\n(.*?)\n</main>', text, re.S)
    if not m:
        raise rf.UsageError(f"{path}: geen handmatig blok en geen sectie 'bevindingen' om te behouden")
    return m.group(1).strip("\n")


def load_shell(root: Path, register: Path) -> dict[str, str]:
    exists = register.is_file()
    source = register if exists else root / rf.DEFAULT_SCRIPTREG
    if not source.is_file():
        raise rf.UsageError(f"geen register om de opmaak uit over te nemen: {register} en {source} ontbreken")
    text = read_text(source)
    style = re.search(r"<style>.*?</style>", text, re.S)
    if not style:
        raise rf.UsageError(f"{source}: geen <style>-blok gevonden")
    return {
        "style": style.group(0),
        "name": (front_value(text, "name") if exists else "") or f"Agentregister {root.name}",
        "created": front_value(text, "created") if exists else "",
        "date": front_value(text, "last-modified") if exists else "",
        "manual": manual_block(text, register) if exists else EMPTY_MANUAL,
    }


# ---------------------------------------------------------------- hoofdprogramma

def iso_date(value: str) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"geen datum JJJJ-MM-DD: {value}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="genereer_agentregister.py",
        description="Bouwt het agentregister deterministisch uit .claude/agents/*.md. Het handmatige blok in sectie 6 "
                    "blijft behouden. Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het verouderd is, "
                    "2 bij een gebruiksfout.")
    p.add_argument("--root", help="hoofdmap van de repository (standaard: de map boven scripts/)")
    p.add_argument("--register", default=rf.DEFAULT_AGENTREG,
                   help=f"bestaand register met opmaak en handmatig blok, relatief aan --root (standaard {rf.DEFAULT_AGENTREG})")
    p.add_argument("--output", metavar="PAD", help="doelbestand, relatief aan --root of absoluut (standaard: --register)")
    p.add_argument("--date", type=iso_date, metavar="JJJJ-MM-DD",
                   help="nieuwe last-modified; alleen toegepast als de inhoud verandert")
    p.add_argument("--check", action="store_true", help="schrijf niets; meld of het doelbestand verouderd is")
    p.add_argument("--template", default=rf.TEMPLATE, metavar="PAD",
                   help=f"agenttemplate (standaard {rf.TEMPLATE}); 'none' slaat de plaatshoudercontrole over")
    return p


def run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    tree = rf.Tree(root)
    if not tree.agents():
        raise rf.UsageError(f"geen agentdefinities in {root / '.claude' / 'agents'}")
    register = root / args.register
    target = root / args.output if args.output else register
    template = rf.resolve_template(root, args.template)
    if template is not None and not tree.exists(template):
        raise rf.UsageError(f"template bestaat niet: {template}")
    shell = load_shell(root, register)
    excluded = {p.resolve().relative_to(root).as_posix() for p in (register, target) if rf._inside(root, p)}
    data = collect(tree, template, excluded)

    current = read_text(target) + "\n" if target.is_file() else None
    if current is not None and current.endswith("\n\n"):
        current = current[:-1]
    date = (front_value(current, "last-modified") if current else "") or shell["date"] or args.date
    if not date:
        raise rf.UsageError("er is geen bestaande last-modified; geef --date")
    new = render(data, shell, date)
    if new == current:
        print(f"actueel: {target}")
        return 0
    if args.check:
        print(f"verouderd: {target}" if current is not None else f"ontbreekt: {target}")
        return 1
    if args.date:
        new = render(data, shell, args.date)
    elif current is not None or register.is_file():
        print(f"let op: last-modified blijft {date}; geef --date om de datum bij te werken", file=sys.stderr)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new)
    except OSError as e:
        raise rf.UsageError(f"kan niet schrijven: {e}") from e
    print(f"geschreven: {target} ({len(data['agents'])} agents)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    try:
        return run(args)
    except rf.UsageError as e:
        print(f"genereer_agentregister.py: fout: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
