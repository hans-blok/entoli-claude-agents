#!/usr/bin/env python3
"""
graphml_emitter.py — the GraphML and yFiles mechanics every Entoli diagram shares.

Doel: Levert de GraphML- en yFiles-mechaniek die elk Entoli-diagram deelt (namespaces, keys, data, node- en edge-vormen, serialisatie).
Herkomst: entoli-adm, verhuisd op 2026-12-21; besluit van de gebruiker om de GraphML-scripts naar entoli-claude-agents te verplaatsen en workspace-onafhankelijk te maken.
Soort: module
Aanroep: from graphml_emitter import serialise, new_root, new_graph, shape_node, polyline_edge
Invoer: geen bestanden; bouwt en serialiseert ElementTree-bomen die de aanroeper aanlevert.
Uitvoer: GraphML als bytes (serialise); geen uitvoer op stdout of stderr.
Afhankelijkheden: Python 3.11+ (alleen standaardbibliotheek)
Wijzigt: niets
Levenscyclus: herbruikbaar
Aanroeppunten: graphml_render_model.py, graphml_render_tdm.py, create_graphml_diagram.py; tests in entoli-adm/tests en entoli-claude-agents/tests

This module holds no renderer and reads no model. It owns exactly the things
that must not differ between one diagram and the next: the XML namespaces, the
declaration of a `<key>`, the writing of a `<data>`, the yFiles shapes a node
and an edge are drawn with, and the serialisation of the finished tree.

It exists because those mechanics were previously written twice — once for the
conceptual/logical renderer and once for the technical renderer — and the two
copies had already drifted:

  * the two emitters used different GraphML namespaces, and the copy that the
    conceptual/logical renderer used, `http://graphml.graphdrawing.org/graphml`,
    is not the GraphML namespace. The namespace GraphML defines is
    `http://graphml.graphdrawing.org/xmlns`, which is what this module emits.
  * the two copies mapped the same fill colour to different meanings, so a
    reader comparing a logical and a technical diagram read the same colour as
    two different facts.

What a diagram MEANS stays with its renderer. Only how it is written lives here.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict, Iterable, Optional, Tuple

# The GraphML namespace as GraphML defines it. Every Entoli diagram declares
# this one; a viewer that validates against the GraphML XSD requires it.
GRAPHML_NS = "http://graphml.graphdrawing.org/xmlns"
Y_NS = "http://www.yworks.com/xml/graphml"

# The monospaced label font. It is what makes a box size calculable at all:
# with a fixed advance width per character, the width a line needs follows from
# its character count, so a box can be sized to hold its own text exactly.
FONT_FAMILY = "Courier New"


def gn(tag: str) -> str:
    """A tag in the GraphML namespace."""
    return f"{{{GRAPHML_NS}}}{tag}"


def yn(tag: str) -> str:
    """A tag in the yFiles namespace."""
    return f"{{{Y_NS}}}{tag}"


def new_root() -> ET.Element:
    """An empty `<graphml>` root with both namespaces registered."""
    ET.register_namespace("", GRAPHML_NS)
    ET.register_namespace("y", Y_NS)
    return ET.Element(gn("graphml"))


def declare_key(root: ET.Element, key_id: str, scope: str,
                attr_name: Optional[str] = None,
                yfiles_type: Optional[str] = None) -> ET.Element:
    """Declare one `<key>`.

    A semantic key carries a fact the source document states and takes
    `attr_name`. A graphics key carries yFiles styling and takes `yfiles_type`;
    stripping every graphics key from a file leaves the semantic graph intact.
    """
    key = ET.SubElement(root, gn("key"), {"id": key_id, "for": scope})
    if yfiles_type is not None:
        key.set("yfiles.type", yfiles_type)
    else:
        key.set("attr.name", attr_name if attr_name is not None else key_id)
        key.set("attr.type", "string")
    return key


def declare_keys(root: ET.Element, keys: Iterable[Tuple[str, str, str]]) -> None:
    """Declare a sequence of semantic keys as `(key_id, scope, attr_name)`."""
    for key_id, scope, attr_name in keys:
        declare_key(root, key_id, scope, attr_name=attr_name)


def declare_graphics_keys(root: ET.Element, node_key: str = "d_nodegraphics",
                          edge_key: str = "d_edgegraphics") -> None:
    """Declare the two yFiles graphics keys."""
    declare_key(root, node_key, "node", yfiles_type="nodegraphics")
    declare_key(root, edge_key, "edge", yfiles_type="edgegraphics")


def new_graph(root: ET.Element, graph_id: str = "G") -> ET.Element:
    """The single directed `<graph>` a diagram consists of."""
    return ET.SubElement(root, gn("graph"),
                         {"id": graph_id, "edgedefault": "directed"})


def add_data(parent: ET.Element, key_id: str, text: Optional[str],
             skip_empty: bool = False) -> Optional[ET.Element]:
    """Write one `<data>`. With `skip_empty`, an absent value writes nothing."""
    if skip_empty and not text:
        return None
    element = ET.SubElement(parent, gn("data"), {"key": key_id})
    element.text = text
    return element


def add_description(parent: ET.Element, text: Optional[str]) -> None:
    """Write the GraphML `<desc>` of a graph, node or edge."""
    if text:
        ET.SubElement(parent, gn("desc")).text = text


def shape_node(node: ET.Element, tone: Dict[str, str],
               geometry: Dict[str, str], key_id: str = "d_nodegraphics",
               border_width: str = "1.5") -> ET.Element:
    """The yFiles `<ShapeNode>` of one node: geometry, fill and border.

    The caller adds the labels, because what a node says is the renderer's to
    decide; the box it says it in is not. The returned element is the
    `<ShapeNode>`, and `close_shape_node` finishes it.
    """
    graphics = ET.SubElement(node, gn("data"), {"key": key_id})
    shape = ET.SubElement(graphics, yn("ShapeNode"))
    ET.SubElement(shape, yn("Geometry"), dict(geometry))
    ET.SubElement(shape, yn("Fill"), {"color": tone["fill"], "transparent": "false"})
    ET.SubElement(shape, yn("BorderStyle"),
                  {"color": tone["stroke"], "type": "line", "width": border_width})
    return shape


def close_shape_node(shape: ET.Element, shape_type: str = "rectangle") -> None:
    """Write the `<Shape>` that terminates a `<ShapeNode>`."""
    ET.SubElement(shape, yn("Shape"), {"type": shape_type})


def polyline_edge(edge: ET.Element, key_id: str = "d_edgegraphics",
                  line_colour: str = "#336699",
                  arrows: Tuple[str, str] = ("none", "standard"),
                  line_width: str = "1.0") -> ET.Element:
    """The yFiles `<PolyLineEdge>` of one edge: line style and arrow ends."""
    graphics = ET.SubElement(edge, gn("data"), {"key": key_id})
    polyline = ET.SubElement(graphics, yn("PolyLineEdge"))
    ET.SubElement(polyline, yn("LineStyle"),
                  {"color": line_colour, "type": "line", "width": line_width})
    ET.SubElement(polyline, yn("Arrows"), {"source": arrows[0], "target": arrows[1]})
    return polyline


def serialise(root: ET.Element) -> bytes:
    """The finished tree as indented UTF-8 XML with a declaration."""
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def serialise_text(root: ET.Element) -> str:
    """`serialise` as text, for callers that write with an encoding of their own."""
    return serialise(root).decode("utf-8")
