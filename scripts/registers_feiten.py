#!/usr/bin/env python3
"""
registers_feiten.py — levert de mechanische feiten voor het bijwerken van het script- en agentregister.

Doel: Leest de werkboom en de twee registers en rapporteert deterministisch: scriptinventaris, gebruikers per script, afwijkingen tussen register en werkboom, agentinventaris met templatecontrole, en de registercontrole. Het oordeel (doel, herkomst, levenscyclus, opruimkandidaat) laat het aan register-beheerder.
Herkomst: script-schrijver, 2026-12-12; opdracht om de mechanische delen van register-beheerder deterministisch te maken. Uitgebreid 2026-12-12: de scriptinventaris is beperkt tot scripts/ (besluit van de gebruiker). Uitgebreid 2026-12-13: --template (ander of geen agenttemplate) en --agents-dir (extra agentmappen als bekende namen voor de verwijzingscontrole), zodat de agents ook in een andere repository bruikbaar zijn.
Soort: CLI
Aanroep: python scripts/registers_feiten.py {scripts,gebruikers,afwijkingen,agents,registercontrole,alles} [--root MAP] [--scriptregister PAD] [--agentregister PAD] [--template PAD|none] [--agents-dir MAP ...] [--pad SCRIPTPAD ...] [--agent NAAM ...] [--json] [--output RAPPORT.json]; --template wijst het agenttemplate aan (standaard templates/claude-agent.template.md; none slaat de templatecontrole over); --agents-dir (herhaalbaar) noemt extra mappen met agentdefinities, bijvoorbeeld de agentmap van de tooling-werkruimte, waarvan de namen gelden als bekend; registercontrole krijgt als argument de registerpaden (python scripts/registers_feiten.py registercontrole docs/registers/scripts.register.html)
Invoer: de werkboom onder --root (standaard de bovenliggende map van scripts/): de te inventariseren scripts onder scripts/ (.py .ps1 .bat .cmd .sh en hooks onder scripts/hooks/); voor het zoeken naar gebruikers ook scripts in de hoofdmap, tests/ en temp/; .claude/agents/*.md, het template (standaard templates/claude-agent.template.md, of het pad van --template), de *.md-bestanden in de mappen van --agents-dir (alleen de namen, voor de verwijzingscontrole), CLAUDE.md, constitution.md, README.md, docs/, mkdocs.yml, .gitignore, .vscode/ en .github/workflows/; de registers (standaard docs/registers/scripts.register.html en docs/registers/agents.register.html); de uitvoer van git log en git status.
Uitvoer: leesbare tekst op stdout, vast gesorteerd en zonder tijdstempels (twee runs op dezelfde werkboom geven dezelfde bytes); met --json JSON op stdout; met --output ook JSON in dat bestand. Zonder --template en --agents-dir is de uitvoer ongewijzigd; met --agents-dir staan de extra mappen en namen in de agentsectie, niet in de inventaris. Scripts buiten scripts/ staan niet in de inventaris; een registerrij ervoor wordt gemeld als "in register maar buiten het bereik (scripts/)". Afsluitcode 0 zonder afwijking, 1 bij minstens een afwijking in afwijkingen (ook die categorie), agents of registercontrole (scripts en gebruikers geven altijd 0), 2 bij een gebruiksfout.
Afhankelijkheden: Python 3.11+, PyYAML; git (alleen aangeroepen voor log en status; zonder git of commit volgt onbekend (niet gecommit))
Wijzigt: niets, behalve het bestand dat --output noemt
Levenscyclus: herbruikbaar
Aanroeppunten: geen bekend
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

# ---------------------------------------------------------------- constanten

SCRIPT_EXT = {".py", ".ps1", ".bat", ".cmd", ".sh"}
SKIP_DIRS = {".venv", ".git", "node_modules", "__pycache__"}
SKIP_PREFIXES = ("site", "temp/site")  # gegenereerde MkDocs-uitvoer
SCRIPT_ROOTS = ("scripts", "tests", "temp")  # zoekplaatsen voor gebruikers; alleen scripts/ is inventaris
INVENTORY_ROOT = "scripts"
HEADER_FIELDS = ["Doel", "Herkomst", "Soort", "Aanroep", "Invoer", "Uitvoer", "Afhankelijkheden",
                 "Wijzigt", "Levenscyclus", "Opruimen na", "Aanroeppunten", "laatst aantoonbaar uitgevoerd"]
REQUIRED_FIELDS = [f for f in HEADER_FIELDS if f not in ("Opruimen na", "laatst aantoonbaar uitgevoerd")]
NOT_COMMITTED = "onbekend (niet gecommit)"
DEFAULT_SCRIPTREG = "docs/registers/scripts.register.html"
DEFAULT_AGENTREG = "docs/registers/agents.register.html"
TEMPLATE = "templates/claude-agent.template.md"
NO_TEMPLATE = "none"  # waarde van --template: geen templatecontrole
REQUIRED_HEADINGS = ["Rol en resultaat", "Mandaat", "Invoer en bronnen", "Werkwijze", "Oplevering"]
BASH_LIST_LINE = "Toegestane opdrachten met `Bash`, en geen andere:"
TEXT_EXT = {".md", ".html", ".yml", ".yaml", ".json", ".css", ".txt", ".rst", ".toml", ".cfg", ".ini", ".code-workspace"}
MAX_TEXT = 160

INTERP_FULL = re.compile(r"(python[\d.]*|py|pwsh|powershell|bash|sh|zsh|node|call|start|source|\.|cmd)(\.exe)?", re.I)
INTERP_STRICT = re.compile(r"(python[\d.]*|py|pwsh|powershell|bash|sh|zsh|node|cmd)(\.exe)?", re.I)
OPTION_VALUES = {"bypass", "unrestricted", "remotesigned", "allsigned"}
CMD_WORDS = re.compile(r"^\s*(?:[$>]\s*)?(git|python3?|py|pwsh|powershell|bash|sh|rm|del|rmdir|mkdir|cp|mv|curl|wget|pip|npm|npx|docker|make|cd|mkdocs)\s")
DESTRUCTIVE = re.compile(r"git\s+push\b.*(--force\b|\s-f\b)|git\s+branch\s+-D\b|git\s+reset\s+--hard|git\s+clean\b|git\s+checkout\s+--orphan|\brm\s+-\w*r|Remove-Item|\bdel\s+/")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")

DUTCH = set("de het een en van voor met die dat niet geen naar bij zijn wordt worden je als om ook dit deze uit aan zonder alleen welke wat hoe".split())
ENGLISH = set("the and for with that this not to are when which use you your from or".split())


# ---------------------------------------------------------------- hulpfuncties

class UsageError(Exception):
    """Gebruiksfout (afsluitcode 2)."""


def rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def read_lines(path: Path) -> list[str]:
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace").lstrip("﻿")
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def clip(s: str) -> str:
    s = s.strip()
    return s if len(s) <= MAX_TEXT else s[: MAX_TEXT - 3] + "..."


def fence_flags(lines: list[str]) -> list[bool]:
    """True voor regels binnen (en op de rand van) een fenced codeblok."""
    flags, fence = [], None
    for line in lines:
        m = FENCE.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
                flags.append(True)
            else:
                flags.append(False)
        else:
            flags.append(True)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip().strip(fence[0]):
                fence = None
    return flags


class Git:
    """Alleen-lezen Git-aanroepen; bij een fout of geen commit volgt onbekend."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._cache: dict[str, str] = {}
        self._rev: str | None = None
        self._renames: dict[str, str] | None = None

    def _run(self, *args: str) -> tuple[int, str]:
        try:
            r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError):
            return 1, ""
        return r.returncode, r.stdout

    def revision(self) -> str:
        if self._rev is None:
            code, out = self._run("log", "-1", "--format=%h")
            self._rev = out.strip() if code == 0 and out.strip() else "geen commit"
        return self._rev

    def last_change(self, path: str) -> str:
        if path not in self._cache:
            code, out = self._run("log", "-1", "--format=%h %cs", "--", path)
            self._cache[path] = out.strip() if code == 0 and out.strip() else NOT_COMMITTED
        return self._cache[path]

    def renames(self) -> dict[str, str]:
        """Oud pad -> nieuw pad uit git status --short (gestagede hernoemingen)."""
        if self._renames is None:
            self._renames = {}
            code, out = self._run("status", "--short")
            if code == 0:
                for line in out.splitlines():
                    if line[:1] == "R" or line[1:2] == "R":
                        m = re.match(r'^..\s+"?(.+?)"?\s+->\s+"?(.+?)"?$', line)
                        if m:
                            self._renames[m.group(1)] = m.group(2)
        return self._renames


# ---------------------------------------------------------------- werkboom

class Tree:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.git = Git(root)
        self._scripts: list[str] | None = None
        self._all_scripts: list[str] | None = None
        self._cache: dict[str, list[str]] = {}

    def lines(self, relpath: str) -> list[str]:
        if relpath not in self._cache:
            self._cache[relpath] = read_lines(self.root / relpath)
        return self._cache[relpath]

    def exists(self, relpath: str) -> bool:
        return (self.root / relpath).is_file()

    def _skip(self, relpath: str) -> bool:
        return any(relpath == p or relpath.startswith(p + "/") for p in SKIP_PREFIXES)

    def walk(self, top: str) -> list[str]:
        """Alle bestanden onder top (recursief), vast gesorteerd, zonder uitgesloten mappen."""
        base = self.root / top
        out: list[str] = []
        if not base.is_dir():
            return out
        stack = [base]
        while stack:
            d = stack.pop()
            for child in sorted(d.iterdir(), key=lambda p: p.name):
                r = rel(self.root, child)
                if child.is_dir():
                    if child.name in SKIP_DIRS or self._skip(r):
                        continue
                    stack.append(child)
                elif child.is_file():
                    out.append(r)
        return sorted(out)

    @staticmethod
    def _is_script(r: str) -> bool:
        p = Path(r)
        is_hook = p.parts[:2] == ("scripts", "hooks") and p.suffix.lower() not in (".md", ".json", ".yml")
        return p.suffix.lower() in SCRIPT_EXT or is_hook

    def scripts(self) -> list[str]:
        """De scriptinventaris: alleen scripts onder scripts/ (en hooks onder scripts/hooks/)."""
        if self._scripts is None:
            self._scripts = sorted({r for r in self.walk(INVENTORY_ROOT) if self._is_script(r)})
        return self._scripts

    def all_scripts(self) -> list[str]:
        """Scripts in de hoofdmap, scripts/, tests/ en temp/: de plaatsen waar naar gebruikers wordt gezocht."""
        if self._all_scripts is None:
            found: list[str] = list(self.scripts())
            for child in sorted(self.root.iterdir(), key=lambda p: p.name):
                if child.is_file() and child.suffix.lower() in SCRIPT_EXT:
                    found.append(child.name)
            for top in SCRIPT_ROOTS:
                found += [r for r in self.walk(top) if self._is_script(r)]
            self._all_scripts = sorted(set(found))
        return self._all_scripts

    def markdown_with_commands(self) -> list[dict[str, Any]]:
        out = []
        for r in self.walk("scripts"):
            if not r.endswith(".md") or r.endswith(".meta.md"):
                continue
            cmds, destr = [], []
            for n, line in enumerate(self.lines(r), 1):
                if CMD_WORDS.match(line):
                    cmds.append({"regel": n, "tekst": clip(line)})
                    if DESTRUCTIVE.search(line):
                        destr.append({"regel": n, "tekst": clip(line)})
            if cmds:
                out.append({"pad": r, "opdrachtregels": cmds, "destructief": destr})
        return out

    def agents(self) -> list[str]:
        d = self.root / ".claude" / "agents"
        return sorted(rel(self.root, p) for p in d.glob("*.md")) if d.is_dir() else []


# ---------------------------------------------------------------- scriptheaders

def py_docstring(lines: list[str]) -> str | None:
    try:
        return ast.get_docstring(ast.parse("\n".join(lines)), clean=False)
    except (SyntaxError, ValueError):
        return None


def header_text(tree: Tree, path: str) -> tuple[str, str]:
    """(tekst, bron) van de metadataheader."""
    lines = tree.lines(path)
    if path.endswith(".py"):
        doc = py_docstring(lines)
        if doc is not None:
            return doc, "docstring"
    head = lines[:120]
    cleaned = []
    for line in head:
        s = re.sub(r"^\s*(?:REM\b|::|#|//|\*|<#|#>)\s?", "", line, flags=re.I)
        cleaned.append(s.rstrip())
    return "\n".join(cleaned), "commentaar"


def parse_fields(text: str) -> tuple[str, dict[str, str]]:
    names = sorted(HEADER_FIELDS, key=len, reverse=True)
    pat = re.compile(r"^\s*(" + "|".join(re.escape(n) for n in names) + r"):[ \t]*(.*)$")
    title, fields, cur = "", {}, None
    for line in text.split("\n"):
        m = pat.match(line)
        if m:
            cur = m.group(1)
            if cur not in fields:
                fields[cur] = m.group(2).strip()
            else:
                cur = None
        elif cur and line.strip() and line.startswith((" ", "\t")):
            fields[cur] += " " + line.strip()
        else:
            if not title and re.match(r"^\S+\s+[—-]\s+\S", line):
                title = line.strip()
            cur = None
    return title, fields


def script_header(tree: Tree, path: str) -> dict[str, Any]:
    text, source = header_text(tree, path)
    title, fields = parse_fields(text)
    for meta in (path + ".meta.md", str(Path(path).with_suffix("")).replace("\\", "/") + ".meta.md"):
        if tree.exists(meta):
            _, mf = parse_fields("\n".join(tree.lines(meta)))
            for k, v in mf.items():
                fields.setdefault(k, v)
            source += " + " + meta
            break
    soort = fields.get("Soort", "")
    required = list(REQUIRED_FIELDS)
    if "tijdelijk" in fields.get("Levenscyclus", "").lower() or path.startswith("temp/"):
        required.append("Opruimen na")
    return {
        "titel": title,
        "velden": {k: fields[k] for k in HEADER_FIELDS if k in fields},
        "bron": source,
        "ontbrekende_velden": [f for f in required if f not in fields],
        "soort_in_header": soort,
    }


# ---------------------------------------------------------------- register lezen

class RegisterRows(HTMLParser):
    """Eerste cel (alleen <code>) van elke tabelrij, per sectienummer uit de <h2>."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section: int | None = None
        self.rows: list[dict[str, Any]] = []
        self._h2 = False
        self._h2_text = ""
        self._td = 0
        self._in_tr = False
        self._code = False
        self._buf = ""

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "h2":
            self._h2, self._h2_text = True, ""
        elif tag == "tr":
            self._in_tr, self._td = True, 0
        elif tag == "td" and self._in_tr:
            self._td += 1
        elif tag == "code" and self._in_tr and self._td == 1:
            self._code, self._buf = True, ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2":
            self._h2 = False
            m = re.match(r"\s*(\d+)\.", self._h2_text)
            self.section = int(m.group(1)) if m else None
        elif tag == "tr":
            self._in_tr = False
        elif tag == "code" and self._code:
            self._code = False
            self.rows.append({"pad": self._buf.strip().replace("\\", "/"), "sectie": self.section,
                              "regel": self.getpos()[0]})

    def handle_data(self, data: str) -> None:
        if self._h2:
            self._h2_text += data
        if self._code:
            self._buf += data


def read_script_register(tree: Tree, regpath: str) -> dict[str, Any]:
    if not tree.exists(regpath):
        return {"pad": regpath, "aanwezig": False, "items": {}}
    p = RegisterRows()
    p.feed("\n".join(tree.lines(regpath)))
    items: dict[str, dict[str, Any]] = {}
    for row in p.rows:
        if row["sectie"] is not None and 1 <= row["sectie"] <= 7:
            items.setdefault(row["pad"], row)
    return {"pad": regpath, "aanwezig": True, "items": items}


# ---------------------------------------------------------------- 1. scriptinventaris

def py_info(lines: list[str]) -> dict[str, Any]:
    """Tekenreeksbereiken, imports en CLI-kenmerken van een Python-script."""
    info: dict[str, Any] = {"string_lines": set(), "imports": [], "cli": False, "parsed": False}
    try:
        mod = ast.parse("\n".join(lines))
    except (SyntaxError, ValueError):
        return info
    info["parsed"] = True
    for node in ast.walk(mod):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.end_lineno and node.end_lineno > node.lineno:
            info["string_lines"].update(range(node.lineno, node.end_lineno + 1))
        elif isinstance(node, ast.Import):
            for a in node.names:
                info["imports"].append((node.lineno, None, a.name))
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                info["imports"].append((node.lineno, node.module or "", a.name))
        elif isinstance(node, ast.Attribute) and node.attr == "ArgumentParser":
            info["cli"] = True
        elif isinstance(node, ast.If) and isinstance(node.test, ast.Compare) \
                and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__":
            info["cli"] = True
    return info


def inventory(tree: Tree, scriptreg: dict[str, Any], users: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for path in tree.scripts():
        h = script_header(tree, path)
        reg = scriptreg["items"].get(path)
        lines = tree.lines(path)
        soort: list[str] = []
        p = Path(path)
        if p.parts and p.parts[0] == "tests" or p.name.startswith("test_") or p.stem.endswith("_test"):
            soort.append("test")
        if p.parts[0] == "temp":
            soort.append("tijdelijk")
        if p.parts[:2] == ("scripts", "hooks"):
            soort.append("task")
        if path.endswith(".py"):
            if py_info(lines)["cli"]:
                soort.append("CLI")
        else:
            soort.append("CLI")
        if users is not None:
            u = users[path]
            if u["imports"]:
                soort.append("module")
            if any(a["pad"].startswith((".github/workflows/", ".vscode/tasks.json")) or a["pad"].startswith("scripts/hooks/")
                   for a in u["aanroepen"]):
                soort.append("task")
        out.append({
            "pad": path,
            "soort_afgeleid": sorted(set(soort)) or ["onbekend"],
            "soort_in_header": h["soort_in_header"] or None,
            "header": h["velden"],
            "header_bron": h["bron"],
            "ontbrekende_headervelden": h["ontbrekende_velden"],
            "laatste_git_wijziging": tree.git.last_change(path),
            "in_scriptregister": reg is not None,
            "register_sectie": reg["sectie"] if reg else None,
            "register_regel": reg["regel"] if reg else None,
        })
    return out


# ---------------------------------------------------------------- 2. gebruikers

def search_files(tree: Tree) -> list[tuple[str, str]]:
    """(pad, soort) van alle bestanden waarin naar scripts wordt gezocht."""
    files: dict[str, str] = {}
    for r in tree.all_scripts():
        files[r] = "script"
    for r in tree.walk("scripts"):
        if r.endswith(".md"):
            files.setdefault(r, "doc")
    for r in tree.walk(".vscode"):
        files[r] = "tasks" if r == ".vscode/tasks.json" else "config"
    for child in sorted(tree.root.iterdir(), key=lambda p: p.name):
        if child.is_file() and child.name.endswith(".code-workspace"):
            files[child.name] = "config"
    for r in tree.walk(".github/workflows"):
        files[r] = "workflow"
    for r in ("mkdocs.yml", ".gitignore"):
        if tree.exists(r):
            files[r] = "config"
    for r in tree.agents():
        files[r] = "agent"
    for r in ("CLAUDE.md", "constitution.md", "README.md"):
        if tree.exists(r):
            files[r] = "doc"
    for r in tree.walk("docs"):
        if r.startswith("docs/assets/"):
            continue
        if Path(r).suffix.lower() in TEXT_EXT:
            files[r] = "doc"
    return sorted(files.items())


def tail_is_call(before: str, strict: bool) -> bool:
    """True als de tekst voor het pad eindigt op een interpreter (met opties) of een opdrachtmarkering."""
    toks = re.sub(r"[\"'`\[\](),;]+", " ", before).split()
    i, skipped = len(toks) - 1, 0
    while i >= 0 and skipped < 4 and (
            (toks[i][:1] in "-/" and len(toks[i]) > 1) or toks[i].lower() in OPTION_VALUES):
        i -= 1
        skipped += 1
    if i < 0:
        return False
    tok = toks[i]
    base = re.split(r"[\\/]", tok)[-1]
    if (INTERP_STRICT if strict else INTERP_FULL).fullmatch(base):
        return True
    return not strict and tok.lower() in ("run:", "command:", "cmd:", "-run:")


def tasks_lines(lines: list[str]) -> dict[int, int]:
    """Regelnummer -> kolom tot waar de regel bij `command` of `args` van een taak hoort."""
    out: dict[int, int] = {}
    in_args = False
    for n, line in enumerate(lines, 1):
        if in_args:
            close = line.find("]")
            out[n] = close if close >= 0 else len(line)
            if close >= 0:
                in_args = False
            continue
        m = re.search(r'"(command|args)"\s*:\s*(.*)$', line)
        if m:
            out[n] = len(line)
            if m.group(1) == "args" and m.group(2).lstrip().startswith("[") and "]" not in m.group(2):
                in_args = True
    return out


class FileCtx:
    """Per bestand eenmalig afgeleide gegevens voor de indeling van treffers."""

    def __init__(self, tree: Tree, path: str, kind: str) -> None:
        self.path, self.kind = path, kind
        self.lines = tree.lines(path)
        self.fence = fence_flags(self.lines) if path.endswith(".md") else [False] * len(self.lines)
        self.py = py_info(self.lines) if path.endswith(".py") and kind == "script" else None
        self.tasks = tasks_lines(self.lines) if kind == "tasks" else {}
        self.werkwijze = (0, 0)
        if kind == "agent":
            self.werkwijze = section_range(self.lines, self.fence, "Werkwijze")
        self.block_comment: set[int] = set()
        if path.endswith(".ps1"):
            inside = False
            for n, line in enumerate(self.lines, 1):
                if "<#" in line:
                    inside = True
                if inside:
                    self.block_comment.add(n)
                if "#>" in line:
                    inside = False


def section_range(lines: list[str], fence: list[bool], title: str) -> tuple[int, int]:
    """Regelbereik (eerste, laatste; 1-gebaseerd) van de sectie met kop `# title` of `## title`."""
    start = end = 0
    for n, line in enumerate(lines, 1):
        if fence[n - 1] if fence else False:
            continue
        m = re.match(r"^(#{1,2})\s+(.*?)\s*$", line)
        if m:
            if start and not end:
                end = n - 1
            if m.group(2) == title and not start:
                start = n
    if start and not end:
        end = len(lines)
    return start, end


def is_comment(ctx: FileCtx, n: int, line: str, pos: int) -> bool:
    s = line.strip()
    path = ctx.path
    if n in ctx.block_comment:
        return True
    if path.endswith((".bat", ".cmd")):
        return bool(re.match(r"(?i)(@?rem\b|::)", s))
    if path.endswith((".sh", ".ps1", ".py")) or ctx.kind == "script":
        if s.startswith("#"):
            return True
        h = line.find(" #")
        return 0 <= h < pos and line[:h].count('"') % 2 == 0 and line[:h].count("'") % 2 == 0
    return False


def classify(ctx: FileCtx, n: int, line: str, start: int) -> str:
    """aanroep | vermelding | configuratie, voor een treffer waarvan het pad op kolom `start` begint."""
    kind = ctx.kind
    if kind == "config":
        return "configuratie"
    if kind == "tasks":
        return "aanroep" if n in ctx.tasks and start < ctx.tasks[n] else "configuratie"
    if kind == "doc":
        return "vermelding"
    before = line[:start]
    if kind == "agent":
        w0, w1 = ctx.werkwijze
        if not (w0 <= n <= w1):
            return "vermelding"
        if ctx.fence[n - 1]:
            return "aanroep" if tail_is_call(before, True) else "vermelding"
        for m in re.finditer(r"`([^`]+)`", line):
            if m.start(1) <= start < m.end(1):
                span = m.group(1)
                first = span.split()[0] if span.split() else ""
                if INTERP_STRICT.fullmatch(re.split(r"[\\/]", first)[-1]) and tail_is_call(line[m.start(1):start], True):
                    return "aanroep"
        return "vermelding"
    if kind == "workflow":
        if line.strip().startswith("#"):
            return "vermelding"
        return "aanroep" if tail_is_call(before, False) else "configuratie"
    # kind == "script"
    if ctx.py is not None and n in ctx.py["string_lines"]:
        return "vermelding"
    if is_comment(ctx, n, line, start):
        return "vermelding"
    if ctx.path.endswith(".py"):
        return "aanroep" if tail_is_call(before, True) else "vermelding"
    if tail_is_call(before, False):
        return "aanroep"
    stripped = before.strip().lstrip("@").strip()
    return "aanroep" if stripped == "" else "vermelding"


def find_users(tree: Tree, script: str, files: list[tuple[str, str]], ctxs: dict[str, FileCtx]) -> dict[str, list[dict[str, Any]]]:
    p = Path(script)
    base, stem = p.name, p.stem
    name_re = re.compile(r"(?<![\w.-])(?:[\w.\\/-]*[\\/])?" + re.escape(base) + r"(?![\w-])")
    mod_re = re.compile(r"-m\s+(?:[\w.]+\.)?" + re.escape(stem) + r"(?![\w.-])") if p.suffix == ".py" else None
    res: dict[str, list[dict[str, Any]]] = {"aanroepen": [], "imports": [], "vermeldingen": [], "configuratieverwijzingen": []}
    meta = {script + ".meta.md", str(p.with_suffix("")).replace("\\", "/") + ".meta.md"}
    key = {"aanroep": "aanroepen", "vermelding": "vermeldingen", "configuratie": "configuratieverwijzingen"}
    for path, kind in files:
        if path == script or path in meta:
            continue
        ctx = ctxs.get(path)
        if ctx is None:
            ctx = ctxs[path] = FileCtx(tree, path, kind)
        seen: set[int] = set()
        for n, line in enumerate(ctx.lines, 1):
            m = name_re.search(line)
            if m:
                seen.add(n)
                cls = classify(ctx, n, line, m.start())
                res[key[cls]].append({"pad": path, "regel": n, "tekst": clip(line)})
            elif mod_re and (mm := mod_re.search(line)):
                seen.add(n)
                cls = classify(ctx, n, line, mm.start())
                res[key[cls]].append({"pad": path, "regel": n, "tekst": clip(line)})
        if ctx.py is not None and p.suffix == ".py":
            for lineno, module, name in ctx.py["imports"]:
                hit = False
                if module is None:  # import a.b.c
                    hit = name == stem or name.endswith("." + stem)
                else:  # from m import name
                    last = module.split(".")[-1] if module else ""
                    hit = last == stem or (name == stem and (module == "" or last in ("scripts", p.parent.name)))
                if hit:
                    res["imports"].append({"pad": path, "regel": lineno, "tekst": clip(ctx.lines[lineno - 1])})
                    # een importregel telt niet ook als vermelding/aanroep
                    for k in ("vermeldingen", "aanroepen"):
                        res[k] = [h for h in res[k] if not (h["pad"] == path and h["regel"] == lineno)]
    for k in res:
        res[k] = sorted({(h["pad"], h["regel"]): h for h in res[k]}.values(), key=lambda h: (h["pad"], h["regel"]))
    return res


def all_users(tree: Tree) -> dict[str, dict[str, list[dict[str, Any]]]]:
    files = search_files(tree)
    ctxs: dict[str, FileCtx] = {}
    return {s: find_users(tree, s, files, ctxs) for s in tree.scripts()}


# ---------------------------------------------------------------- 3. afwijkingen

PATH_TOKEN = re.compile(r"(?<![\w./\\-])((?:[\w.-]+[\\/])*[\w-][\w.-]*\.(?:py|ps1|bat|cmd|sh))(?![\w-])")


def deviations(tree: Tree, scriptreg: dict[str, Any]) -> dict[str, Any]:
    scripts = tree.scripts()
    items = scriptreg["items"]
    missing, outside = [], []
    for pad, row in sorted(items.items()):
        if pad not in scripts and not tree.exists(pad):
            missing.append({"pad": pad, "register_sectie": row["sectie"], "register_regel": row["regel"],
                            "hernoemd_naar": tree.git.renames().get(pad)})
        elif tree.exists(pad) and not pad.startswith(INVENTORY_ROOT + "/"):
            outside.append({"pad": pad, "register_sectie": row["sectie"], "register_regel": row["regel"]})
    not_in_reg = [s for s in scripts if s not in items]
    basenames = {Path(s).name for s in tree.all_scripts()}
    refs = []
    for path, kind in search_files(tree):
        if kind not in ("config", "tasks", "workflow"):
            continue
        for n, line in enumerate(tree.lines(path), 1):
            line_nu = re.sub(r"https?://\S+", " ", line)
            for m in PATH_TOKEN.finditer(line_nu):
                tok = m.group(1).replace("\\", "/")
                tok = tok[2:] if tok.startswith("./") else tok
                cand = {tok, (Path(path).parent / tok).as_posix()}
                ok = any(tree.exists(c) for c in cand) or ("/" not in tok and tok in basenames)
                if not ok:
                    refs.append({"pad": path, "regel": n, "verwijst_naar": tok, "tekst": clip(line)})
    refs = sorted({(r["pad"], r["regel"], r["verwijst_naar"]): r for r in refs}.values(),
                  key=lambda r: (r["pad"], r["regel"], r["verwijst_naar"]))
    return {
        "scriptregister": scriptreg["pad"],
        "scriptregister_aanwezig": scriptreg["aanwezig"],
        "in_register_niet_aanwezig": missing,
        "in_register_buiten_bereik": outside,
        "aanwezig_niet_in_register": not_in_reg,
        "configuratieverwijzing_naar_ontbrekend_script": refs,
    }


def deviations_count(d: dict[str, Any]) -> int:
    return (len(d["in_register_niet_aanwezig"]) + len(d["in_register_buiten_bereik"]) + len(d["aanwezig_niet_in_register"])
            + len(d["configuratieverwijzing_naar_ontbrekend_script"]) + (0 if d["scriptregister_aanwezig"] else 1))


# ---------------------------------------------------------------- 4. agents

def split_frontmatter(lines: list[str]) -> tuple[dict[str, Any] | None, int]:
    """(frontmatter, laatste regel van de frontmatter); (None, 0) zonder geldige frontmatter.
    Zelfde regels als scripts/mkdocs_agent_pages.py:_split_frontmatter, maar met regelnummer en zonder mkdocs-import."""
    if not lines or lines[0].strip() != "---":
        return None, 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                meta = yaml.safe_load("\n".join(lines[1:i]))
            except yaml.YAMLError:
                return None, 0
            return (meta, i + 1) if isinstance(meta, dict) else (None, 0)
    return None, 0


def template_placeholders(tree: Tree, template: str | None) -> list[str]:
    if template is None or not tree.exists(template):
        return []
    text = "\n".join(tree.lines(template))
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    found = {" ".join(m.split()) for m in re.findall(r"<([^<>]+)>", text)}
    return sorted(f for f in found if f)


def agent_info(tree: Tree, path: str, placeholders: list[str]) -> dict[str, Any]:
    lines = tree.lines(path)
    fence = fence_flags(lines)
    meta, fm_end = split_frontmatter(lines)
    fm = meta or {}
    stem = Path(path).stem
    name = str(fm.get("name") or "").strip()
    tools_raw = fm.get("tools")
    tools = [t.strip() for t in (tools_raw if isinstance(tools_raw, list) else str(tools_raw or "").split(",")) if str(t).strip()]
    description = " ".join(str(fm.get("description") or "").split())
    model = str(fm.get("model") or "").strip()

    headings = []
    for n, line in enumerate(lines, 1):
        if n <= fm_end or fence[n - 1]:
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if m:
            headings.append({"regel": n, "niveau": len(m.group(1)), "tekst": m.group(2)})

    # Bash-lijst: bovenaan Werkwijze
    w0, w1 = section_range(lines, fence, "Werkwijze")
    bash_cmds: list[dict[str, Any]] = []
    list_line = 0
    if w0:
        first_step = next((n for n in range(w0 + 1, w1 + 1) if re.match(r"^\d+\.\s", lines[n - 1])), w1 + 1)
        for n in range(w0 + 1, first_step):
            if lines[n - 1].strip() == BASH_LIST_LINE:
                list_line = n
                break
        if list_line:
            n = list_line + 1
            while n <= w1:
                cur = lines[n - 1]
                if not cur.strip():
                    nxt = next((k for k in range(n + 1, w1 + 1) if lines[k - 1].strip()), 0)
                    if nxt and re.match(r"^\s*[-*]\s", lines[nxt - 1]):
                        n += 1
                        continue
                    break
                if re.match(r"^\s*[-*]\s", cur):
                    text = re.sub(r"^\s*[-*]\s+", "", cur).strip()
                    k = n + 1
                    while k <= w1 and lines[k - 1].strip() and lines[k - 1].startswith((" ", "\t")) \
                            and not re.match(r"^\s*[-*]\s", lines[k - 1]):
                        text += " " + lines[k - 1].strip()
                        k += 1
                    lead = re.match(r"^(?:`[^`]+`(?:,\s*|\s+en\s+)?)+", text)
                    cmds = re.findall(r"`([^`]+)`", lead.group(0)) if lead else []
                    bash_cmds.append({"regel": n, "opdrachten": cmds, "tekst": clip(text)})
                    n = k
                    continue
                if lines[n - 1].startswith((" ", "\t")):
                    n += 1
                    continue
                break

    # templatenaleving
    afw: list[dict[str, Any]] = []
    onzeker: list[dict[str, Any]] = []

    def add(punt: str, melding: str, regel: int | None = None, lst: list | None = None) -> None:
        (afw if lst is None else lst).append({"punt": punt, "melding": melding, "regel": regel})

    def key_line(key: str) -> int:
        return next((i for i in range(1, max(fm_end, 1)) if re.match(rf"^{key}\s*:", lines[i])), 1) + 1 if meta else 1

    if meta is None:
        add("frontmatter", "geen geldige YAML-frontmatter", 1)
    else:
        for veld in ("name", "description", "tools", "model"):
            if not str(fm.get(veld) or "").strip():
                add("frontmatter", f"veld `{veld}` ontbreekt of is leeg", 1)
    if name and name != stem:
        add("naam", f"name `{name}` wijkt af van de bestandsnaam `{stem}.md`", key_line("name"))

    top = [h for h in headings if h["niveau"] <= 2]
    top_names = [h["tekst"] for h in top]
    missing = [h for h in REQUIRED_HEADINGS if h not in top_names]
    if missing:
        add("koppen", "ontbrekende kop(pen): " + ", ".join(missing))
    present = [h for h in top_names if h in REQUIRED_HEADINGS]
    if not missing and present != REQUIRED_HEADINGS:
        add("koppen", "volgorde wijkt af: " + " > ".join(present))
    extra = [h for h in top if h["tekst"] not in REQUIRED_HEADINGS]

    if description:
        words = re.findall(r"[a-zà-ÿ]+", re.sub(r"`[^`]*`", " ", description.lower()))
        nl = sum(1 for w in words if w in DUTCH)
        en = sum(1 for w in words if w in ENGLISH)
        if nl > en and nl >= 3:
            pass
        elif en > nl:
            add("description", f"lijkt niet Nederlands (Nederlandse signaalwoorden {nl}, Engelse {en})", key_line("description"))
        else:
            add("description", f"taal onzeker (Nederlandse signaalwoorden {nl}, Engelse {en}); beoordelen", key_line("description"), onzeker)
        first = re.split(r"\.(?:\s|$)", description, maxsplit=1)[0]
        norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
        if name and norm(first) != norm(name):
            add("description", f"begint niet met de rolnaam; eerste zin: '{clip(first)}'", key_line("description"))

    if "Bash" in tools:
        if not list_line:
            add("bash-lijst", f"`Bash` in tools, maar bovenaan Werkwijze staat '{BASH_LIST_LINE}' niet", w0 or None)
        elif not bash_cmds:
            add("bash-lijst", "de lijst met toegestane opdrachten is leeg", list_line)

    for n, line in enumerate(lines, 1):
        if "<!--" in line:
            if fence[n - 1]:
                add("html-commentaar", "in codeblok (niet geteld): " + clip(line), n, onzeker)
            else:
                add("html-commentaar", clip(line), n)

    # plaatshouders
    flat = "\n".join(lines)
    for ph in placeholders:
        words = ph.split()
        if len(words) < 3:
            continue
        pat = r"<\s*" + r"\s+".join(re.escape(w) for w in words) + r"\s*>"
        m = re.search(pat, flat)
        if m:
            add("plaatshouder", "tekst uit het template: <" + clip(ph) + ">", flat.count("\n", 0, m.start()) + 1)
    if name == "role-name":
        add("plaatshouder", "name is `role-name` uit het template", 2)
    ph_single = set(placeholders)
    for n, line in enumerate(lines, 1):
        if fence[n - 1] or n <= 1:
            continue
        stripped = re.sub(r"`[^`]*`", "", line)
        for m in re.finditer(r"<([a-zA-Z][^<>]*)>", stripped):
            inner = " ".join(m.group(1).split())
            if inner in ph_single or " " in inner:
                if any(x["regel"] == n and x["punt"] == "plaatshouder" for x in afw):
                    continue
                add("plaatshouder", f"vrije tekst tussen punthaken: <{clip(inner)}>", n)

    return {
        "pad": path,
        "naam": name or None,
        "naam_gelijk_aan_bestand": bool(name) and name == stem,
        "description": description,
        "tools": tools,
        "model": model or None,
        "bash_opdrachten": bash_cmds,
        "bash_lijst_regel": list_line or None,
        "koppen": headings,
        "extra_koppen_niveau_1_2": [h["tekst"] for h in extra],
        "template_afwijkingen": sorted(afw, key=lambda a: (a["regel"] or 0, a["punt"], a["melding"])),
        "template_onzeker": sorted(onzeker, key=lambda a: (a["regel"] or 0, a["punt"], a["melding"])),
    }


def mentions(tree: Tree, path: str, name: str) -> list[int]:
    pat = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])")
    return [n for n, line in enumerate(tree.lines(path), 1) if pat.search(line)]


def agent_refs(tree: Tree, known: set[str]) -> list[dict[str, Any]]:
    files = ["CLAUDE.md", "constitution.md", "README.md"] + [r for r in tree.walk("docs") if Path(r).suffix.lower() in TEXT_EXT
                                           and not r.startswith("docs/assets/")] + tree.agents()
    part_names: set[str] = set()
    for r in tree.walk("."):
        part_names.update(Path(r).parts)
    out = []
    path_re = re.compile(r"(?<![\w-])agents/([a-z0-9]+(?:-[a-z0-9]+)*)\.md")
    tick_re = re.compile(r"(?:`|<code>)([a-z0-9]+(?:-[a-z0-9]+)+)(?:`|</code>)")
    for path in sorted(set(files)):
        if not tree.exists(path):
            continue
        lines = tree.lines(path)
        fence = fence_flags(lines) if path.endswith(".md") else [False] * len(lines)
        for n, line in enumerate(lines, 1):
            for m in path_re.finditer(line):
                if m.group(1) not in known:
                    out.append({"pad": path, "regel": n, "naam": m.group(1), "soort": "pad of link naar agentdefinitie",
                                "telt_als_afwijking": True, "tekst": clip(line)})
            if fence[n - 1]:
                continue
            for m in tick_re.finditer(line):
                nm = m.group(1)
                if nm in known or nm in part_names:
                    continue
                rolachtig = bool(re.search(r"(er|aar|smid|ster|ier|or)$", nm.split("-")[-1]))
                out.append({"pad": path, "regel": n, "naam": nm, "soort": "naam in backticks",
                            "telt_als_afwijking": rolachtig, "tekst": clip(line)})
    return sorted({(o["pad"], o["regel"], o["naam"], o["soort"]): o for o in out}.values(),
                  key=lambda o: (o["pad"], o["regel"], o["naam"], o["soort"]))


def resolve_template(root: Path, value: str) -> str | None:
    """--template naar een vast pad: relatief aan root (posix) als het daarbinnen ligt, anders absoluut; 'none' geeft None."""
    if value.strip().lower() == NO_TEMPLATE:
        return None
    p = Path(value)
    if p.is_absolute():
        return p.resolve().relative_to(root).as_posix() if _inside(root, p) else p.resolve().as_posix()
    return value.replace("\\", "/")


def extra_agent_names(root: Path, dirs: list[str]) -> tuple[list[str], set[str]]:
    """Namen (frontmatter-name en bestandsnaam) uit extra agentmappen, alleen voor de verwijzingscontrole.
    Geeft ook de vaste weergave van de mappen terug. Een map die niet bestaat is een gebruiksfout."""
    shown: list[str] = []
    names: set[str] = set()
    for d in dirs:
        p = Path(d).expanduser()
        p = p if p.is_absolute() else root / p
        if not p.is_dir():
            raise UsageError(f"--agents-dir is geen map: {d}")
        p = p.resolve()
        shown.append(p.relative_to(root).as_posix() if _inside(root, p) else p.as_posix())
        for f in sorted(p.glob("*.md"), key=lambda x: x.name):
            names.add(f.stem)
            meta, _ = split_frontmatter(read_lines(f))
            nm = str((meta or {}).get("name") or "").strip()
            if nm:
                names.add(nm)
    return sorted(set(shown)), names


def agents_report(tree: Tree, only: list[str] | None, template: str | None = TEMPLATE,
                  extra_dirs: list[str] | None = None) -> dict[str, Any]:
    placeholders = template_placeholders(tree, template)
    infos = [agent_info(tree, p, placeholders) for p in tree.agents()]
    known = {i["naam"] for i in infos if i["naam"]} | {Path(i["pad"]).stem for i in infos}
    for i in infos:
        i["ontbreekt_in"] = [f for f in ("README.md", "docs/index.md")
                             if i["naam"] and (not tree.exists(f) or not mentions(tree, f, i["naam"]))]
    extra_shown, extra_names = extra_agent_names(tree.root, extra_dirs or [])
    refs = agent_refs(tree, known | extra_names)
    shown = [i for i in infos if not only or i["naam"] in only or Path(i["pad"]).stem in only]
    report = {"template": template, "template_aanwezig": None if template is None else tree.exists(template), "agents": shown,
              "verwijzingen_naar_onbekende_agents": refs,
              "alle_agentnamen": sorted(known)}
    if extra_dirs:
        report["extra_agentmappen"] = extra_shown
        report["extra_bekende_agentnamen"] = sorted(extra_names - known)
    return report


def agents_count(r: dict[str, Any]) -> int:
    n = 0
    for a in r["agents"]:
        n += len(a["template_afwijkingen"]) + len(a["ontbreekt_in"])
    n += sum(1 for x in r["verwijzingen_naar_onbekende_agents"] if x["telt_als_afwijking"])
    return n + (1 if r["template_aanwezig"] is False else 0)


# ---------------------------------------------------------------- 5. registercontrole

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.ids: set[str] = set()
        self.anchors: list[tuple[str, int]] = []
        self.nav_anchors: list[tuple[str, int]] = []
        self.h2_ids: set[str] = set()
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        d = dict(attrs)
        n = self.getpos()[0]
        if d.get("id") is not None:
            self.ids.add(d["id"])
        href = d.get("href") or ""
        if tag == "a" and href.startswith("#"):
            self.anchors.append((href[1:], n))
            if any(t == "nav" for t, _ in self.stack):
                self.nav_anchors.append((href[1:], n))
        if tag == "h2" and d.get("id"):
            self.h2_ids.add(d["id"])
        for k in ("href", "src"):
            if d.get(k) is not None and not d[k].startswith("#"):
                self.errors.append(f"regel {n}: <{tag} {k}={d[k]!r}> wijst buiten het register")
        if tag not in VOID:
            self.stack.append((tag, n))

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        else:
            top = f"<{self.stack[-1][0]}> van regel {self.stack[-1][1]}" if self.stack else "lege stapel"
            self.errors.append(f"regel {self.getpos()[0]}: </{tag}> past niet bij {top}")


def check_register(tree: Tree, path: str) -> dict[str, Any]:
    if not tree.exists(path):
        return {"pad": path, "aanwezig": False, "fouten": [f"{path} bestaat niet"], "ankers": 0}
    lines = tree.lines(path)
    c = _Checker()
    c.feed("\n".join(lines))
    errors = list(c.errors)
    errors += [f"niet gesloten: <{t}> van regel {n}" for t, n in c.stack]
    errors += [f"regel {n}: anker #{a} heeft geen id" for a, n in c.anchors if a not in c.ids]
    errors += [f"regel {n}: navigatieanker #{a} wijst niet naar een <h2>-sectie" for a, n in c.nav_anchors
               if a in c.ids and a not in c.h2_ids]
    for n, line in enumerate(lines, 1):
        if re.search(r"@import|url\(", line):
            errors.append(f"regel {n}: @import of url( gevonden (opmaak laadt extern bestand)")
    return {"pad": path, "aanwezig": True, "fouten": errors, "ankers": len(c.anchors),
            "secties_h2": len(c.h2_ids), "navigatieankers": len(c.nav_anchors)}


# ---------------------------------------------------------------- uitvoer

def render_scripts(inv: list[dict[str, Any]], md: list[dict[str, Any]]) -> list[str]:
    out = [f"== 1. Scriptinventaris ({len(inv)} scripts) =="]
    for s in inv:
        reg = f"ja, sectie {s['register_sectie']} regel {s['register_regel']}" if s["in_scriptregister"] else "nee"
        out.append(f"- {s['pad']}")
        out.append(f"    soort: afgeleid {', '.join(s['soort_afgeleid'])}; header {s['soort_in_header'] or 'geen'}")
        out.append(f"    laatste git-wijziging: {s['laatste_git_wijziging']}")
        out.append(f"    in scriptregister: {reg}")
        out.append(f"    header ({s['header_bron']}): " + (", ".join(s["header"]) if s["header"] else "geen velden"))
        if s["ontbrekende_headervelden"]:
            out.append("    ontbrekende headervelden: " + ", ".join(s["ontbrekende_headervelden"]))
        for k, v in s["header"].items():
            out.append(f"      {k}: {clip(v)}")
    out.append(f"-- Markdown met uitvoerbare opdrachten onder scripts/ ({len(md)}) --")
    for m in md:
        out.append(f"- {m['pad']}: {len(m['opdrachtregels'])} opdrachtregels, {len(m['destructief'])} destructief")
        for d in m["destructief"]:
            out.append(f"    destructief regel {d['regel']}: {d['tekst']}")
    return out


def render_users(users: dict[str, Any]) -> list[str]:
    out = [f"== 2. Gebruikers per script ({len(users)} scripts) =="]
    labels = [("aanroepen", "aanroep"), ("imports", "import"), ("vermeldingen", "vermelding"),
              ("configuratieverwijzingen", "configuratieverwijzing")]
    for s, u in users.items():
        out.append(f"- {s}")
        for key, label in labels:
            if not u[key]:
                out.append(f"    {label}: geen")
            for h in u[key]:
                out.append(f"    {label}: {h['pad']}:{h['regel']}  {h['tekst']}")
    return out


def render_deviations(d: dict[str, Any]) -> list[str]:
    out = [f"== 3. Afwijkingen register en werkboom ({deviations_count(d)}) =="]
    out.append(f"scriptregister: {d['scriptregister']} ({'aanwezig' if d['scriptregister_aanwezig'] else 'ONTBREEKT'})")
    out.append(f"-- in register maar niet aanwezig ({len(d['in_register_niet_aanwezig'])}) --")
    for x in d["in_register_niet_aanwezig"]:
        hint = f"; hernoemd naar {x['hernoemd_naar']} (git status)" if x["hernoemd_naar"] else ""
        out.append(f"- {x['pad']} (sectie {x['register_sectie']}, regel {x['register_regel']}){hint}")
    out.append(f"-- in register maar buiten het bereik (scripts/) ({len(d['in_register_buiten_bereik'])}) --")
    for x in d["in_register_buiten_bereik"]:
        out.append(f"- {x['pad']} (sectie {x['register_sectie']}, regel {x['register_regel']})")
    out.append(f"-- aanwezig maar niet in register ({len(d['aanwezig_niet_in_register'])}) --")
    out += [f"- {x}" for x in d["aanwezig_niet_in_register"]]
    refs = d["configuratieverwijzing_naar_ontbrekend_script"]
    out.append(f"-- configuratieverwijzing naar een script dat niet bestaat ({len(refs)}) --")
    out += [f"- {x['pad']}:{x['regel']} verwijst naar {x['verwijst_naar']}" for x in refs]
    return out


def render_agents(r: dict[str, Any]) -> list[str]:
    out = [f"== 4. Agentinventaris ({len(r['agents'])} agents; {agents_count(r)} afwijkingen) =="]
    if r["template"] is None:
        out.append("Template: geen (--template none); de templatecontrole op plaatshouders is overgeslagen")
    elif not r["template_aanwezig"]:
        out.append(f"AFWIJKING: {r['template']} ontbreekt")
    if r.get("extra_agentmappen"):
        out.append("Extra agentmappen (alleen voor de verwijzingscontrole, niet in de inventaris): "
                   + ", ".join(r["extra_agentmappen"]) + f" ({len(r['extra_bekende_agentnamen'])} extra namen)")
    for a in r["agents"]:
        out.append(f"- {a['pad']}")
        out.append(f"    name: {a['naam']} (gelijk aan bestandsnaam: {'ja' if a['naam_gelijk_aan_bestand'] else 'NEE'})")
        out.append(f"    tools: {', '.join(a['tools']) or 'geen'}; model: {a['model'] or 'geen'}")
        out.append(f"    description: {clip(a['description'])}")
        out.append(f"    Bash-opdrachten ({len(a['bash_opdrachten'])}, lijst op regel {a['bash_lijst_regel'] or '-'}):")
        for b in a["bash_opdrachten"]:
            out.append(f"      regel {b['regel']}: " + (" | ".join(b["opdrachten"]) or f"(geen letterlijke opdracht) {b['tekst']}"))
        out.append("    koppen: " + "; ".join(f"{h['regel']}:{'#' * h['niveau']} {h['tekst']}" for h in a["koppen"]))
        if a["extra_koppen_niveau_1_2"]:
            out.append("    extra koppen niveau 1-2: " + ", ".join(a["extra_koppen_niveau_1_2"]))
        out.append("    template-afwijkingen: " + ("geen" if not a["template_afwijkingen"] else ""))
        for x in a["template_afwijkingen"]:
            out.append(f"      [{x['punt']}] regel {x['regel'] or '-'}: {x['melding']}")
        for x in a["template_onzeker"]:
            out.append(f"      (onzeker) [{x['punt']}] regel {x['regel'] or '-'}: {x['melding']}")
        out.append("    niet genoemd in: " + (", ".join(a["ontbreekt_in"]) or "niets (README.md en docs/index.md noemen hem)"))
    refs = r["verwijzingen_naar_onbekende_agents"]
    out.append(f"-- verwijzingen naar agents zonder definitie ({sum(1 for x in refs if x['telt_als_afwijking'])} afwijkingen, "
               f"{sum(1 for x in refs if not x['telt_als_afwijking'])} kandidaten zonder rolnaam-kenmerk) --")
    for x in refs:
        if x["telt_als_afwijking"]:
            out.append(f"- AFWIJKING {x['pad']}:{x['regel']} {x['naam']} ({x['soort']})")
    cand: dict[str, list[str]] = {}
    for x in refs:
        if not x["telt_als_afwijking"]:
            cand.setdefault(x["naam"], []).append(f"{x['pad']}:{x['regel']}")
    for naam in sorted(cand):
        out.append(f"- kandidaat {naam}: " + ", ".join(cand[naam]))
    return out


def render_check(checks: list[dict[str, Any]]) -> list[str]:
    n = sum(len(c["fouten"]) for c in checks)
    out = [f"== 5. Registercontrole ({n} fouten) =="]
    for c in checks:
        if c["fouten"]:
            out.append(f"- {c['pad']}: {len(c['fouten'])} fouten")
            out += [f"    {f}" for f in c["fouten"]]
        else:
            out.append(f"- {c['pad']}: OK: tags in balans, {c['ankers']} ankers verwijzen naar een id, "
                       f"{c['navigatieankers']} navigatieankers naar <h2>-secties, geen links buiten het register, "
                       "geen @import of url(")
    return out


# ---------------------------------------------------------------- hoofdprogramma

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", help="hoofdmap van de repository (standaard: de map boven scripts/)")
    common.add_argument("--scriptregister", default=DEFAULT_SCRIPTREG, help="pad van het scriptregister, relatief aan --root")
    common.add_argument("--agentregister", default=DEFAULT_AGENTREG, help="pad van het agentregister, relatief aan --root")
    common.add_argument("--template", default=TEMPLATE, metavar="PAD",
                        help=f"agenttemplate voor de templatecontrole, relatief aan --root of absoluut (standaard {TEMPLATE}); '{NO_TEMPLATE}' slaat de templatecontrole over")
    common.add_argument("--agents-dir", action="append", metavar="MAP",
                        help="extra map met agentdefinities (*.md), relatief aan --root of absoluut (herhaalbaar); de namen gelden als bekend voor de verwijzingscontrole, maar de agents komen niet in de inventaris; er is geen impliciete gebruikersmap")
    common.add_argument("--json", action="store_true", help="schrijf JSON in plaats van tekst naar stdout")
    common.add_argument("--output", metavar="PAD", help="schrijf ook JSON naar dit bestand (het enige bestand dat het script schrijft)")
    p = argparse.ArgumentParser(
        prog="registers_feiten.py",
        description="Read-only feiten voor register-beheerder. Alleen scripts onder scripts/ zijn de inventaris; gebruikers worden ook buiten scripts/ gezocht. Sorteert alles vast en zet geen tijdstempels in de uitvoer. "
                    "Afsluitcode 0 zonder afwijking, 1 bij een afwijking (afwijkingen, agents, registercontrole), 2 bij een gebruiksfout.")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="subcommando")
    s = sub.add_parser("scripts", parents=[common], help="1. inventaris van de scripts onder scripts/ met headervelden, Git-datum en registerstatus")
    s.add_argument("--pad", action="append", metavar="SCRIPTPAD", help="beperk de uitvoer tot dit script onder scripts/ (herhaalbaar)")
    g = sub.add_parser("gebruikers", parents=[common], help="2. aanroepen, imports, vermeldingen en configuratieverwijzingen per script onder scripts/ (zoekt ook in scripts in de hoofdmap, tests/ en temp/)")
    g.add_argument("--pad", action="append", metavar="SCRIPTPAD", help="beperk de uitvoer tot dit script onder scripts/ (herhaalbaar)")
    sub.add_parser("afwijkingen", parents=[common], help="3. afwijkingen tussen scriptregister en werkboom, ook registerrijen buiten het bereik scripts/")
    a = sub.add_parser("agents", parents=[common], help="4. agentinventaris, templatecontrole en agentverwijzingen")
    a.add_argument("--agent", action="append", metavar="NAAM", help="beperk de agentlijst tot deze naam (herhaalbaar)")
    r = sub.add_parser("registercontrole", parents=[common], help="5. tagbalans, ankers en links buiten het register")
    r.add_argument("registers", nargs="+", metavar="REGISTER", help="pad van een register, relatief aan --root of absoluut")
    sub.add_parser("alles", parents=[common], help="alle vijf onderdelen, met beide standaardregisters")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except UsageError as e:
        print(f"registers_feiten.py: fout: {e}", file=sys.stderr)
        return 2


def run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    if not root.is_dir():
        raise UsageError(f"--root is geen map: {root}")
    tree = Tree(root)
    cmd = args.cmd
    report: dict[str, Any] = {"revisie": tree.git.revision()}
    text: list[str] = [f"Revisie: {report['revisie']}"]
    code = 0

    wanted = getattr(args, "pad", None)
    if wanted:
        wanted = [w.replace("\\", "/") for w in wanted]
        unknown = [w for w in wanted if w not in tree.scripts()]
        if unknown:
            raise UsageError("onbekend script (niet in de inventaris): " + ", ".join(unknown))

    scriptreg = read_script_register(tree, args.scriptregister)
    need_users = cmd in ("scripts", "gebruikers", "alles")
    users = all_users(tree) if need_users else None

    if cmd in ("scripts", "alles"):
        inv = inventory(tree, scriptreg, users)
        md = tree.markdown_with_commands()
        if wanted:
            inv = [i for i in inv if i["pad"] in wanted]
        report["scripts"] = {"inventaris": inv, "markdown_met_opdrachten": md}
        text += render_scripts(inv, md)
    if cmd in ("gebruikers", "alles"):
        u = {k: v for k, v in (users or {}).items() if not wanted or k in wanted}
        report["gebruikers"] = u
        text += render_users(u)
    if cmd in ("afwijkingen", "alles"):
        d = deviations(tree, scriptreg)
        report["afwijkingen"] = d
        text += render_deviations(d)
        code |= 1 if deviations_count(d) else 0
    if cmd in ("agents", "alles"):
        ar = agents_report(tree, getattr(args, "agent", None), resolve_template(root, args.template), args.agents_dir)
        if getattr(args, "agent", None):
            known = set(ar["alle_agentnamen"])
            bad = [n for n in args.agent if n not in known]
            if bad:
                raise UsageError("onbekende agent: " + ", ".join(bad))
        report["agents"] = ar
        text += render_agents(ar)
        code |= 1 if agents_count(ar) else 0
    if cmd in ("registercontrole", "alles"):
        paths = args.registers if cmd == "registercontrole" else [args.scriptregister, args.agentregister]
        paths = [Path(p).resolve().relative_to(root).as_posix() if Path(p).is_absolute() and _inside(root, Path(p)) else p.replace("\\", "/")
                 for p in paths]
        checks = [check_register(tree, p) for p in paths]
        report["registercontrole"] = checks
        text += render_check(checks)
        code |= 1 if any(c["fouten"] for c in checks) else 0
    report["afsluitcode"] = code
    text.append(f"Afsluitcode: {code}")

    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        out_path = Path(args.output)
        try:
            with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
        except OSError as e:
            raise UsageError(f"kan --output niet schrijven: {e}") from e
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[attr-defined]
    sys.stdout.write(payload if args.json else "\n".join(text) + "\n")
    return code


def _inside(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root)
        return True
    except ValueError:
        return False


if __name__ == "__main__":
    sys.exit(main())
