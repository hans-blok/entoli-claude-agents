#!/usr/bin/env python3
"""
graphml_render_model.py - the conceptual and logical renderers.

Doel: Tekent een conceptueel model (CDM) en een logisch datamodel (LDM, Barker-notatie) als GraphML-boom.
Herkomst: entoli-adm, verhuisd op 2026-12-21; besluit van de gebruiker om de GraphML-scripts naar entoli-claude-agents te verplaatsen en workspace-onafhankelijk te maken.
Soort: module
Aanroep: import graphml_render_model; render_logical_data_model(doc, models), render_conceptual_model(doc), layout_logical(root)
Invoer: een geladen JSON-model (dict) en de sibling-submodellen (dict); de grenslogica (end_model, is_cross_instance) wordt geladen uit <workspace>/scripts/ldm_boundary.py (--workspace <pad naar de modelworkspace> (anders omgevingsvariabele ENTOLI_MODEL_WORKSPACE, anders de huidige map)).
Uitvoer: een ElementTree-wortel die graphml_emitter.serialise tot GraphML omzet.
Afhankelijkheden: Python 3.11+, graphml_emitter.py, model_visualisation.py, ldm_boundary.py uit de modelworkspace
Wijzigt: niets
Levenscyclus: herbruikbaar
Aanroeppunten: create_graphml_diagram.py; tests in entoli-adm/tests en entoli-claude-agents/tests

What a conceptual model and a logical data model MEAN when drawn: which node
exists, which edge exists, what each one is labelled with, and which colour
class each entity carries. The GraphML and yFiles mechanics this renders into
are not here; they live in `scripts/graphml_emitter.py`, shared with the
technical renderer so that the two can no longer drift apart on namespace,
styling or serialisation. The colour vocabulary is shared for the same reason
and lives in `scripts/model_visualisation.py`, together with schema discovery
and the rule that decides where a diagram is written.

`scripts/create_graphml_diagram.py` is the entry point; this module has none.

Nothing is inferred. A node exists for a declared entity or business object,
and - in a logical model - for an entity of another Logical Instance that a
declared relationship end names, and for nothing else; an edge exists for a
declared relationship, for a declared specialization, and for nothing else.
For logical models, relationship source, target and cardinalities are rendered
exactly as the LDM declares them.

A relationship end whose `model` names another sub-model reaches an entity that
sub-model owns. That entity is not part of this model and is not turned into
one: it is drawn as a boundary node - pink, dashed, without attributes, labelled
with its name and the Logical Instance that owns it - so that the relationship
stays visible and its far end stays identifiable. Its name is read from the
owning model when that model is at hand; otherwise the end's own entity id is
shown. Every node, local or boundary, carries the model that owns it as graph
data. An attribute that holds an external reference to an entity in another
Logical Instance is NOT read as a relationship, so no edge is drawn for it. The
source file is never modified, and no language model takes any part in the
transformation, colouring included.

Renders:
  - logical-data-model.schema.json -> entities as nodes, relationships as edges
  - conceptual-model.schema.json   -> business objects as nodes, relationships as edges
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from graphml_emitter import (  # noqa: E402
    FONT_FAMILY,
    add_data,
    close_shape_node,
    declare_graphics_keys,
    declare_key,
    gn,
    new_graph,
    new_root,
    polyline_edge,
    shape_node,
    yn,
)
from model_visualisation import (  # noqa: E402
    CDM_ROLES,
    CLASS_EXTERNAL,
    COLOUR_MEANING,
    LDM_ROLES,
    PALETTE,
    TransformError,
    colour_class,
    load_ldm_boundary,
    source_entities,
)


def end_model(end: dict, home: str) -> str:
    """`ldm_boundary.end_model` of the model workspace in force."""
    return load_ldm_boundary().end_model(end, home)


def is_cross_instance(end: dict, home: str) -> bool:
    """`ldm_boundary.is_cross_instance` of the model workspace in force."""
    return load_ldm_boundary().is_cross_instance(end, home)


# Semantic keys, declared once. Every one of them carries a fact the source
# model states; none of them carries a rendering decision.
GRAPH_KEYS = [
    ("d_model", "model"),
    ("d_notation", "notation"),
    ("d_legend", "legend"),
]
# A level declares only the keys it writes. The conceptual layer states no
# attributes and no identifiers, so its document announces none: a reader who
# finds no such key knows the layer does not carry the fact, rather than
# finding an empty one and having to wonder.
CDM_NODE_KEYS = [
    ("d_label", "label"),
    ("d_role", "role"),
    ("d_definition", "definition"),
]
CDM_EDGE_KEYS = [
    ("d_e_label", "label"),
    ("d_relation_type", "relation_type"),
    ("d_cardinality", "cardinality"),
    ("d_e_definition", "definition"),
]
LDM_NODE_KEYS = CDM_NODE_KEYS + [
    ("d_owning_model", "owning_model"),
    ("d_kind", "kind"),
    ("d_derived_from", "derived_from"),
    ("d_specialization", "specialization"),
    ("d_attributes", "attributes"),
    ("d_identifiers", "identifiers"),
]
LDM_EDGE_KEYS = CDM_EDGE_KEYS + [
    ("d_roles", "roles"),
]


def _skeleton(model: str, notation: str, roles,
              node_keys, edge_keys) -> Tuple[ET.Element, ET.Element]:
    """The empty document, its keys, and the legend of this model level.

    The legend is graph data rather than a colour convention the reader has to
    know: it states, for this layer only, what each role means and which tone
    carries it. The same tone may carry a different role one layer down; the
    role is never ambiguous because it is written out per node as `d_role`.
    """
    root = new_root()
    for key_id, name in GRAPH_KEYS:
        declare_key(root, key_id, "graph", attr_name=name)
    for key_id, name in node_keys:
        declare_key(root, key_id, "node", attr_name=name)
    for key_id, name in edge_keys:
        declare_key(root, key_id, "edge", attr_name=name)
    declare_graphics_keys(root)
    graph = new_graph(root)
    add_data(graph, "d_model", model)
    add_data(graph, "d_notation", notation)
    add_data(graph, "d_legend", json.dumps(
        {role: {"colour": PALETTE[role]["fill"], "meaning": COLOUR_MEANING[role]}
         for role in roles},
        ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return root, graph


def _data(parent: ET.Element, key_id: str, text: str) -> None:
    add_data(parent, key_id, text, skip_empty=True)


# Node typography and geometry. The label font is monospaced, which is what
# makes the box size calculable at all: with a fixed advance width per character
# the width a line needs follows from its character count, so a box can be sized
# to hold its own text exactly rather than guessed at. Courier New at 11pt is the
# form this repository's earlier GraphML generation used, and it is kept.
FONT_SIZE = "11"
CHAR_WIDTH = 6.6      # advance width of Courier New at 11pt, in pixels
LINE_HEIGHT = 14
H_PADDING = 14        # left plus right inner margin
V_PADDING = 12
HEADER_PAD = 10
MIN_NODE_WIDTH = 200


def _node_label(title: str, rows: List[str]) -> str:
    """Entity name, a rule the width of the widest line, then the attributes."""
    if not rows:
        return title
    width = max(len(title), max(len(r) for r in rows))
    return "\n".join([title, "─" * width] + rows)


def _styled_node(graph: ET.Element, node_id: str, label: str,
                 tone: Dict[str, str], border: str = "line") -> ET.Element:
    node = ET.SubElement(graph, gn("node"))
    node.set("id", node_id)

    # Deterministic geometry, derived from the label the node actually carries:
    # the width from its longest line, the height from its line count. Every box
    # therefore holds its own text, whatever the model puts in it.
    lines = label.splitlines() or [""]
    longest = max(len(line) for line in lines)
    shape = shape_node(node, tone, {
        "x": "0",
        "y": "0",
        "width": f"{max(MIN_NODE_WIDTH, longest * CHAR_WIDTH + H_PADDING):.1f}",
        "height": f"{V_PADDING + HEADER_PAD + len(lines) * LINE_HEIGHT:.1f}",
    })
    if border != "line":
        shape.find(yn("BorderStyle")).set("type", border)
    lbl = ET.SubElement(shape, yn("NodeLabel"))
    lbl.set("alignment", "left")
    lbl.set("fontFamily", FONT_FAMILY)
    lbl.set("fontSize", FONT_SIZE)
    lbl.set("autoSizePolicy", "content")
    lbl.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    lbl.text = label
    close_shape_node(shape)
    return node


def _styled_edge(graph: ET.Element, edge_id: str, src: str, tgt: str, label: str,
                 arrows: Tuple[str, str] = ("none", "standard")) -> ET.Element:
    edge = ET.SubElement(graph, gn("edge"))
    edge.set("id", edge_id); edge.set("source", src); edge.set("target", tgt)
    pl = polyline_edge(edge, arrows=arrows)
    if label:
        el = ET.SubElement(pl, yn("EdgeLabel"))
        el.text = label
    return edge


# ── Barker notation ──────────────────────────────────────────────────────────
#
# Barker (Barker/Ellis) marks each relationship end with a crow's foot for
# "many" and a single bar for "one", and distinguishes mandatory from optional.
# In Barker on paper that distinction is drawn as a solid versus a dashed HALF
# of the line. GraphML cannot express that: an edge carries one <y:LineStyle>
# for its whole length. yEd's crow's-foot arrow types encode the same fact at
# the end instead, which is the conventional substitute and loses no meaning.
# The line therefore stays solid under this notation, deliberately.
#
# Each end's cardinality states how many instances of THAT end take part for
# one instance at the opposite end, so the arrow belongs to the end whose
# cardinality it renders.

BARKER_ARROW: Dict[str, str] = {
    "exactly-one":  "crows_foot_one_mandatory",
    "zero-or-one":  "crows_foot_one_optional",
    "one-or-more":  "crows_foot_many_mandatory",
    "zero-or-more": "crows_foot_many_optional",
}


# Short forms of the logical data type vocabulary, for the attribute lines of a
# node. One mapping, used by both notations, so that a type is written the same
# way wherever it appears. It shortens the widest lines and therefore the boxes,
# without dropping a fact: the full type stays in the node's `attributes` data
# key, and the vocabulary itself is closed, so every short form is reversible.
# A type the mapping does not cover is written out in full rather than guessed at.
TYPE_ABBREVIATION = {
    "string": "str",
    "integer": "int",
    "decimal": "dec",
    "boolean": "bool",
    "date": "date",
    "datetime": "dttm",
    "time": "time",
    "duration": "dur",
    "uri": "uri",
    "uuid": "uuid",
}


def _short_type(data_type: str) -> str:
    return TYPE_ABBREVIATION.get(data_type, data_type)


def _barker_attribute(name: str, data_type: str, required: bool,
                      primary: bool, alternate: bool) -> str:
    """One attribute line in Barker's marker convention.

    `#` primary identifier, `(#)` alternate identifier, `*` mandatory,
    `o` optional. The logical data type is kept after the name: Barker on
    paper omits it, but dropping it here would discard a fact the model
    states, so it is appended rather than lost.
    """
    if primary:
        marker = "#"
    elif alternate:
        marker = "(#)"
    elif required:
        marker = "*"
    else:
        marker = "o"
    return f"{marker} {name} : {_short_type(data_type)}"


# ── layout ───────────────────────────────────────────────────────────────────
#
# The renderers place every node at the origin. A deterministic grid is applied
# afterwards, so that an opened file is readable before any layout algorithm is
# run in the viewer. Column widths and row heights follow the actual node sizes,
# so nodes never overlap whatever their content. This carries no meaning: it is
# a starting position, and re-laying out in the viewer discards it harmlessly.

GRID_COLS = 6
GRID_X_GAP = 80
GRID_Y_GAP = 70


def layout_logical(root: ET.Element) -> None:
    """Barker relationships read best on a grid with orthogonal edge routes.

    The entities of this model fill the grid first. Boundary nodes - entities
    another Logical Instance owns - start on a row of their own below them, so
    the diagram shows at a glance which boxes belong to this model and which
    lie outside it.
    """
    _layout_grid(root, _is_boundary_node)
    _route_orthogonal(root)


def layout_conceptual(root: ET.Element) -> None:
    """A conceptual graph carries few, short nodes; the same grid suffices."""
    _layout_grid(root)
    _route_orthogonal(root)


def _is_boundary_node(node: ET.Element) -> bool:
    for data in node.findall(gn("data")):
        if data.get("key") == "d_role" and data.text == CLASS_EXTERNAL:
            return True
    return False


def _geometry(node: ET.Element):
    return node.find(f"./{gn('data')}/{yn('ShapeNode')}/{yn('Geometry')}")


def _layout_grid(root: ET.Element, starts_band=None) -> None:
    """Place the nodes on a grid, in document order.

    `starts_band` marks the nodes that begin a band of their own: the first of
    them starts a new row, and they follow one another from there. Column
    widths and row heights follow the actual node sizes, so nodes never
    overlap whatever their content.
    """
    nodes = [n for n in root.iter(gn("node")) if _geometry(n) is not None]
    if not nodes:
        return
    cols = min(GRID_COLS, len(nodes))

    # Grid slot of every node: a band starts at the first column of a new row.
    slots = []
    index = 0
    in_band = False
    for node in nodes:
        if starts_band is not None and not in_band and starts_band(node):
            in_band = True
            if index % cols:
                index += cols - index % cols
        slots.append(index)
        index += 1
    rows = (max(slots) // cols) + 1

    sizes = [(float(_geometry(n).get("width", 0)), float(_geometry(n).get("height", 0)))
             for n in nodes]
    col_w = [0.0] * cols
    row_h = [0.0] * rows
    for slot, (w, h) in zip(slots, sizes):
        col_w[slot % cols] = max(col_w[slot % cols], w)
        row_h[slot // cols] = max(row_h[slot // cols], h)

    x_at = [sum(col_w[:c]) + GRID_X_GAP * c for c in range(cols)]
    y_at = [sum(row_h[:r]) + GRID_Y_GAP * r for r in range(rows)]

    for node, slot in zip(nodes, slots):
        geometry = _geometry(node)
        geometry.set("x", f"{x_at[slot % cols]:.1f}")
        geometry.set("y", f"{y_at[slot // cols]:.1f}")


def _route_orthogonal(root: ET.Element) -> None:
    """Give every edge a right-angled route instead of a diagonal one.

    GraphML cannot ask a viewer to run a layout algorithm — yEd applies its own
    only on command. What a file can carry is the ports and bend points of each
    edge, so that is what is written here. A route never runs through a box:

    * horizontal runs lie in the channels between rows, vertical runs that
      pass a row lie in the gaps between columns;
    * an edge between neighbouring rows, or between two boxes of one row that
      are not neighbours, bends twice in the one channel it needs;
    * an edge that passes one or more rows leaves through the channel next to
      its source, runs along the column gap next to its target, and enters
      through the channel next to its target;
    * edges that share a node side get ports of their own, spread over that
      side, and edges that share a channel or a gap get a lane of their own in
      it, so no two routes lie on top of each other.

    Boxes that are neighbours in one row, or directly above one another, are
    joined by a straight line. Running Orthogonal in the viewer replaces all of
    this and loses nothing, because the routing carries no meaning — it is
    drawing, not model content.
    """
    box = {}
    for node in root.iter(gn("node")):
        g = _geometry(node)
        if g is None:
            continue
        x, y = float(g.get("x", 0)), float(g.get("y", 0))
        w, h = float(g.get("width", 0)), float(g.get("height", 0))
        box[node.get("id")] = (x, y, w, h)
    if not box:
        return

    # The grid, read back from the positions: rows by top edge, columns by
    # left edge, because boxes in one row or column differ in size.
    row_tops = sorted({round(b[1], 1) for b in box.values()})
    col_lefts = sorted({round(b[0], 1) for b in box.values()})
    row_bottom = [max(b[1] + b[3] for b in box.values() if round(b[1], 1) == top)
                  for top in row_tops]
    col_right = [max(b[0] + b[2] for b in box.values() if round(b[0], 1) == left)
                 for left in col_lefts]

    def row_of(b) -> int:
        return row_tops.index(round(b[1], 1))

    def col_of(b) -> int:
        return col_lefts.index(round(b[0], 1))

    def centre_x(b) -> float:
        return b[0] + b[2] / 2

    def channel_y(boundary: int) -> float:
        """The channel above row `boundary` (0 = above the first row)."""
        if boundary == 0:
            return row_tops[0] - GRID_Y_GAP / 2
        return row_bottom[boundary - 1] + GRID_Y_GAP / 2

    def gap_x(boundary: int) -> float:
        """The gap left of column `boundary` (0 = left of the first column)."""
        if boundary == 0:
            return col_lefts[0] - GRID_X_GAP / 2
        return col_right[boundary - 1] + GRID_X_GAP / 2

    # Each route: the sides it uses, and the lanes it needs, in order.
    #   ("h", channel boundary)  a horizontal run
    #   ("v", gap boundary)      a vertical run
    routes = []
    for edge in root.iter(gn("edge")):
        s, t = box.get(edge.get("source")), box.get(edge.get("target"))
        pl = edge.find(f"./{gn('data')}/{yn('PolyLineEdge')}")
        if s is None or t is None or pl is None or s is t:
            continue
        rs, rt, cs, ct = row_of(s), row_of(t), col_of(s), col_of(t)
        if rs == rt:
            if abs(cs - ct) <= 1:
                continue  # neighbours in one row: a straight line
            routes.append((pl, s, "bottom", t, "bottom", [("h", rs + 1)]))
        elif abs(rs - rt) == 1:
            if cs == ct and abs(s[2] - t[2]) < 0.5:
                continue  # directly above one another: a straight line
            boundary = max(rs, rt)
            routes.append((pl, s, "bottom" if rt > rs else "top",
                           t, "top" if rt > rs else "bottom", [("h", boundary)]))
        else:
            down = rt > rs
            # The column gap beside the target, on the side the source is on.
            gap = ct if centre_x(s) <= centre_x(t) else ct + 1
            routes.append((pl, s, "bottom" if down else "top",
                           t, "top" if down else "bottom",
                           [("h", rs + 1 if down else rs), ("v", gap),
                            ("h", rt if down else rt + 1)]))

    # Lanes: every horizontal channel and vertical gap is shared out among the
    # routes that use it, in the order of where they run.
    def lane_centre(kind: str, boundary: int) -> float:
        return channel_y(boundary) if kind == "h" else gap_x(boundary)

    def sort_key(route, step: int) -> float:
        _, s, _, t, _, lanes = route
        if lanes[step][0] == "h":
            # a horizontal run is ordered by the column gap or box it heads to
            nxt = lanes[step + 1] if step + 1 < len(lanes) else None
            return gap_x(nxt[1]) if nxt else centre_x(t)
        return centre_x(s)

    users: Dict[tuple, List[tuple]] = {}
    for index, route in enumerate(routes):
        for step, lane in enumerate(route[5]):
            users.setdefault(lane, []).append((sort_key(route, step), index, step))
    lane_at: Dict[tuple, float] = {}
    for (kind, boundary), members in users.items():
        members.sort()
        room = (GRID_Y_GAP if kind == "h" else GRID_X_GAP) - 20
        mid = lane_centre(kind, boundary)
        for rank, (_, index, step) in enumerate(members, start=1):
            lane_at[(index, step)] = mid - room / 2 + room * rank / (len(members) + 1)

    # Ports: every route attached to one side of one box gets its own point on
    # that side, ordered by where the route goes first, so a fan-out does not
    # cross itself.
    def first_x(index: int, end: str) -> float:
        _, s, _, t, _, lanes = routes[index]
        if len(lanes) == 1:
            return centre_x(t) if end == "s" else centre_x(s)
        return lane_at[(index, 1)]

    sides: Dict[tuple, List[tuple]] = {}
    for index, (_, s, s_side, t, t_side, _) in enumerate(routes):
        sides.setdefault((id(s), s_side), []).append((first_x(index, "s"), index, "s", s))
        sides.setdefault((id(t), t_side), []).append((first_x(index, "t"), index, "t", t))
    port_x: Dict[tuple, float] = {}
    for attached in sides.values():
        attached.sort(key=lambda item: (item[0], item[1]))
        for rank, (_, index, end, b) in enumerate(attached, start=1):
            port_x[(index, end)] = b[0] + b[2] * rank / (len(attached) + 1)

    for index, (pl, s, s_side, t, t_side, lanes) in enumerate(routes):
        sx, tx = port_x[(index, "s")], port_x[(index, "t")]
        if len(lanes) == 1:
            y = lane_at[(index, 0)]
            points = [(sx, y), (tx, y)]
        else:
            y1, x, y2 = lane_at[(index, 0)], lane_at[(index, 1)], lane_at[(index, 2)]
            points = [(sx, y1), (x, y1), (x, y2), (tx, y2)]
        path = ET.Element(yn("Path"))
        path.set("sx", f"{sx - centre_x(s):.1f}")
        path.set("sy", f"{(s[3] / 2) if s_side == 'bottom' else -(s[3] / 2):.1f}")
        path.set("tx", f"{tx - centre_x(t):.1f}")
        path.set("ty", f"{(t[3] / 2) if t_side == 'bottom' else -(t[3] / 2):.1f}")
        for px, py in points:
            pt = ET.SubElement(path, yn("Point"))
            pt.set("x", f"{px:.1f}"); pt.set("y", f"{py:.1f}")
        pl.insert(0, path)


# ── logical data model ───────────────────────────────────────────────────────

BOUNDARY_NODE_SEPARATOR = "::"


def boundary_node_id(model_id: str, entity_id: str) -> str:
    """The node id of an entity another Logical Instance owns.

    An entity id is unique only within its own model, so the id carries the
    model. The separator cannot occur in a model element id, so a boundary
    node never collides with a declared entity of this document.
    """
    return f"{model_id}{BOUNDARY_NODE_SEPARATOR}{entity_id}"


def render_logical_data_model(doc: dict, models: Dict[str, dict] = None) -> ET.Element:
    """A logical data model in Barker notation, which is the only notation
    this layer is drawn in. See `create_graphml_diagram.MODEL_CONTRACTS`.

    `models` holds the other sub-models by model id. It is read for one thing
    only: the name of an entity another Logical Instance owns, and the name of
    that instance, for the boundary node that stands for it."""
    root, graph = _skeleton("LDM", "Barker", LDM_ROLES, LDM_NODE_KEYS, LDM_EDGE_KEYS)
    home = doc["model"]["id"]
    with_parent = source_entities(doc)
    declared = {e["id"] for e in doc["entities"]}
    entities_by_id = {e["id"]: e for e in doc["entities"]}
    models = models or {}

    relationships = doc.get("relationships", [])

    def _id_sets(entity: dict) -> Tuple[set, set]:
        primary_ids: set = set()
        alternate_ids: set = set()
        for identifier in entity.get("identifiers", []):
            if identifier.get("kind") == "primary":
                primary_ids.update(identifier.get("attributes", []))
            else:
                alternate_ids.update(identifier.get("attributes", []))
        return primary_ids, alternate_ids

    def _format_attribute_row(attribute: dict, primary_ids: set, alternate_ids: set) -> str:
        return _barker_attribute(
            attribute["name"],
            attribute["dataType"],
            bool(attribute.get("required")),
            attribute["id"] in primary_ids,
            attribute["id"] in alternate_ids,
        )

    def _inherited_rows(entity: dict) -> List[str]:
        rows: List[str] = []
        seen: set = set()
        current = entity.get("specialization", {}).get("supertype")
        while current and current not in seen:
            seen.add(current)
            supertype = entities_by_id.get(current)
            if supertype is None:
                break
            primary_ids, alternate_ids = _id_sets(supertype)
            for attribute in supertype.get("attributes", []):
                rows.append(
                    f"(inherited) {_format_attribute_row(attribute, primary_ids, alternate_ids)}"
                )
            current = supertype.get("specialization", {}).get("supertype")
        return rows

    for entity in doc["entities"]:
        primary_ids, alternate_ids = _id_sets(entity)

        rows = [
            _format_attribute_row(a, primary_ids, alternate_ids)
            for a in entity.get("attributes", [])
        ]
        # Subtypes may legitimately have no local attributes in the LDM. For
        # readability, show inherited supertype attributes in the node label so
        # the graph still exposes the subtype's effective shape.
        if not rows:
            rows = _inherited_rows(entity)
        label = _node_label(entity["name"], rows)

        cls = colour_class(entity, with_parent)
        node = _styled_node(graph, entity["id"], label, PALETTE[cls])
        _data(node, "d_label", entity["name"])
        _data(node, "d_owning_model", home)
        _data(node, "d_kind", entity.get("kind", ""))
        _data(node, "d_role", cls)
        _data(node, "d_definition", entity.get("definition", ""))
        _data(node, "d_derived_from", entity.get("derivedFrom", ""))
        # The model's own words: a boolean is written as the source writes it,
        # so that the data key reads back as the JSON it came from.
        spec = entity.get("specialization", {})
        _data(node, "d_specialization", "; ".join(
            f"{k}={str(v).lower() if isinstance(v, bool) else v}"
            for k, v in (
                ("supertype", spec.get("supertype")),
                ("complete", spec.get("complete")),
                ("exclusive", spec.get("exclusive")),
            ) if v is not None))
        # The semantic data key carries the model's own words: the full data
        # type, and the identifier and optionality as the model states them.
        # Abbreviation and marker syntax belong to the drawn label alone, so
        # nothing a reader of the graph data needs is shortened away.
        local_attribute_data = [
            (
                f"{a['name']} {a['dataType']}"
                f"{' primary' if a['id'] in primary_ids else (' alternate' if a['id'] in alternate_ids else '')}"
                f"{' required' if a.get('required') else ' optional'}"
            )
            for a in entity.get("attributes", [])
        ]
        if local_attribute_data:
            _data(node, "d_attributes", "; ".join(local_attribute_data))
        else:
            inherited_attribute_data: List[str] = []
            seen: set = set()
            current = entity.get("specialization", {}).get("supertype")
            while current and current not in seen:
                seen.add(current)
                supertype = entities_by_id.get(current)
                if supertype is None:
                    break
                super_primary_ids, super_alternate_ids = _id_sets(supertype)
                for a in supertype.get("attributes", []):
                    inherited_attribute_data.append(
                        f"(inherited) {a['name']} {a['dataType']}"
                        f"{' primary' if a['id'] in super_primary_ids else (' alternate' if a['id'] in super_alternate_ids else '')}"
                        f"{' required' if a.get('required') else ' optional'}"
                    )
                current = supertype.get("specialization", {}).get("supertype")
            _data(node, "d_attributes", "; ".join(inherited_attribute_data))
        _data(node, "d_identifiers", "; ".join(
            f"{i['kind']}({', '.join(i['attributes'])})" for i in entity.get("identifiers", [])))

    # Specialization is a property of the subtype entity, not a relationship,
    # so its edge is drawn from `specialization.supertype`. It is drawn from the
    # subtype to the supertype and carries the hollow triangle that every
    # notation reserves for an is-a, so that it can never be read as an
    # association. The edge id is derived from the subtype's own id, which is
    # unique within the document, and carries a prefix that no relationship id
    # can collide with.
    for entity in doc["entities"]:
        spec = entity.get("specialization", {})
        supertype = spec.get("supertype")
        if not supertype:
            continue
        if supertype not in declared:
            raise TransformError(
                f"entity '{entity['id']}' names supertype '{supertype}', which this "
                "document does not declare; a specialization does not cross a "
                "sub-model boundary")
        edge = _styled_edge(
            graph, f"spec-{entity['id']}", entity["id"], supertype,
            "is-a (specialization)", ("none", "white_delta"))
        _data(edge, "d_e_label", "is-a")
        _data(edge, "d_relation_type", "specialization")

    # Boundary nodes: one per entity of another Logical Instance that a
    # relationship end names, in the order the relationships name them. Only
    # the end's `model` makes an end cross the boundary.
    boundary: Dict[Tuple[str, str], str] = {}
    for r in relationships:
        for end in (r["source"], r["target"]):
            if not is_cross_instance(end, home):
                continue
            key = (end_model(end, home), end["entity"])
            if key in boundary:
                continue
            boundary[key] = boundary_node_id(*key)
            _boundary_node(graph, boundary[key], key[0], key[1], models, relationships, home)

    def node_of(end: dict) -> str:
        if is_cross_instance(end, home):
            return boundary[(end_model(end, home), end["entity"])]
        return end["entity"]

    # Edges come exclusively from `relationships`.
    for r in relationships:
        s, t = r["source"], r["target"]
        if is_cross_instance(s, home) and is_cross_instance(t, home):
            raise TransformError(
                f"relationship '{r['id']}' has no end in model '{home}'; it belongs to the "
                "model that holds one of its ends")
        for end in (s, t):
            if not is_cross_instance(end, home) and end["entity"] not in declared:
                raise TransformError(
                    f"relationship '{r['id']}' references undeclared entity '{end['entity']}'")
        label = r["name"]
        if r.get("type", "association") != "association":
            label += f" ({r['type']})"
        for end in (s, t):
            if end["cardinality"] not in BARKER_ARROW:
                raise TransformError(
                    f"relationship '{r['id']}' carries cardinality "
                    f"'{end['cardinality']}', which Barker notation does not map")
        arrows = (BARKER_ARROW[s["cardinality"]], BARKER_ARROW[t["cardinality"]])
        edge = _styled_edge(graph, r["id"], node_of(s), node_of(t), label, arrows)
        _data(edge, "d_e_label", r["name"])
        _data(edge, "d_relation_type", r.get("type", "association"))
        _data(edge, "d_cardinality", f"{s['cardinality']} / {t['cardinality']}")
        roles = (s.get("role"), t.get("role"))
        if any(roles):
            _data(edge, "d_roles", f"{roles[0] or '-'} / {roles[1] or '-'}")
        _data(edge, "d_e_definition", r.get("definition", ""))

    return root


def _boundary_node(graph: ET.Element, node_id: str, model_id: str, entity_id: str,
                   models: Dict[str, dict], relationships: List[dict], home: str) -> None:
    """The node for an entity another Logical Instance owns.

    It says what the LDM states about it and nothing more: which entity, and
    which instance owns it. No attribute is listed, because this model states
    none; the dashed border and the external class mark that it lies outside.
    """
    owner = models.get(model_id)
    entity = None
    if owner is not None:
        entity = next((e for e in owner.get("entities", []) if e["id"] == entity_id), None)
    name = entity["name"] if entity else entity_id
    instance = owner["model"].get("name", model_id) if owner else model_id
    label = _node_label(name, ["owned by", instance])
    node = _styled_node(graph, node_id, label, PALETTE[CLASS_EXTERNAL], border="dashed")
    _data(node, "d_label", name)
    _data(node, "d_role", CLASS_EXTERNAL)
    _data(node, "d_owning_model", model_id)
    reaching = sorted(
        r["id"] for r in relationships
        for end in (r["source"], r["target"])
        if is_cross_instance(end, home) and (end_model(end, home), end["entity"]) == (model_id, entity_id)
    )
    _data(node, "d_definition", (
        f"Entity '{entity_id}' of Logical Instance '{model_id}'. It is not declared in "
        f"'{home}'; it is drawn because relationship(s) {', '.join(reaching)} of this model "
        "reach it."))


# ── conceptual model ─────────────────────────────────────────────────────────

def render_conceptual_model(doc: dict) -> ET.Element:
    """A conceptual model in conceptual notation, which is the only notation
    this layer is drawn in.

    Barker is deliberately not available here, and not because it is
    unsupported: its markers state attribute optionality and identifier role,
    and its crow's feet state cardinality per end. A conceptual model declares
    no attributes and no identifiers, so there would be nothing faithful to
    mark. A business object, its definition and the relationships the model
    declares are the whole of what this layer states, and the whole of what is
    drawn.
    """
    root, graph = _skeleton("CDM", "conceptual", CDM_ROLES, CDM_NODE_KEYS, CDM_EDGE_KEYS)
    declared = {b["id"] for b in doc["businessObjects"]}
    with_parent = [r["source"] for r in doc.get("relationships", [])]

    for obj in doc["businessObjects"]:
        # A conceptual model has no reference entities, so only the root and
        # other classes arise; the mapping itself is unchanged.
        cls = colour_class({"id": obj["id"]}, with_parent)
        node = _styled_node(graph, obj["id"], obj["name"], PALETTE[cls])
        _data(node, "d_label", obj["name"])
        _data(node, "d_role", cls)
        _data(node, "d_definition", obj.get("definition", ""))

    for r in doc.get("relationships", []):
        for end in ("source", "target"):
            if r[end] not in declared:
                raise TransformError(
                    f"relationship '{r['id']}' references undeclared business object '{r[end]}'")
        c = r.get("cardinality", {})
        label = r.get("label") or r["type"]
        edge = _styled_edge(graph, r["id"], r["source"], r["target"], label)
        _data(edge, "d_e_label", r.get("label", ""))
        _data(edge, "d_relation_type", r["type"])
        if c:
            _data(edge, "d_cardinality", f"{c.get('source','')} / {c.get('target','')}".strip(" /"))
        _data(edge, "d_e_definition", r.get("definition", ""))

    return root
