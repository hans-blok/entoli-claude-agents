#!/usr/bin/env python3
"""
model_visualisation.py — what every deterministic rendering of an Entoli JSON
model shares: finding the applicable schema, validating against it, deciding
where the result goes, and deciding what colour an entity carries.

Doel: Levert de gedeelde basis van de GraphML-renderers: modelworkspace-keuze, schema-ontdekking en -validatie, uitvoerpad, kleurvocabulaire en het laden van ldm_boundary.
Herkomst: entoli-adm, verhuisd op 2026-12-21; besluit van de gebruiker om de GraphML-scripts naar entoli-claude-agents te verplaatsen en workspace-onafhankelijk te maken.
Soort: module
Aanroep: from model_visualisation import set_workspace, workspace_root, schemas_dir, load_schemas, discover_schema, validate, derive_output_path, load_ldm_boundary
Invoer: de modelworkspace (--workspace <pad naar de modelworkspace> (anders omgevingsvariabele ENTOLI_MODEL_WORKSPACE, anders de huidige map)): <workspace>/database/schemas/*.schema.json en <workspace>/scripts/ldm_boundary.py; het te renderen JSON-model.
Uitvoer: Python-objecten en TransformError met een duidelijke melding als de workspace, de schema's of ldm_boundary.py ontbreken; write_output schrijft het diagram naar het opgegeven pad.
Afhankelijkheden: Python 3.11+, jsonschema (optioneel; zonder valt validate terug op een structurele controle)
Wijzigt: niets, behalve het pad dat een aanroeper aan write_output geeft
Levenscyclus: herbruikbaar
Aanroeppunten: graphml_render_model.py, graphml_render_tdm.py, create_graphml_diagram.py; tests in entoli-adm/tests en entoli-claude-agents/tests

This module holds no renderer. `json_to_mermaid.py` and the GraphML renderers
behind `create_graphml_diagram.py` each import from here and add only the
syntax of their own format, so that they never drift apart on the things that
must mean the same in all of them. The GraphML side additionally shares
`graphml_emitter.py`, which owns the XML mechanics the Mermaid side has no
equivalent of.

Nothing here interprets a model beyond what the model states: an entity's
colour class follows from the boundary marker the model gives it, from its own
`kind`, from whether the model records it as the source of any relationship,
from whether it records a supertype the entity specialises, and from nothing
else.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import argparse
import importlib.util
import os
import sys
from types import ModuleType

try:  # optional; the transformation does not depend on it
    from jsonschema import Draft202012Validator  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    Draft202012Validator = None  # type: ignore


class TransformError(Exception):
    """Raised for every condition that makes a deterministic rendering impossible."""


class AmbiguousSchema(TransformError):
    """More than one schema fits the document, and it declares none.

    Carries the candidates, so a caller that would treat all of them the same
    can proceed instead of failing over a distinction that changes nothing.
    """

    def __init__(self, message: str, candidates):
        super().__init__(message)
        self.candidates = tuple(sorted(candidates))


# ── model workspace ──────────────────────────────────────────────────────────
#
# These tools hold no model and no schema. Both live in a model workspace (for
# example `entoli-adm`), which is chosen per run and never fixed at import:
#
#   1. `--workspace <path>` (or `set_workspace()` for a caller that is a module),
#   2. otherwise the environment variable `ENTOLI_MODEL_WORKSPACE`,
#   3. otherwise the current directory.
#
# The schemas are `<workspace>/database/schemas`; the Logical Instance boundary
# module is `<workspace>/scripts/ldm_boundary.py`.

WORKSPACE_ENV = "ENTOLI_MODEL_WORKSPACE"
_workspace_override: Optional[Path] = None
_boundary_modules: Dict[Path, ModuleType] = {}


def set_workspace(path) -> None:
    """Choose the workspace explicitly; `None` returns to the environment/cwd rule."""
    global _workspace_override
    _workspace_override = Path(path).resolve() if path else None


def workspace_root() -> Path:
    if _workspace_override is not None:
        return _workspace_override
    env = os.environ.get(WORKSPACE_ENV)
    return Path(env).resolve() if env else Path.cwd().resolve()


def schemas_dir() -> Path:
    return workspace_root() / "database" / "schemas"


def add_workspace_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--workspace", default=None,
        help=f"Path to the model workspace (holds database/schemas and scripts/ldm_boundary.py); "
             f"default: ${WORKSPACE_ENV}, else the current directory")


def configure_from_args(args: argparse.Namespace) -> None:
    set_workspace(getattr(args, "workspace", None))


def load_ldm_boundary() -> ModuleType:
    """The workspace's own `ldm_boundary` module, loaded from `<workspace>/scripts`.

    The boundary rules belong to the model workspace, not to these tools, so the
    module is read from there at the moment it is first needed.
    """
    root = workspace_root()
    path = root / "scripts" / "ldm_boundary.py"
    cached = _boundary_modules.get(path)
    if cached is not None:
        return cached
    loaded = sys.modules.get("ldm_boundary")
    if loaded is not None and getattr(loaded, "__file__", None) \
            and Path(loaded.__file__).resolve() == path.resolve():
        _boundary_modules[path] = loaded
        return loaded
    if not path.is_file():
        raise TransformError(
            f"ldm_boundary.py not found: {path}. Point --workspace (or ${WORKSPACE_ENV}) "
            "at a model workspace that holds scripts/ldm_boundary.py")
    spec = importlib.util.spec_from_file_location("ldm_boundary", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("ldm_boundary", module)
    spec.loader.exec_module(module)
    _boundary_modules[path] = module
    return module


# ── colour ───────────────────────────────────────────────────────────────────
#
# One mapping, shared by every representation format. Colour encodes model
# information that is already in the source; it never adds a distinction the
# source does not make, and it is never chosen per diagram.
#
# The palette follows the Material tones this repository already uses in its
# Mermaid blocks. Its green is the value the repository's earlier GraphML
# generation used for the same meaning, so the two never disagreed.

# One colour vocabulary for every layer. Before consolidation the conceptual/
# logical renderer and the technical renderer each kept a palette of their own,
# and the two disagreed: #FFF9C4 meant "root" in one and "parent" in the other,
# #E3F2FD meant "every other entity" in one and "junction" in the other. A
# reader comparing a logical and a technical diagram therefore read the same
# colour as two different facts. Here every tone has exactly one meaning across
# every layer, so no colour can be read two ways.
#
# Two tones changed to resolve that collision, and only those two:
#   * the logical/conceptual "other" class moved from #E3F2FD to #F5F5F5 and
#     merged with the technical "ordinary" role, because the two named the same
#     thing: no role beyond membership was established.
#   * the logical/conceptual "root" class moved from #FFF9C4 to #FFE0B2, so
#     that #FFF9C4 is left to the technical "parent" role alone. "Root" (this
#     entity references no parent) and "parent" (other tables reference this
#     one) are near-opposites and must not share a colour.

CLASS_EXTERNAL = "external"
CLASS_REFERENCE = "reference"
CLASS_ROOT = "root"
CLASS_OTHER = "ordinary"

# Roles the technical layer classifies a table into.
CLASS_PARENT = "parent"
CLASS_JUNCTION = "junction"

PALETTE: Dict[str, Dict[str, str]] = {
    CLASS_EXTERNAL: {"fill": "#FCE4EC", "stroke": "#C2185B"},   # pink
    CLASS_REFERENCE: {"fill": "#E8F5E9", "stroke": "#2E7D32"},  # green
    CLASS_ROOT: {"fill": "#FFE0B2", "stroke": "#EF6C00"},       # amber
    CLASS_PARENT: {"fill": "#FFF9C4", "stroke": "#F9A825"},     # yellow
    CLASS_JUNCTION: {"fill": "#E3F2FD", "stroke": "#1565C0"},   # blue
    CLASS_OTHER: {"fill": "#F5F5F5", "stroke": "#546E7A"},      # grey
}

COLOUR_MEANING: Dict[str, str] = {
    CLASS_EXTERNAL: "entity of another Logical Instance — drawn, with the instance that owns it, only because a relationship of this model reaches it; it is not declared in this model",
    CLASS_REFERENCE: "reference entity — enumerates the positions of a governed classification",
    CLASS_ROOT: "root — the model records no relationship in which this entity is the source and no supertype it specialises, so it references no parent",
    CLASS_PARENT: "parent — incoming FK target (not inheritance)",
    CLASS_JUNCTION: "junction / association — explicit provenance",
    CLASS_OTHER: "no other role established",
}

# The roles each model level assigns, in the order its legend lists them. A
# role is written per node as graph data and explained by the legend of its own
# level, so the reader never infers meaning from a colour. Two levels may reach
# the same tone for roles of their own; the legend of the level is what
# disambiguates, and the role itself stays unambiguous because it is named.
CDM_ROLES = (CLASS_ROOT, CLASS_OTHER)
LDM_ROLES = (CLASS_EXTERNAL, CLASS_REFERENCE, CLASS_ROOT, CLASS_OTHER)
TECHNICAL_CLASSES = (CLASS_PARENT, CLASS_REFERENCE, CLASS_JUNCTION, CLASS_OTHER)
TDM_ROLES = TECHNICAL_CLASSES


# The boundary is the model's own statement, and it is made on a relationship
# end, not on an entity: an end whose `model` names another sub-model reaches an
# entity that sub-model owns (logical-data-model.schema.json,
# `relationshipEnd.model`). Every entity a document declares is its own, whatever
# its id or name looks like, so no entity of the document is ever coloured as
# external. The external class belongs to the boundary node a renderer draws for
# such an end.


def source_entities(doc: dict) -> List[str]:
    """Ids of every entity the model records as reaching a parent of its own.

    An entity reaches a parent either by being the source of a relationship, or
    by being a subtype: `specialization.supertype` names the entity it
    specialises, which is a parent in exactly the sense this list is used for.
    Both are facts the model states. An attribute that holds an external
    reference is never read as either, and neither is a relationship end that
    names another model: that entity is not this document's, even where a
    local entity happens to carry the same id.
    """
    home = (doc.get("model") or {}).get("id")
    ids = [r["source"]["entity"] for r in doc.get("relationships", [])
           if r["source"].get("model", home) == home]
    ids += [
        e["id"] for e in doc.get("entities", [])
        if e.get("specialization", {}).get("supertype")
    ]
    return ids


def colour_class(entity: dict, with_parent: List[str]) -> str:
    """The colour class of one entity the document declares, in this order of
    precedence. An entity of another Logical Instance is not declared here and
    is coloured by the renderer that draws its boundary node."""
    if entity.get("kind") == "reference":
        return CLASS_REFERENCE
    if entity["id"] not in with_parent:
        return CLASS_ROOT
    return CLASS_OTHER


# ── schema discovery ─────────────────────────────────────────────────────────

def load_schemas() -> Dict[str, dict]:
    schemas_path = schemas_dir()
    if not schemas_path.is_dir():
        raise TransformError(
            f"schema directory not found: {schemas_path}; choose the model workspace with "
            f"--workspace or ${WORKSPACE_ENV}")
    out: Dict[str, dict] = {}
    for p in sorted(schemas_path.glob("*.schema.json")):
        try:
            out[p.name] = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise TransformError(f"schema {p.name} is not valid JSON: {exc}") from exc
    if not out:
        raise TransformError(f"no *.schema.json files found in {schemas_path}")
    return out


def discover_schema(doc: dict, source: Path, schemas: Dict[str, dict]) -> str:
    declared = doc.get("$schema")
    if isinstance(declared, str) and not declared.startswith(("http://", "https://")):
        resolved = (source.parent / declared).resolve()
        try:
            resolved.relative_to(schemas_dir().resolve())
        except ValueError:
            # The reference does not point into `schemas/`. The technical
            # models declare `./technical-data-model-postgresql.schema.json`, which
            # resolves beside the document instead, where no schema file is.
            # A reference that names a schema this repository does have, and
            # points at nothing else, identifies that schema unambiguously, so
            # it is read as naming it. The reference itself is still malformed
            # and is worth repairing at the source.
            if resolved.name in schemas and not resolved.exists():
                return resolved.name
            raise TransformError(
                f"the document's $schema resolves to {resolved}, which is outside {schemas_dir()}"
            )
        if resolved.name not in schemas:
            raise TransformError(f"the document's $schema names an unknown schema: {resolved.name}")
        return resolved.name

    top = {k for k in doc if k != "$schema"}
    matches: List[str] = []
    for name, schema in schemas.items():
        required = set(schema.get("required", []))
        declared_props = set(schema.get("properties", {}))
        if required and required <= top and top <= declared_props:
            matches.append(name)
    if len(matches) == 1:
        return matches[0]
    if not matches:
        # A document may carry only part of a schema's required properties. That
        # is an invalid document of a known kind, not an unsupported one, so
        # identify the schema and let validation report what is actually wrong.
        near = [
            name
            for name, schema in schemas.items()
            if top <= set(schema.get("properties", {})) and (top & set(schema.get("required", [])))
        ]
        if len(near) == 1:
            return near[0]
        raise TransformError(
            "the document declares no usable $schema and matches no schema in "
            f"{schemas_dir()}; top-level properties were: {sorted(top)}"
        )
    raise AmbiguousSchema(
        f"the document matches more than one schema ({', '.join(sorted(matches))}); "
        "the applicable schema cannot be determined unambiguously",
        matches,
    )


def validate(doc: dict, schema: dict, schema_name: str) -> str:
    """Validate as far as the environment allows; never guess past a failure."""
    if Draft202012Validator is not None:
        errors = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            location = "/".join(str(p) for p in first.path) or "<root>"
            raise TransformError(
                f"the document does not validate against {schema_name}: {location}: {first.message}"
            )
        return "full (jsonschema)"
    for key in schema.get("required", []):
        if key not in doc:
            raise TransformError(
                f"the document does not validate against {schema_name}: missing required '{key}'"
            )
    return "structural only (jsonschema not installed)"


# ── output location ──────────────────────────────────────────────────────────

def derive_output_path(source: Path, suffix: str) -> Path:
    """Resolve where a rendered diagram is written.

    Two rules, tried in order. Every representation format uses this, so the
    Mermaid and the GraphML of one model always land in the same place.

    1. A source held in a `json` directory is written to a sibling `graphml`
       directory: `.../logical/json/x.json` -> `.../logical/graphml/x.ext`.
       This is the layered layout (`logical`, `technical`, ...), in which
       the source format and its renderings sit side by side within one layer.
       A leading dot is ignored, so a `.json` directory is the same rule.
       Until 2026-12-21 the target directory was `diagrams`; it is `graphml`
       now, for the LDM and the TDM alike (one rule for both).
    2. Otherwise the diagram is written to a `graphml` directory beside the
       source: `.../1_conceptual/x.json` -> `.../1_conceptual/graphml/x.ext`.
       The older convention, which replaced a `data-models` segment by
       `diagrams`, was dropped on 2026-10-30: no model still used it.
    """
    parts = list(source.parts)
    source_dirs = [i for i, part in enumerate(parts) if part.lstrip(".") == "json"]
    if source_dirs:
        parts[source_dirs[-1]] = "graphml"
        return Path(*parts).with_suffix(suffix)
    return source.parent / "graphml" / (source.stem + suffix)


# ── loading ──────────────────────────────────────────────────────────────────

def load_model(source: Path) -> dict:
    if not source.is_file():
        raise TransformError(f"input file not found: {source}")
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TransformError(f"input is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise TransformError("input must be a JSON object")
    return doc


def prepare(source: Path, renderers: Dict[str, object]) -> tuple:
    """Load, identify and validate one model; return (doc, schema_name, depth)."""
    doc = load_model(source)
    schemas = load_schemas()
    schema_name = discover_schema(doc, source, schemas)
    if schema_name not in renderers:
        raise TransformError(
            f"the document conforms to {schema_name}, for which no renderer is defined; "
            f"renderers exist for: {', '.join(sorted(renderers))}"
        )
    depth = validate(doc, schemas[schema_name], schema_name)
    return doc, schema_name, depth


def write_output(destination: Path, source: Path, text: str) -> None:
    if destination.resolve() == source.resolve():
        raise TransformError("refusing to write the diagram over the source document")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")


def entity_name(doc: dict, end: dict) -> str:
    for entity in doc["entities"]:
        if entity["id"] == end["entity"]:
            return entity["name"]
    if "model" in end:
        raise TransformError(
            f"relationship end references entity '{end['entity']}' in model '{end['model']}', "
            "which this document does not declare; a diagram cannot be rendered for it without "
            "inventing the entity"
        )
    raise TransformError(f"relationship end references undeclared entity '{end['entity']}'")


def optional(value: Optional[str]) -> str:
    return value or ""
