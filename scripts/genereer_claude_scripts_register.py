#!/usr/bin/env python3
"""
genereer_claude_scripts_register.py — bouwt claude-scripts.register.json uit de metadataheaders van de scripts onder scripts/.

Doel: Legt in de hoofdmap een JSON-register aan van alle scripts onder scripts/ (ook hooks en PowerShell) met pad, titel, doel, soort, aanroep, invoer, uitvoer, afhankelijkheden, wijzigt, levenscyclus, opruimen_na en aanroeppunten, gesorteerd op pad, om vóór het schrijven van een script hergebruik te vinden. Een ontbrekend headerveld is null. Het register wordt tegen het schema gevalideerd voordat het wordt geschreven.
Herkomst: script-schrijver, 2026-12-25; opdracht om een scriptregister in JSON aan te leggen dat sessies in andere workspaces lezen voordat ze een script schrijven.
Soort: CLI
Aanroep: python scripts/genereer_claude_scripts_register.py [--check] [--root MAP]
Invoer: de scripts onder scripts/ van --root (standaard de map boven dit scripts/) en hun <script>.meta.md; schemas/claude-scripts.register.schema.json uit de tooling-werkruimte (de map boven dit script, niet uit --root); met --check ook het bestaande register.
Uitvoer: claude-scripts.register.json in --root (UTF-8, LF, afsluitende newline, zonder datum of tijd) en een melding; "$schema" staat er alleen in als --root de tooling-werkruimte is. Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het register ontbreekt of verouderd is, 2 bij een schemafout of een lees- of gebruiksfout (dan wordt niets geschreven).
Afhankelijkheden: Python 3.11+, PyYAML, jsonschema, scripts/registers_feiten.py (import)
Wijzigt: claude-scripts.register.json in --root, alleen als de inhoud verandert; met --check niets
Levenscyclus: herbruikbaar
Aanroeppunten: scripts/hooks/pre-commit
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import jsonschema

sys.dont_write_bytecode = True  # de import hieronder mag geen __pycache__ schrijven

import registers_feiten as rf  # noqa: E402

TOOLING = Path(__file__).resolve().parent.parent
REGISTER = "claude-scripts.register.json"
SCHEMA = "schemas/claude-scripts.register.schema.json"
VERSION = "1.0.0"
FIELDS = ["Doel", "Soort", "Aanroep", "Invoer", "Uitvoer", "Afhankelijkheden",
          "Wijzigt", "Levenscyclus", "Opruimen na", "Aanroeppunten"]

COMMENT = re.compile(r"^\s*(?:REM\b|::|#|//)", re.I)
TITLE = re.compile(r"^\S+\s+[—-]\s+\S")  # zelfde vorm als in registers_feiten.parse_fields
NO_TITLE = re.compile(r"^(?:!|\.[A-Za-z]+\s*$|-\*-|requires\b|[=\-*#]+$)", re.I)


class RegisterError(Exception):
    """Het register kan niet worden gemaakt (afsluitcode 2)."""


def opening_comment(lines: list[str]) -> list[str]:
    """De tekstregels van het commentaar vóór de eerste regel code."""
    out: list[str] = []
    block = False
    for line in lines:
        s = line.strip()
        if block or s.startswith("<#"):
            block = "#>" not in s
            out.append(s.replace("<#", "").replace("#>", "").strip())
        elif COMMENT.match(line):
            out.append(COMMENT.sub("", line).strip())
        elif s and not s.lower().startswith("@echo"):
            break
    return out


def title_of(tree: rf.Tree, path: str, header: dict[str, Any]) -> str | None:
    """Titelregel van de header, anders de eerste regel van de docstring of het openingscommentaar."""
    text, source = rf.header_text(tree, path)
    if source == "docstring":
        if header["titel"]:
            return header["titel"]
        lines = [line.strip() for line in text.split("\n")]
    else:  # header_text bevat hier ook code; kijk alleen in het openingscommentaar
        lines = opening_comment(tree.lines(path))
    lines = [line for line in lines if line and not NO_TITLE.match(line)]
    title = next((line for line in lines if TITLE.match(line)), lines[0] if lines else None)
    return " ".join(title.split()) if title else None


def script_entry(tree: rf.Tree, path: str) -> dict[str, Any]:
    header = rf.script_header(tree, path)
    entry: dict[str, Any] = {"pad": path, "titel": title_of(tree, path, header)}
    for field in FIELDS:
        value = " ".join(header["velden"].get(field, "").split())
        entry[field.lower().replace(" ", "_")] = value or None
    return entry


def validate(register: dict[str, Any], schema: dict[str, Any]) -> None:
    validator = jsonschema.Draft202012Validator(schema)
    messages = []
    for error in sorted(validator.iter_errors(register), key=lambda e: (list(map(str, e.absolute_path)), e.message)):
        where = list(error.absolute_path)
        if len(where) >= 2 and where[0] == "scripts":
            label = register["scripts"][where[1]]["pad"]
            field = "/".join(map(str, where[2:]))
            label += f", veld {field}" if field else ""
        else:
            label = "/".join(map(str, where)) or "register"
        messages.append(f"{label}: {error.message}")
    if messages:
        raise RegisterError("schemafout:\n  " + "\n  ".join(messages))


def build(root: Path) -> bytes:
    if not (root / rf.INVENTORY_ROOT).is_dir():
        raise RegisterError(f"geen map scripts/ onder {root}")
    tree = rf.Tree(root)
    register: dict[str, Any] = {"$schema": f"./{SCHEMA}"} if root == TOOLING else {}
    register["schemaVersie"] = VERSION
    register["scripts"] = [script_entry(tree, p) for p in tree.scripts()]
    schema = json.loads((TOOLING / SCHEMA).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    validate(register, schema)
    return (json.dumps(register, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="genereer_claude_scripts_register.py",
        description=f"Genereert {REGISTER} uit de metadataheaders van de scripts onder scripts/ en valideert het tegen "
                    f"{SCHEMA}. Afsluitcode 0 bij geschreven of actueel, 1 bij --check als het verouderd is, 2 bij een fout.")
    parser.add_argument("--check", action="store_true", help="schrijf niets; afsluitcode 1 als het register ontbreekt of verouderd is")
    parser.add_argument("--root", metavar="MAP", help="hoofdmap van de repository (standaard: de map boven scripts/ van dit script)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else TOOLING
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
        print(f"genereer_claude_scripts_register.py: fout: {e}", file=sys.stderr)
        return 2
    print(f"{REGISTER} geschreven.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
