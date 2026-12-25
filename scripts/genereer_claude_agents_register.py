#!/usr/bin/env python3
"""
genereer_claude_agents_register.py — bouwt claude-agents.register.json uit .claude/agents/*.md.

Doel: Legt in de hoofdmap een JSON-register aan met per agent name, bestand, description, tools en model, gesorteerd op name, en valideert het tegen schemas/claude-agents.register.schema.json voordat het wordt geschreven.
Herkomst: script-schrijver, 2026-12-25; opdracht om een claude-agents-register in JSON aan te leggen en bij een commit bij te werken.
Soort: CLI
Aanroep: python scripts/genereer_claude_agents_register.py [--check] [--root MAP]
Invoer: .claude/agents/*.md (YAML-frontmatter) en schemas/claude-agents.register.schema.json onder --root (standaard de map boven scripts/); met --check ook het bestaande register.
Uitvoer: claude-agents.register.json in --root (UTF-8, LF, afsluitende newline, zonder datum of tijd) en een melding. Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het register ontbreekt of verouderd is, 2 bij ongeldige frontmatter, een dubbele naam, een schemafout of een lees- of gebruiksfout (dan wordt niets geschreven).
Afhankelijkheden: Python 3.11+, PyYAML, jsonschema, scripts/registers_feiten.py (import)
Wijzigt: claude-agents.register.json, alleen als de inhoud verandert; met --check niets
Levenscyclus: herbruikbaar
Aanroeppunten: scripts/hooks/pre-commit
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import jsonschema
import yaml  # noqa: F401  (afhankelijkheid van registers_feiten)

sys.dont_write_bytecode = True  # de import hieronder mag geen __pycache__ schrijven

import registers_feiten as rf  # noqa: E402

REGISTER = "claude-agents.register.json"
SCHEMA = "schemas/claude-agents.register.schema.json"
VERSION = "1.0.0"


class RegisterError(Exception):
    """Het register kan niet worden gemaakt (afsluitcode 2)."""


def agent_entry(root: Path, path: Path) -> dict[str, Any]:
    """Eén registeritem. Ontbrekende velden blijven weg, zodat het schema ze meldt."""
    relpath = rf.rel(root, path)
    meta, _ = rf.split_frontmatter(rf.read_lines(path))
    if meta is None:
        raise RegisterError(f"{relpath}: geen geldige YAML-frontmatter")
    entry: dict[str, Any] = {"bestand": relpath}
    for key in ("name", "description", "tools", "model"):
        value = meta.get(key)
        if value is None:
            continue
        if key == "tools" and isinstance(value, str):
            value = [t.strip() for t in value.split(",") if t.strip()]
        elif key == "description" and isinstance(value, str):
            value = " ".join(value.split())
        entry[key] = value
    return entry


def validate(register: dict[str, Any], schema: dict[str, Any]) -> None:
    validator = jsonschema.Draft202012Validator(schema)
    messages = []
    for error in sorted(validator.iter_errors(register), key=lambda e: (list(map(str, e.absolute_path)), e.message)):
        where = list(error.absolute_path)
        if len(where) >= 2 and where[0] == "agents":
            label = register["agents"][where[1]]["bestand"]
            field = "/".join(map(str, where[2:]))
            label += f", veld {field}" if field else ""
        else:
            label = "/".join(map(str, where)) or "register"
        messages.append(f"{label}: {error.message}")
    if messages:
        raise RegisterError("schemafout:\n  " + "\n  ".join(messages))


def build(root: Path) -> bytes:
    agents_dir = root / ".claude" / "agents"
    if not agents_dir.is_dir():
        raise RegisterError(f"geen map .claude/agents onder {root}")
    agents = [agent_entry(root, p) for p in sorted(agents_dir.glob("*.md"), key=lambda p: p.name)]
    agents.sort(key=lambda a: (str(a.get("name", "")), a["bestand"]))

    seen: dict[str, str] = {}
    for a in agents:
        name = str(a.get("name", ""))
        if name and name in seen:
            raise RegisterError(f"dubbele naam '{name}': {seen[name]} en {a['bestand']}")
        seen[name] = a["bestand"]

    register = {"$schema": f"./{SCHEMA}", "schemaVersie": VERSION, "agents": agents}
    schema = json.loads((root / SCHEMA).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    validate(register, schema)
    return (json.dumps(register, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="genereer_claude_agents_register.py",
        description=f"Genereert {REGISTER} uit .claude/agents/*.md en valideert het tegen {SCHEMA}. "
                    "Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het verouderd is, 2 bij een fout.")
    parser.add_argument("--check", action="store_true", help="schrijf niets; afsluitcode 1 als het register ontbreekt of verouderd is")
    parser.add_argument("--root", help="hoofdmap van de repository (standaard: de map boven scripts/)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    target = root / REGISTER
    try:
        data = build(root)
        current = target.read_bytes() if target.is_file() else None
        if current == data:
            print(f"{REGISTER} is actueel.")
            return 0
        if args.check:
            print(f"{REGISTER} {'ontbreekt' if current is None else 'is verouderd'}.")
            return 1
        target.write_bytes(data)
    except (RegisterError, OSError, ValueError, jsonschema.SchemaError) as e:
        print(f"genereer_claude_agents_register.py: fout: {e}", file=sys.stderr)
        return 2
    print(f"{REGISTER} geschreven.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
