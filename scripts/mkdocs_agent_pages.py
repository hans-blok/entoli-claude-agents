#!/usr/bin/env python3
"""
mkdocs_agent_pages.py — MkDocs-hook die per agentdefinitie een detailpagina genereert.

Doel: Genereert bij het bouwen per `.claude/agents/*.md` een pagina `agents/<name>.md` (gegevens uit de frontmatter, instructies uit de body), zet relatieve verwijzingen naar bestanden buiten `docs/` om in codetekst en waarschuwt als een agent niet in de agentlijst van `docs/index.md` staat.
Herkomst: script-schrijver, 2026-12-12; opdracht om de site uit de agentdefinities te publiceren.
Soort: module
Aanroep: hooks: [scripts/mkdocs_agent_pages.py] in mkdocs.yml; wordt door `python -m mkdocs build|serve` geladen (hookfuncties on_files en on_page_markdown).
Invoer: .claude/agents/*.md (UTF-8, YAML-frontmatter met name, description, tools, model), relatief aan de map van mkdocs.yml; de Markdown van index.md.
Uitvoer: virtuele pagina's agents/<name>.md in de MkDocs-bestandenlijst (niet op schijf), waarin een link naar een pad buiten de agentmap (`../`) als codetekst staat; waarschuwingen via de logger "mkdocs" (laat `--strict` falen) bij ontbrekende of ongeldige frontmatter en bij een agent die niet naar agents/<name>.md linkt vanaf index.md.
Afhankelijkheden: Python 3.11+, mkdocs 1.6, PyYAML
Wijzigt: niets (alleen de bestandenlijst in het geheugen van MkDocs)
Levenscyclus: herbruikbaar
Aanroeppunten: mkdocs.yml (sleutel `hooks`); via `mkdocs build --strict` in .github/workflows/pages.yml en via `mkdocs serve`
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml
from mkdocs.structure.files import File, Files

log = logging.getLogger("mkdocs.hooks.agent_pages")

AGENTS_DIR = Path(".claude") / "agents"
NOT_GIVEN = "Niet opgegeven"
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING = re.compile(r"^(#{1,6}) ")
# Link naar een pad buiten de agentmap (`../`): vanuit .claude/agents/ wijst die naar de repository, vanuit agents/ op de site buiten docs/.
_REPO_LINK = re.compile(r"\[([^\]]+)\]\((\.\./[^)\s]*)\)")

# Namen van de agents die in on_files zijn gegenereerd, voor de controle op de startpagina.
_generated: list[str] = []


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str] | None:
    """Splits tekst in (frontmatter, body); None zonder geldige frontmatter."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                meta = yaml.safe_load("\n".join(lines[1:i]))
            except yaml.YAMLError:
                return None
            if not isinstance(meta, dict):
                return None
            return meta, "\n".join(lines[i + 1:]).strip("\n")
    return None


def _outside_fences(lines: list[str]) -> list[bool]:
    """Geeft per regel True als die buiten een fenced codeblok staat (fenceregels zelf tellen als binnen)."""
    flags: list[bool] = []
    fence: str | None = None
    for line in lines:
        m = _FENCE.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
                flags.append(False)
            else:
                flags.append(True)
        else:
            flags.append(False)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = None
    return flags


def _shift_headings(body: str, minimum: int = 3) -> str:
    """Verschuift ATX-koppen buiten codeblokken zodat de kleinste kop niveau `minimum` wordt (max. 6)."""
    lines = body.split("\n")
    outside = _outside_fences(lines)
    depths = [len(m.group(1)) for line, ok in zip(lines, outside)
              if ok and (m := _HEADING.match(line))]
    if not depths:
        return body
    shift = minimum - min(depths)
    out = []
    for line, ok in zip(lines, outside):
        m = _HEADING.match(line) if ok else None
        if m:
            level = min(6, len(m.group(1)) + shift)
            line = "#" * level + line[len(m.group(1)):]
        out.append(line)
    return "\n".join(out)


def _unlink_repo_paths(body: str) -> str:
    """Zet links naar bestanden buiten de agentmap (`../...`) buiten codeblokken om in codetekst.

    Die paden bestaan alleen in de repository, niet in de site; een link zou een
    MkDocs-waarschuwing geven en op de site breken.
    """
    lines = body.split("\n")
    outside = _outside_fences(lines)

    def plain(m: re.Match[str]) -> str:
        label = m.group(1)
        return label if "`" in label else f"`{label}`"

    return "\n".join(_REPO_LINK.sub(plain, line) if ok else line
                     for line, ok in zip(lines, outside))


def _tools_text(tools: Any) -> str:
    items = [t.strip() for t in str(tools or "").split(",") if t.strip()]
    return ", ".join(f"`{t}`" for t in items) if items else NOT_GIVEN


def _render_agent_page(meta: dict[str, Any], body: str, filename: str, name: str) -> str:
    """Pure functie: bouwt de Markdown van een agentpagina."""
    description = " ".join(str(meta.get("description") or "").split())
    model = str(meta.get("model") or "").strip()
    model_text = f"`{model}`" if model else NOT_GIVEN
    return (
        f"---\ntitle: {name}\n---\n\n"
        f"[← Alle agents](../index.md){{ .back-link }}\n\n"
        f"# `{name}`\n\n"
        f"{description}\n{{ .agent-lead }}\n\n"
        f"## Gegevens\n\n"
        f'<div class="agent-meta" markdown>\n\n'
        f"Bestand\n:   `.claude/agents/{filename}`\n\n"
        f"Tools\n:   {_tools_text(meta.get('tools'))}\n\n"
        f"Model\n:   {model_text}\n\n"
        f"</div>\n\n"
        f"## Instructies\n\n"
        f"{_unlink_repo_paths(_shift_headings(body))}\n"
    )


def on_files(files: Files, config: Any) -> Files:
    """MkDocs-hook: voegt per agentdefinitie een gegenereerde pagina toe."""
    _generated.clear()
    agents_dir = Path(config.config_file_path).parent / AGENTS_DIR
    for path in sorted(agents_dir.glob("*.md")):
        parsed = _split_frontmatter(path.read_text(encoding="utf-8"))
        if parsed is None:
            log.warning(f"Agentdefinitie '{path.name}' heeft geen geldige frontmatter; overgeslagen.")
            continue
        meta, body = parsed
        name = str(meta.get("name") or path.stem)
        content = _render_agent_page(meta, body, path.name, name)
        files.append(File.generated(config, f"agents/{name}.md", content=content))
        _generated.append(name)
    return files


def on_page_markdown(markdown: str, page: Any, config: Any, files: Files) -> str:
    """MkDocs-hook: controleert dat de startpagina naar elke gegenereerde agent linkt."""
    if page.file.src_uri == "index.md":
        for name in _generated:
            if f"agents/{name}.md" not in markdown:
                log.warning(f"Agent '{name}' staat niet in de agentlijst op de startpagina (docs/index.md).")
    return markdown
