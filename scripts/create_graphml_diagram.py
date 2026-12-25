#!/usr/bin/env python3
"""
create_graphml_diagram.py — the entry point for every Entoli GraphML diagram.

Doel: Rendert een Entoli LDM of TDM (een bestand of een map) als GraphML; het modelcontract bepaalt de notatie.
Herkomst: entoli-adm, verhuisd op 2026-12-21; besluit van de gebruiker om de GraphML-scripts naar entoli-claude-agents te verplaatsen en workspace-onafhankelijk te maken.
Soort: CLI
Aanroep: python scripts/create_graphml_diagram.py --workspace <modelworkspace> --input <model.json|map> [--output <diagram.graphml>]
Invoer: --input, een JSON-model of een map met JSON-modellen; uit <workspace>/database/schemas de schema's en uit <workspace>/scripts/ldm_boundary.py de grenslogica; naast het bron-LDM de sibling-submodellen (--workspace <pad naar de modelworkspace> (anders omgevingsvariabele ENTOLI_MODEL_WORKSPACE, anders de huidige map)).
Uitvoer: een samenvatting per model op stdout, REVIEW-bevindingen en fouten op stderr, per model een .graphml-bestand; afsluitcode 1 bij een fout.
Afhankelijkheden: Python 3.11+, jsonschema, graphml_emitter.py, graphml_render_model.py, graphml_render_tdm.py, model_visualisation.py, ldm_boundary.py uit de modelworkspace
Wijzigt: het bestand dat --output noemt, anders <laag>/graphml/<naam>.graphml naast het bronmodel (bij een bron in een json- of .json-map); nooit het bronmodel
Levenscyclus: herbruikbaar
Aanroeppunten: geen bekend buiten tests (entoli-adm/tests en entoli-claude-agents/tests); entoli-adm/database/data-models/README.md noemt het als generator, maar dat is documentatie

One command renders a logical data model or a technical data model of
entoli-adm (the conceptual and the NIAM renderers stay in entoli-canon,
decisions ADM-013 and ADM-015):

    python scripts/create_graphml_diagram.py --workspace <modelworkspace> --input database/data-models/2_logical/.json/ldm-agent-definition.json
    python scripts/create_graphml_diagram.py --workspace <modelworkspace> --input database/data-models/3_technical/.json
    python scripts/create_graphml_diagram.py --workspace <modelworkspace> --input model.json --output diagram.graphml

`--workspace` names the model workspace (for example `entoli-adm`): the schemas
are read from `<workspace>/database/schemas` and the Logical Instance boundary
module from `<workspace>/scripts/ldm_boundary.py`. Without it the environment
variable `ENTOLI_MODEL_WORKSPACE` is used, and without that the current
directory. `--input` and `--output` stay relative to the current directory.

**The model contract determines the notation. The caller does not choose it.**

Which of the two a document is follows from the JSON Schema it conforms to
and validates against, and each contract has exactly one canonical notation:

    logical-data-model.schema.json              -> LDM -> Barker notation
    technical-data-model-postgresql.schema.json -> TDM -> PostgreSQL physical

That mapping is `MODEL_CONTRACTS` below, and it is the one place the choice is
made. There is no command-line option, environment variable or configuration
file that changes it, because a notation is not a preference: it is what the
layer means. A document conforming to a contract this map does not name is
reported as unrenderable rather than drawn by guesswork.

Nothing about the model is inferred from its file name or its directory. Only
the validated contract decides.

Both renderers write through one GraphML emitter
(`scripts/graphml_emitter.py`) and draw from one colour vocabulary
(`scripts/model_visualisation.py`), so namespace, styling and serialisation
cannot differ between one layer's diagram and another's. A role is written as
graph data and explained by a legend of the layer it belongs to, so a reader
never has to infer meaning from a colour.

This is a deterministic renderer. It does not modify the source, make
modelling decisions, involve a language model, reconstruct one layer from
another, or invent a cardinality, a datatype parameter or a relationship.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import graphml_render_model as model_renderer  # noqa: E402
import graphml_render_tdm as tdm_renderer  # noqa: E402
from graphml_emitter import serialise  # noqa: E402
from model_visualisation import (  # noqa: E402
    TransformError,
    add_workspace_argument,
    configure_from_args,
    derive_output_path,
    discover_schema,
    load_ldm_boundary,
    load_schemas,
    validate,
)

LOGICAL_SCHEMA = "logical-data-model.schema.json"
TECHNICAL_SCHEMA = "technical-data-model-postgresql.schema.json"


def _render_logical(doc: dict, source: Optional[Path] = None) -> Tuple[bytes, str]:
    """A logical data model in Barker notation.

    The sub-models beside the source are read only to name an entity another
    Logical Instance owns on its boundary node; without them, its id is shown.
    """
    boundary = load_ldm_boundary()
    try:
        models = boundary.sibling_models(source) if source is not None else {}
    except boundary.BoundaryError as exc:
        raise TransformError(str(exc)) from exc
    root = model_renderer.render_logical_data_model(doc, models)
    model_renderer.layout_logical(root)
    return serialise(root), (f"{len(doc.get('entities', []))} entities, "
                             f"{len(doc.get('relationships', []))} relationships")


def _render_technical(doc: dict, source: Optional[Path] = None) -> Tuple[bytes, str]:
    """A technical data model in PostgreSQL physical notation.

    Review findings the contract itself raises go to stderr; they are
    observations about the model, not failures of the rendering.
    """
    try:
        output = tdm_renderer.convert(doc, source=source)
    except tdm_renderer.ExportError as exc:
        raise TransformError(str(exc)) from exc
    for finding in tdm_renderer.review_findings(doc):
        print("REVIEW: " + finding, file=sys.stderr)
    tables = len(doc["tables"])
    keys = sum(len(t["foreignKeys"]) for t in doc["tables"])
    return output, f"{tables} tables, {keys} foreign keys"


@dataclass(frozen=True)
class ModelContract:
    """One Entoli model contract and the single notation it is drawn in."""

    model: str          # LDM or TDM
    notation: str       # the one notation that model level is drawn in
    render: Callable[[dict, Optional[Path]], Tuple[bytes, str]]
    # Whether the generic JSON Schema validation runs before the renderer. The
    # technical renderer validates against the same schema with a format
    # checker and then checks references the drawing depends on, so running the
    # generic validation first would only repeat the first half of that.
    validated_here: bool
    # The schema as this renderer applies it. Identity, except where the
    # contract requires something the drawing does not depend on.
    effective_schema: Callable[[dict], dict] = lambda schema: schema


# ── the architectural choice, in one place ───────────────────────────────────
#
#   model contract
#        │
#        ├──────────────┐
#        ▼              ▼
#       LDM            TDM
#        │              │
#      Barker       PostgreSQL
#     notation       physical
#        │              │
#        └──────┬───────┘
#               ▼
#        shared GraphML emitter
#
# Changing what a layer is drawn in means changing this table, which is a
# change to the architecture and shows up as one.
MODEL_CONTRACTS: Dict[str, ModelContract] = {
    LOGICAL_SCHEMA: ModelContract("LDM", "Barker", _render_logical, True),
    TECHNICAL_SCHEMA: ModelContract("TDM", "PostgreSQL physical", _render_technical, False),
}


@dataclass(frozen=True)
class Rendering:
    """What one rendering decided and produced."""

    destination: Path
    schema: str
    model: str
    notation: str
    validation: str
    detail: str


def read_document(source: Path) -> dict:
    """Load one JSON document, rejecting a repeated member rather than
    silently keeping the last one."""

    def unique_object(pairs):
        result: Dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise TransformError(f"duplicate JSON member: {key}")
            result[key] = value
        return result

    if not source.is_file():
        raise TransformError(f"input file not found: {source}")
    try:
        doc = json.loads(source.read_text(encoding="utf-8-sig"),
                         object_pairs_hook=unique_object)
    except json.JSONDecodeError as exc:
        raise TransformError(f"input is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise TransformError("input must be a JSON object")
    return doc


def contract_of(doc: dict, source: Path) -> Tuple[str, ModelContract, dict]:
    """The contract this document implements, and the schema that states it.

    The file name and the directory are not consulted; `source` is passed only
    so that a relative `$schema` reference can be resolved against it.
    """
    schemas = load_schemas()
    schema_name = discover_schema(doc, source, schemas)
    contract = MODEL_CONTRACTS.get(schema_name)
    if contract is None:
        supported = ", ".join(
            f"{name} ({c.model})" for name, c in MODEL_CONTRACTS.items())
        raise TransformError(
            f"the document conforms to {schema_name}, which is not a model contract "
            f"this renderer supports; supported contracts are: {supported}"
        )
    return schema_name, contract, schemas[schema_name]


def transform(source: Path, output: Optional[Path] = None) -> Rendering:
    """Render one document in the notation its contract prescribes."""
    doc = read_document(source)
    schema_name, contract, schema = contract_of(doc, source)
    validation = (validate(doc, contract.effective_schema(schema), schema_name)
                  if contract.validated_here else "by the renderer's own schema")
    graphml, detail = contract.render(doc, source)

    destination = output or derive_output_path(source, ".graphml")
    if destination.resolve() == source.resolve():
        raise TransformError("refusing to write the diagram over the source document")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(graphml)
    return Rendering(destination, schema_name, contract.model, contract.notation,
                     validation, detail)


def _report(source: Optional[Path], rendering: Rendering) -> None:
    """The notation is reported, never requested: it is what was decided."""
    if source is not None:
        print(f"source:     {source}")
    print(f"schema:     {rendering.schema}")
    print(f"model:      {rendering.model}")
    print(f"notation:   {rendering.notation}")
    print(f"validation: {rendering.validation}")
    print(f"detail:     {rendering.detail}")
    print(f"written:    {rendering.destination}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=("Render an Entoli logical or technical data model as "
                     "GraphML. The model contract determines the notation; there is "
                     "no option to choose one."),
    )
    parser.add_argument("--input", required=True,
                        help="Path to the JSON model to render, or to a directory of them")
    parser.add_argument("--output", default=None,
                        help="Path to the .graphml output file; derived from the input path when omitted")
    add_workspace_argument(parser)
    args = parser.parse_args(argv)
    configure_from_args(args)

    input_path = Path(args.input)
    # Backward compatibility: this workspace stores its JSON models in
    # `.../<layer>/.json/`, while older invocations still use `.../<layer>/json/`.
    # Resolve that legacy path form deterministically when possible. This reads
    # nothing about the model from the path; it only locates the file.
    if not input_path.exists() and input_path.name == "json":
        legacy_alias = input_path.with_name(".json")
        if legacy_alias.exists():
            input_path = legacy_alias

    if input_path.is_dir():
        if args.output:
            print("error: --output is only supported for a single input file; "
                  "omit --output when --input is a directory", file=sys.stderr)
            return 1
        sources = sorted(p for p in input_path.iterdir()
                         if p.is_file() and p.suffix.lower() == ".json")
        if not sources:
            print(f"error: no .json files found in input directory: {input_path}", file=sys.stderr)
            return 1
        # One unrenderable model does not withhold the others. Every source is
        # attempted, each failure is named, and the run reports a failure at the
        # end so a caller still sees that something did not render.
        failed = []
        for source in sources:
            try:
                rendering = transform(source)
            except TransformError as exc:
                print(f"error:      {source.name}: {exc}", file=sys.stderr)
                failed.append(source.name)
                continue
            _report(source, rendering)
        print(f"batch:      rendered {len(sources) - len(failed)} of {len(sources)} file(s)")
        if failed:
            print(f"failed:     {', '.join(failed)}", file=sys.stderr)
            return 1
        return 0

    try:
        rendering = transform(input_path, Path(args.output) if args.output else None)
    except TransformError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _report(None, rendering)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
