#!/usr/bin/env python3
"""
graphml_render_tdm.py - the technical (PostgreSQL TDM) renderer.

Doel: Tekent een technisch datamodel (PostgreSQL TDM) als GraphML en valideert het TDM tegen het schema van de modelworkspace.
Herkomst: entoli-adm, verhuisd op 2026-12-21; besluit van de gebruiker om de GraphML-scripts naar entoli-claude-agents te verplaatsen en workspace-onafhankelijk te maken.
Soort: module
Aanroep: import graphml_render_tdm; convert(doc, source=None), validate_tdm(doc, schema_path=None), review_findings(doc)
Invoer: een geladen TDM-JSON (dict) en optioneel het bronpad voor de sibling-TDM's; het schema is standaard <workspace>/database/schemas/technical-data-model-postgresql.schema.json (--workspace <pad naar de modelworkspace> (anders omgevingsvariabele ENTOLI_MODEL_WORKSPACE, anders de huidige map)).
Uitvoer: GraphML als bytes (convert); review_findings geeft een lijst bevindingen.
Afhankelijkheden: Python 3.11+, jsonschema, graphml_emitter.py, model_visualisation.py
Wijzigt: niets
Levenscyclus: herbruikbaar
Aanroeppunten: create_graphml_diagram.py; tests in entoli-adm/tests en entoli-claude-agents/tests

What a technical data model MEANS when drawn: which table becomes a node, which
foreign key becomes an edge, what role each table is classified into and which
review findings the contract itself raises. See docs/tdm-graphml-mapping.md.
No LDM access, SQL execution or type inference.

The GraphML and yFiles mechanics are not here; they live in
`scripts/graphml_emitter.py`, shared with the conceptual and logical renderers.
The colour vocabulary is shared for the same reason and lives in
`scripts/model_visualisation.py`.

`scripts/create_graphml_diagram.py` is the entry point; this module has none.
"""
from __future__ import annotations

import json
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from graphml_emitter import (  # noqa: E402
    FONT_FAMILY,
    shape_node,
    GRAPHML_NS as G,
    Y_NS as Y,
    add_data,
    add_description,
    close_shape_node,
    declare_graphics_keys,
    declare_key,
    gn,
    new_graph,
    new_root,
    polyline_edge,
    serialise,
    yn,
)
from model_visualisation import (  # noqa: E402
    COLOUR_MEANING,
    PALETTE as TONES,
    TECHNICAL_CLASSES,
    schemas_dir,
)

TDM_SCHEMA_NAME = "technical-data-model-postgresql.schema.json"


def default_schema_path() -> Path:
    """The TDM schema of the model workspace in force (see model_visualisation)."""
    return schemas_dir() / TDM_SCHEMA_NAME


# The roles this renderer classifies a table into, each with the one tone that
# means it across every layer. Both come from the shared vocabulary, so a
# technical diagram can no longer give a colour a meaning a logical diagram
# gives to another colour.
PALETTE = {role: TONES[role]["fill"] for role in TECHNICAL_CLASSES}
MEANINGS = {role: COLOUR_MEANING[role] for role in TECHNICAL_CLASSES}
WIDTH = 620          # horizontal spacing between layout ranks

# TDM fill policy only. The legacy role metadata and shared CDM/LDM palette
# remain unchanged; neither controls this fill classification.
TABLE_FILLS = {
    "junction": "#FFFFFF",
    "reference": TONES["reference"]["fill"],
    "cross-instance-parent": "#F4B8CC",
    "cross-instance-child": "#FCE8EF",
    "without-parents": TONES["parent"]["fill"],
    "remaining": TONES["junction"]["fill"],
}

TABLE_FILL_MEANINGS = {
    "junction": "Junction table; highest priority",
    "reference": "Reference table (ref_ or explicit reference entity)",
    "cross-instance-child": "Contains a modeled code reference to another Logical Instance",
    "cross-instance-parent": "Its attribute is referenced by a child in another Logical Instance; takes priority over child",
    "without-parents": "No outgoing local FK (including self-FKs) or modeled cross-instance code reference",
    "remaining": "All remaining tables",
}


def cross_instance_references(table: dict, instance: str):
    """Explicit relationship-backed code references, not code-shaped names.

    Across Logical Instances the TDM records a code reference as a relationship
    column with referencedAttribute in another model, without a local FK.
    """
    fk_columns = {c for fk in table["foreignKeys"] for c in fk["columns"]}
    for column in table["columns"]:
        source = column.get("source", {})
        ref = source.get("referencedAttribute", {})
        if (source.get("kind") == "relationship" and source.get("relationship")
                and ref.get("model") and ref["model"] != instance
                and column["id"] not in fk_columns):
            yield tuple(ref[k] for k in ("model", "entity", "attribute"))


def table_fill_classes(doc: dict, related_documents=()) -> dict[str, str]:
    """Classify fills in priority order without changing semantic node roles.

    A parent is a target of a child's reference. 'Without parents' means NO
    outgoing FK (including self-FKs) and NO modeled cross-instance code
    reference on this table. Incoming references do not disqualify a root.
    Priority: junction, reference, cross-instance parent, cross-instance child,
    without parents, remaining. A table on both sides uses the parent fill.
    Parents are matched by incoming referencedAttribute provenance, including
    inherited attributes; the table containing the reference is the child.
    Merely owning a code column never establishes an incoming reference.
    A junction/reference child's own fill priority does not suppress its
    outgoing relationship evidence: its external parent can still be pink.
    Local parents do not cancel incoming external references. For example,
    step_model_selection references orchestration_step across instances, so
    orchestration_step is an external parent despite its local specification
    FK. orchestration_step_definition references external agent_intent and
    is referenced by execution; parent priority therefore applies.
    """
    instance = doc["model"]["basedOn"]["model"]
    incoming = set()
    for other in related_documents:
        other_instance = other["model"]["basedOn"]["model"]
        if other_instance != instance:
            for table in other["tables"]:
                incoming.update(cross_instance_references(table, other_instance))
    result = {}
    for table in doc["tables"]:
        source = table["source"]
        attributes = {
            tuple(c["source"]["attribute"][k] for k in ("model", "entity", "attribute"))
            for c in table["columns"]
            if c.get("source", {}).get("kind") in ("attribute", "inherited-attribute")
        }
        if source["kind"] == "relationship" or source.get("entityKind") == "associative":
            category = "junction"
        elif table["name"].startswith("ref_") or source.get("entityKind") == "reference":
            category = "reference"
        elif attributes & incoming:
            category = "cross-instance-parent"
        elif any(cross_instance_references(table, instance)):
            category = "cross-instance-child"
        elif not table["foreignKeys"] and not any(cross_instance_references(table, instance)):
            category = "without-parents"
        else:
            category = "remaining"
        result[table["id"]] = category
    return result


def sibling_tdms(source: Path):
    """Read sibling PostgreSQL TDMs solely as incoming-reference evidence."""
    for path in sorted(source.parent.glob("*.json")):
        if path.resolve() == source.resolve():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ExportError(f"Cannot read TDM colour context {path}: {exc}") from exc
        if doc.get("model", {}).get("target", {}).get("databaseSystem") == "postgresql":
            validate_tdm(doc)
            yield doc

# Compact node geometry. The label font is monospaced, so a line's width
# follows from its character count and a box can be sized to hold its own
# text exactly rather than guessed at.
CHAR_WIDTH = 7.2     # advance width of Courier New at 12pt, in pixels
LINE_HEIGHT = 16
TITLE_HEIGHT = 26
H_PADDING = 12
V_PADDING = 10
MIN_TABLE_WIDTH = 150


class ExportError(ValueError):
    """Invalid input or unavailable validation dependency."""


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def validate_tdm(doc: dict, schema_path=None) -> None:
    """Validate the declared schema, then references needed by this renderer.

    This deliberately does not claim all of the schema's semanticValidation
    annotations, which also require an LDM and a PostgreSQL deployment.
    """
    schema_path = Path(schema_path) if schema_path is not None else default_schema_path()
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError as exc:
        raise ExportError("jsonschema is required: python -m pip install jsonschema") from exc
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(doc),
                    key=lambda e: str(list(e.absolute_path)))
    if errors:
        raise ExportError("Schema validation: " + "; ".join(
            f"{'/'.join(map(str, e.absolute_path)) or '/'}: {e.message}" for e in errors[:8]))

    def fail(message):
        raise ExportError(message)

    def unique(values, context):
        if len(values) != len(set(values)):
            repeated = sorted({str(v) for v in values if values.count(v) > 1})
            fail(f"Duplicate {context}: {', '.join(repeated)}")

    def xml_text(value):
        if isinstance(value, str):
            for c in value:
                n = ord(c)
                if not (n in (9, 10, 13) or 32 <= n <= 0xD7FF or
                        0xE000 <= n <= 0xFFFD or 0x10000 <= n <= 0x10FFFF):
                    fail("Input contains a character forbidden by XML 1.0")
        elif isinstance(value, dict):
            for k, v in value.items():
                xml_text(k)
                xml_text(v)
        elif isinstance(value, list):
            for v in value:
                xml_text(v)
    xml_text(doc)
    all_ids = [t["id"] for t in doc["tables"]]
    all_ids += [d["id"] for d in doc["specializationDecisions"]]
    tables = {t["id"]: t for t in doc["tables"]}
    # A table without `schema` leaves its placement to the implementer. All
    # such tables share one namespace, and none may take a name that a table
    # of an explicitly stated schema carries: the implementer may place both
    # in that schema.
    unique([(t.get("schema"), t["name"]) for t in doc["tables"]], "table name")
    qualified_names = {t["name"]: t["schema"] for t in doc["tables"] if "schema" in t}
    for t in doc["tables"]:
        if "schema" not in t and t["name"] in qualified_names:
            fail(f"Table name {t['name']} has no schema and equals "
                 f"{qualified_names[t['name']]}.{t['name']}; the implementer may place "
                 "both in one schema")
    for t in doc["tables"]:
        columns = {c["id"]: c for c in t["columns"]}
        unique([c["id"] for c in t["columns"]], f"column ID in {t['id']}")
        unique([c["name"] for c in t["columns"]], f"column name in {t['id']}")
        constraints = [t["primaryKey"]] + t["uniqueConstraints"] + t["foreignKeys"] + t["checkConstraints"]
        unique([c["name"] for c in constraints], f"constraint name in {t['id']}")
        all_ids += [c["id"] for c in constraints + t["indexes"]]
        for obj in constraints + t["indexes"]:
            ids = obj.get("columns", [k["column"] for k in obj.get("keys", [])])
            unique(ids, f"key column in {obj['id']}")
            if not set(ids) <= columns.keys():
                fail(f"Unknown column in {obj['id']}")
        if any(columns[c]["nullable"] for c in t["primaryKey"]["columns"]):
            fail(f"Nullable primary-key column in {t['id']}")
        for fk in t["foreignKeys"]:
            target = tables.get(fk["target"]["table"])
            if target is None:
                fail(f"Unknown FK target table in {fk['id']}")
            target_cols = {c["id"]: c for c in target["columns"]}
            ids = fk["target"]["columns"]
            if not set(ids) <= target_cols.keys() or len(ids) != len(fk["columns"]):
                fail(f"Invalid FK column pairing in {fk['id']}")
            eligible = [k["columns"] for k in [target["primaryKey"]] + target["uniqueConstraints"]
                        if k["timing"] == "not-deferrable"]
            eligible += [[k["column"] for k in idx["keys"]] for idx in target["indexes"] if idx["unique"]]
            if set(ids) not in [set(k) for k in eligible]:
                fail(f"FK target lacks eligible non-deferrable unique key: {fk['id']}")
    unique(all_ids, "document-wide model-element ID")
    check_physical_names(doc, fail, unique)

    decisions = {d["id"]: d for d in doc["specializationDecisions"]}
    for d in decisions.values():
        t = tables.get(d["targetTable"])
        if (t is None or t["source"].get("entity") != d["subtype"]
                or t["source"]["kind"] != "concrete-subtype"):
            fail(f"Invalid specialization target in {d['id']}")
        if any(t2["source"].get("entity") == d["supertype"] for t2 in tables.values()):
            fail(f"Non-materialized supertype has a table: {d['id']}")
        cols = {c["id"]: c for c in t["columns"]}
        for mapping in d["inheritedAttributes"]:
            if not set(mapping["columns"]) <= cols.keys():
                fail(f"Unknown inherited column in {d['id']}")
            if any(cols[c]["source"].get("attribute") != mapping["source"] or
                   cols[c]["source"].get("specializationDecision") != d["id"]
                   for c in mapping["columns"]):
                fail(f"Inconsistent inherited provenance in {d['id']}")
        for mapping in d["inheritedRelationships"]:
            for ref in mapping["foreignKeys"]:
                owner = tables.get(ref["table"], {})
                found = next((fk for fk in owner.get("foreignKeys", []) if fk["id"] == ref["foreignKey"]), None)
                if found is None or found["source"] != mapping["source"]:
                    fail(f"Invalid inherited FK in {d['id']}")
    for t in tables.values():
        if t["source"]["kind"] == "concrete-subtype" and not any(d["targetTable"] == t["id"] for d in decisions.values()):
            fail(f"Missing specialization decision for {t['id']}")
        for c in t["columns"]:
            ref = c["source"].get("specializationDecision")
            if ref and (ref not in decisions or decisions[ref]["targetTable"] != t["id"]):
                fail(f"Invalid column specialization decision: {t['id']}/{c['id']}")


PHYSICAL_NAME = {
    "primaryKey": re.compile(r"^PK_(?P<table>[1-5][0-9]{2})$"),
    "uniqueConstraints": re.compile(r"^UC_(?P<table>[1-5][0-9]{2})_(?P<seq>[0-9]{2})$"),
    "checkConstraints": re.compile(r"^CK_(?P<table>[1-5][0-9]{2})_(?P<seq>[0-9]{2})$"),
    "indexes": re.compile(r"^IX_(?P<table>[1-5][0-9]{2})_(?P<seq>[0-9]{2})$"),
}
FOREIGN_KEY_NAME = re.compile(
    r"^FK_(?P<child>[1-5][0-9]{2})_(?P<parent>[1-5][0-9]{2})_(?P<seq>[0-9]{2})$")
POSTGRES_IDENTIFIER_BYTES = 63


def check_physical_names(doc: dict, fail, unique) -> None:
    """The naming convention, checked against the codes it is built from.

    The schema states the shape of a name. What it cannot state is that the
    code inside the name is the code of the table the constraint belongs to,
    or that a foreign key names its own child and its own parent. That is
    checked here, together with uniqueness within the PostgreSQL namespace a
    name lives in and the identifier length PostgreSQL will accept.
    """
    codes = {t["id"]: t["code"] for t in doc["tables"]}
    per_schema = {}
    for t in doc["tables"]:
        code = t["code"]
        seen_seq = {}
        for group, pattern in PHYSICAL_NAME.items():
            elements = [t[group]] if group == "primaryKey" else t[group]
            for element in elements:
                match = pattern.match(element["name"])
                if match is None:
                    fail(f"Physical name does not follow the convention: {element['name']}")
                if int(match.group("table")) != code:
                    fail(f"{element['name']} names table {match.group('table')}, "
                         f"but belongs to table {code}")
                if "seq" in match.groupdict():
                    key = (group, code)
                    if match.group("seq") in seen_seq.get(key, set()):
                        fail(f"Repeated sequence in {element['name']}")
                    seen_seq.setdefault(key, set()).add(match.group("seq"))
                per_schema.setdefault(t.get("schema"), []).append(element["name"])
        for fk in t["foreignKeys"]:
            match = FOREIGN_KEY_NAME.match(fk["name"])
            if match is None:
                fail(f"Foreign key name does not follow the convention: {fk['name']}")
            if int(match.group("child")) != code:
                fail(f"{fk['name']} names child {match.group('child')}, but is on table {code}")
            parent = codes.get(fk["target"]["table"])
            if parent is None or int(match.group("parent")) != parent:
                fail(f"{fk['name']} names parent {match.group('parent')}, "
                     f"but references table {parent}")
            per_schema.setdefault(t.get("schema"), []).append(fk["name"])
    for schema, names in per_schema.items():
        where = f"schema {schema}" if schema is not None else "the tables without a schema"
        unique(names, f"constraint name in {where}")
        if schema is None:
            # The implementer may place unqualified tables in a stated schema.
            for other, taken in per_schema.items():
                if other is not None:
                    unique(names + [n for n in taken if n in names],
                           f"constraint name shared by the tables without a schema and schema {other}")
        for name in names:
            if len(name.encode("utf-8")) > POSTGRES_IDENTIFIER_BYTES:
                fail(f"Identifier exceeds the PostgreSQL {POSTGRES_IDENTIFIER_BYTES}-byte "
                     f"limit: {name}")


def classify_tables(doc: dict) -> dict[str, tuple[str, str]]:
    parents = {fk["target"]["table"] for t in doc["tables"] for fk in t["foreignKeys"]
               if fk["target"]["table"] != t["id"]}
    result = {}
    for t in doc["tables"]:
        source = t["source"]
        if source.get("entityKind") == "reference":
            value = ("reference", "source.entityKind=reference")
        elif source["kind"] == "relationship" or source.get("entityKind") == "associative":
            value = ("junction", "source.kind=relationship" if source["kind"] == "relationship"
                     else "source.entityKind=associative")
        elif t["id"] in parents:
            value = ("parent", "target of a declared non-self FK; no inheritance assertion")
        else:
            value = ("ordinary", "no explicit reference/association role or incoming non-self FK")
        result[t["id"]] = value
    return result


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qualified(t: dict) -> str:
    """Schema-qualified only where the TDM states a schema; never a default."""
    if "schema" in t:
        return quote(t["schema"]) + "." + quote(t["name"])
    return quote(t["name"])


def postgres_type(dtype: dict) -> str:
    base = dtype["base"]
    params = ""
    if "length" in dtype:
        params = f"({dtype['length']})"
    elif "precision" in dtype:
        params = f"({dtype['precision']}" + (f",{dtype['scale']}" if "scale" in dtype else "") + ")"
    suffix = " WITHOUT TIME ZONE" if base in ("timestamp", "time") else ""
    if base == "timestamptz":
        base, suffix = "timestamp", " WITH TIME ZONE"
    return base + params + suffix


def review_findings(doc: dict) -> list[str]:
    findings = ["Logical cardinalities and PostgreSQL deployment version are not represented by this TDM contract."]
    for t in sorted(doc["tables"], key=lambda t: t["id"]):
        for c in t["columns"]:
            if c["source"]["kind"] == "relationship" and not any(
                c["id"] in fk["columns"] and fk["source"] == c["source"]["relationship"] for fk in t["foreignKeys"]
            ):
                findings.append(f"Relationship column without a declared matching FK (possibly an intentional external-code reference): {t['id']}/{c['id']}")
        named = ([("schema", t["schema"])] if "schema" in t else []) + [("table", t["name"])]
        named += [("column", c["name"]) for c in t["columns"]]
        named += [("constraint/index", c["name"]) for c in [t["primaryKey"]] + t["uniqueConstraints"] + t["foreignKeys"] + t["checkConstraints"] + t["indexes"]]
        for kind, name in named:
            if len(name.encode("utf-8")) > 63:
                findings.append(f"Identifier exceeds usual PostgreSQL 63-byte limit ({kind}, {t['id']}): {name}")
    return findings


def wrap_lines(rows: list[str], width: int = 78) -> list[str]:
    return [line for row in rows for part in (row.splitlines() or [""])
            for line in (textwrap.wrap(part, width=width, subsequent_indent="    ",
                                      replace_whitespace=False, drop_whitespace=True) or [""])]


@dataclass
class TableNode:
    id: str
    table: dict
    role: str
    reason: str
    title: str
    rows: list[str]
    x: float = 0
    y: float = 0
    width: float = WIDTH
    height: float = 0


@dataclass
class ForeignKeyEdge:
    id: str
    source: str
    target: str
    fk: dict
    pairs: list[dict]
    label: str
    description: str


@dataclass
class ReviewGraph:
    document: dict
    nodes: list[TableNode]
    edges: list[ForeignKeyEdge]
    findings: list[str]


def build_graph(doc: dict, roles: dict, full_labels: bool = False) -> ReviewGraph:
    tables = {t["id"]: t for t in doc["tables"]}
    numbers = {t["id"]: {c["id"]: f"C{i}" for i, c in enumerate(t["columns"], 1)} for t in tables.values()}
    nodes, edges = [], []
    for t in sorted(tables.values(), key=lambda t: (t.get("schema", ""), t["name"], t["id"])):
        role, reason = roles[t["id"]]

        # The node answers one question: which columns does this table have,
        # and of what type? Everything else the contract states — the schema,
        # the constraint names and their options, the referential actions, the
        # table's classification and the review notes — is in the TDM and in
        # the graph data, and repeating it here made the diagram unreadable.
        # What a foreign key points at is carried by the edge, which is where
        # it is visible as a relation rather than as text.
        #
        #     <role>  <column name>  <type>
        #
        # A role is read from the constraint that states it, never inferred
        # from a name or a type. A column that is part of both the primary key
        # and a foreign key holds both roles and says so.
        fkcols = {c for fk in t["foreignKeys"] for c in fk["columns"]}
        cells = []
        for c in t["columns"]:
            roles_of = [tag for tag, present in
                        [("PK", c["id"] in t["primaryKey"]["columns"]),
                         ("FK", c["id"] in fkcols)] if present]
            cells.append(("/".join(roles_of) or "--", c["name"],
                          postgres_type(c["dataType"])))
        role_width = max((len(r) for r, _, _ in cells), default=2)
        name_width = max((len(n) for _, n, _ in cells), default=0)
        rows = [f"{r:<{role_width}}  {n:<{name_width}}  {d}" for r, n, d in cells]

        for fk in sorted(t["foreignKeys"], key=lambda f: f["id"]):
            target = tables[fk["target"]["table"]]
            tc = {c["id"]: c for c in target["columns"]}
            sc = {c["id"]: c for c in t["columns"]}
            pairs = [{"sourceId": a, "sourceName": sc[a]["name"],
                      "targetId": b, "targetName": tc[b]["name"]}
                     for a, b in zip(fk["columns"], fk["target"]["columns"])]
            detail = (f"{fk['name']}: {t['name']} "
                      f"({', '.join(p['sourceName'] for p in pairs)}) -> {target['name']} "
                      f"({', '.join(p['targetName'] for p in pairs)})")
            actions = (f"DELETE {fk['onDelete']}; UPDATE {fk['onUpdate']}; "
                       f"MATCH {fk['match']}; {fk['timing']}")
            # The physical name the TDM gives the key, which is short by
            # construction and says which tables it joins.
            label = "\n".join(wrap_lines([detail], 60)) if full_labels else fk["name"]
            edges.append(ForeignKeyEdge("f_" + fk["id"], "t_" + t["id"], "t_" + target["id"],
                                        fk, pairs, label, detail + "\n" + actions))

        title = t["name"]
        node = TableNode("t_" + t["id"], t, role, reason, title, rows)
        # Sized to what it now holds: the wider of the title and the widest
        # column line, and one line per column.
        widest = max([len(title)] + [len(r) for r in rows] or [0])
        node.width = max(MIN_TABLE_WIDTH, widest * CHAR_WIDTH + 2 * H_PADDING)
        node.height = TITLE_HEIGHT + len(rows) * LINE_HEIGHT + 2 * V_PADDING
        nodes.append(node)
    graph = ReviewGraph(doc, nodes, sorted(edges, key=lambda e: e.id), review_findings(doc))
    layout(graph)
    return graph


def layout(graph: ReviewGraph) -> None:
    """Dependency ranks after deterministic strongly-connected-component collapse."""
    adjacency = {n.id: [] for n in graph.nodes}
    for e in graph.edges:
        adjacency[e.source].append(e.target)
    index, low, stack, active, components = {}, {}, [], set(), []

    def visit(v):
        index[v] = low[v] = len(index)
        stack.append(v)
        active.add(v)
        for w in sorted(set(adjacency[v])):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in active:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            component = []
            while True:
                w = stack.pop()
                active.remove(w)
                component.append(w)
                if w == v:
                    break
            components.append(component)
    for v in adjacency:
        if v not in index:
            visit(v)
    owner = {v: i for i, comp in enumerate(components) for v in comp}
    ranks = {}

    def rank(i):
        if i not in ranks:
            deps = {owner[w] for v in components[i] for w in adjacency[v] if owner[w] != i}
            ranks[i] = max((rank(j) + 1 for j in sorted(deps)), default=0)
        return ranks[i]
    levels = {}
    for n in graph.nodes:
        levels.setdefault(rank(owner[n.id]), []).append(n)
    heights = {r: sum(n.height + 60 for n in nodes) - 60 for r, nodes in levels.items()}
    maximum = max(heights.values(), default=0)
    for r, nodes in sorted(levels.items()):
        y = (maximum - heights[r]) / 2
        for n in nodes:
            n.x, n.y = r * (WIDTH + 220), y
            y += n.height + 60


def tag(ns, name):
    """Namespaced tag. Kept so the shapes below read as one expression."""
    return gn(name) if ns == G else yn(name)


def data(parent, key, value):
    add_data(parent, key, value)


def node_graphics(parent, n, fill=None):
    tone = {"fill": fill or PALETTE.get(n.role, "#FFFFFF"), "stroke": "#546E7A"}
    shape = shape_node(parent, tone,
                       {k: str(getattr(n, k)) for k in ("x", "y", "width", "height")},
                       key_id="ng", border_width="1.0")
    title_height = len(n.title.splitlines()) * TITLE_HEIGHT
    labels = [(n.title, 10, "14", "bold"),
              ("\n".join(n.rows), title_height + 18, "11", "plain")]
    for text, y, font_size, style in labels:
        label = ET.SubElement(shape, tag(Y, "NodeLabel"), {
            "alignment": "left", "autoSizePolicy": "content", "fontFamily": FONT_FAMILY,
            "fontSize": font_size, "fontStyle": style, "textColor": "#17212B",
            "visible": "true", "modelName": "custom", "x": "10", "y": str(y),
            "width": str(n.width - 20), "height": str(len(text.splitlines()) * (TITLE_HEIGHT if style == "bold" else LINE_HEIGHT))})
        label.text = text
        # Use yEd's built-in internal label model. Complex serialized label
        # model objects are accepted by the XSD but rejected by some yEd
        # desktop versions during deserialization.
        label.set("modelName", "internal")
        label.set("modelPosition", "t" if style == "bold" else "c")
        label.attrib.pop("x", None)
        label.attrib.pop("y", None)
    close_shape_node(shape)


def edge_graphics(parent, edge, nodes, edges):
    line = polyline_edge(parent, key_id="eg", line_colour="#607D8B")
    a, b = nodes[edge.source], nodes[edge.target]
    def port_offset(relevant, node):
        ordered = sorted(relevant, key=lambda e: e.id)
        spacing = min(24, (node.height - 40) / max(1, len(ordered) - 1))
        return (ordered.index(edge) - (len(ordered) - 1) / 2) * spacing
    sy = port_offset([e for e in edges if e.source == edge.source], a)
    ty = port_offset([e for e in edges if e.target == edge.target], b)
    if a.x != b.x:
        sign = -1 if a.x > b.x else 1
        sx, tx = sign * a.width / 2, -sign * b.width / 2
        source_x, target_x = a.x + a.width / 2 + sx, b.x + b.width / 2 + tx
        if abs(a.x - b.x) > WIDTH + 220:
            # A long edge must not run through tables in intermediate ranks.
            lane = max(n.y + n.height for n in nodes.values()) + 60 + edges.index(edge) * 24
            bends = [(source_x + sign * 60, a.y + a.height / 2 + sy),
                     (source_x + sign * 60, lane), (target_x - sign * 60, lane),
                     (target_x - sign * 60, b.y + b.height / 2 + ty)]
        else:
            middle = (source_x + target_x) / 2 + sy / 3
            bends = [(middle, a.y + a.height / 2 + sy), (middle, b.y + b.height / 2 + ty)]
    else:
        sx, tx = a.width / 2, b.width / 2
        if edge.source == edge.target:
            sy, ty = -15, 15
        right = max(a.x + a.width, b.x + b.width) + 70 + edges.index(edge) * 12
        bends = [(right, a.y + a.height / 2 + sy), (right, b.y + b.height / 2 + ty)]
    # The route is written ahead of the line style the emitter already wrote,
    # which is the order yEd reads a PolyLineEdge in.
    path = ET.Element(tag(Y, "Path"), {"sx": str(sx), "sy": str(sy), "tx": str(tx), "ty": str(ty)})
    for x, y in bends:
        ET.SubElement(path, tag(Y, "Point"), {"x": str(x), "y": str(y)})
    line.insert(0, path)
    ET.SubElement(line, tag(Y, "EdgeLabel"), {"alignment": "center", "fontFamily": "Dialog", "fontSize": "10",
        "textColor": "#263238", "backgroundColor": "#FFFFFF", "modelName": "six_pos", "modelPosition": "shead",
        "preferredPlacement": "source", "visible": "true"}).text = edge.label
    ET.SubElement(line, tag(Y, "BendStyle"), {"smoothed": "false"})


def serialize_graphml(graph: ReviewGraph, styled: bool = True, fill_classes=None) -> bytes:
    if fill_classes is None:
        fill_classes = table_fill_classes(graph.document)
    root = new_root()
    keys = [("document", "graph", "semantic.document"), ("findings", "graph", "derived.reviewFindings"),
            ("legend", "graph", "presentation.legend"), ("table", "node", "semantic.table"),
            ("schema", "node", "semantic.schema"), ("name", "node", "semantic.name"),
            ("role", "node", "derived.role"), ("reason", "node", "derived.roleReason"),
            ("kind", "node", "presentation.kind"), ("label", "node", "label"),
            ("fk", "edge", "semantic.foreignKey"), ("pairs", "edge", "semantic.columnPairs"),
            ("elabel", "edge", "label")]
    for key, scope, name in keys:
        declare_key(root, key, scope, attr_name=name)
    if styled:
        declare_graphics_keys(root, node_key="ng", edge_key="eg")
    g = new_graph(root, graph_id="tdm")
    add_description(g, graph.document["model"]["name"]
                    + " | PostgreSQL TDM review; arrows reference FK targets")
    data(g, "document", packed(graph.document))
    data(g, "findings", packed(graph.findings))
    data(g, "legend", packed({r: {"colour": colour, "meaning": TABLE_FILL_MEANINGS[r]}
                             for r, colour in TABLE_FILLS.items()}))
    for n in graph.nodes:
        node = ET.SubElement(g, tag(G, "node"), {"id": n.id})
        add_description(node, n.table["definition"])
        # `schema` is written only where the TDM states one; its absence means
        # the placement is left to the implementer, not that it is `public`.
        for key, value in [("table", packed(n.table)), ("schema", n.table.get("schema")), ("name", n.table["name"]),
                           ("role", n.role), ("reason", n.reason), ("kind", "table"),
                           ("label", n.title + "\n" + "\n".join(n.rows))]:
            if value is not None:
                data(node, key, value)
        if styled:
            node_graphics(node, n, TABLE_FILLS[fill_classes[n.table["id"]]])
    # No drawn legend. This document used to carry one disconnected
    # presentation node above the tables. It reserved a band 260 units high
    # that a reader had to scroll past, and it said what the nodes now show
    # for themselves. The explanation of the role colours stays where a tool
    # can read it, as the graph-level `legend` datum written above: that is
    # data, not a drawn box, and it occupies nothing on the canvas.
    nodes = {n.id: n for n in graph.nodes}
    for e in graph.edges:
        edge = ET.SubElement(g, tag(G, "edge"), {"id": e.id, "source": e.source, "target": e.target})
        add_description(edge, e.description)
        data(edge, "fk", packed(e.fk))
        data(edge, "pairs", packed(e.pairs))
        data(edge, "elabel", e.label)
        if styled:
            edge_graphics(edge, e, nodes, graph.edges)
    return serialise(root)


def convert(doc: dict, *, styled: bool = True, full_labels: bool = False,
            schema_path=None, source: Path | None = None, related_documents=()) -> bytes:
    validate_tdm(doc, schema_path)
    context = sibling_tdms(source) if source is not None else related_documents
    fills = table_fill_classes(doc, context)
    return serialize_graphml(build_graph(doc, classify_tables(doc), full_labels), styled, fills)
