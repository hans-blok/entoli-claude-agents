"""
Tests for the GraphML renderer's boundary projection contract.

The renderer is a deterministic representation transformer: LDM JSON -> GraphML.
It renders model semantics; it does not repair them. Concretely:

  * `relationship.source.entity` is the GraphML source, always;
  * `relationship.target.entity` is the GraphML target, always;
  * each cardinality stays on the endpoint the LDM attached it to;
  * a relationship end whose `model` names another sub-model reaches an entity
    that sub-model owns; it is drawn as a boundary node carrying its owning
    model, and it carries no parent/child, source/target or dependency meaning;
  * a boundary node exists only because an end names it; no entity of the
    document is ever drawn as external, whatever its id or name looks like.

These tests exist because the renderer previously suppressed every
`internal -> external` relationship, on the assumption that an external
endpoint in the target position meant the direction had been reconstructed
wrongly. The LDM owns direction, so that assumption is gone and must not
return. Since 2026-09-24 the boundary is no longer a local `ext-` entity but
the `model` on the relationship end.
"""
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from graphml_env import requires_workspace  # noqa: E402

from graphml_emitter import GRAPHML_NS  # noqa: E402
from graphml_render_model import (  # noqa: E402
    boundary_node_id,
    layout_logical,
    render_conceptual_model,
    render_logical_data_model,
)

YN = "{http://www.yworks.com/xml/graphml}"
HOME = "test-model"
OTHER = "other-model"

def gn(tag):
    return f"{{{GRAPHML_NS}}}{tag}"

def entity(entity_id, name):
    return {
        "id": entity_id,
        "name": name,
        "kind": "domain",
        "definition": f"Test entity {name}.",
        "attributes": [
            {
                "id": f"{entity_id}-code",
                "name": f"{entity_id} code",
                "definition": "Test attribute.",
                "dataType": "string",
                "required": True,
            }
        ],
        "identifiers": [
            {"kind": "primary", "name": "key", "attributes": [f"{entity_id}-code"]}
        ],
    }

def relationship(relationship_id, source, source_cardinality, target, target_cardinality,
                 source_model=None, target_model=None):
    src = {"entity": source, "cardinality": source_cardinality}
    tgt = {"entity": target, "cardinality": target_cardinality}
    if source_model:
        src["model"] = source_model
    if target_model:
        tgt["model"] = target_model
    return {
        "id": relationship_id,
        "name": "test-relation",
        "type": "association",
        "source": src,
        "target": tgt,
    }

def document(entities, relationships, model_id=HOME, name=None):
    return {
        "model": {
            "id": model_id,
            "name": name or model_id,
            "version": "1.0.0",
            "date": "2026-09-21",
            "definition": "Test model.",
        },
        "entities": entities,
        "relationships": relationships,
    }

def expected_node(end, home):
    """The node an end is drawn at: its entity, or its boundary node."""
    if end.get("model", home) != home:
        return boundary_node_id(end["model"], end["entity"])
    return end["entity"]

def node_ids(root):
    return {node.get("id") for node in root.iter(gn("node"))}

def node(root, node_id):
    return next(n for n in root.iter(gn("node")) if n.get("id") == node_id)

def node_data(root, node_id, key):
    for data in node(root, node_id).findall(gn("data")):
        if data.get("key") == key:
            return data.text
    return None

def edges(root):
    return {
        edge.get("id"): (edge.get("source"), edge.get("target"))
        for edge in root.iter(gn("edge"))
    }

def edge_data(root, edge_id, key):
    for edge in root.iter(gn("edge")):
        if edge.get("id") != edge_id:
            continue
        for data in edge.findall(gn("data")):
            if data.get("key") == key:
                return data.text
    return None

@requires_workspace
class RegressionAInternalToInternal(unittest.TestCase):
    def test_an_internal_relationship_is_rendered_unchanged(self):
        doc = document(
            [entity("a", "A"), entity("b", "B")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more")],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(node_ids(root), {"a", "b"})
        self.assertEqual(edges(root), {"a-to-b": ("a", "b")})

@requires_workspace
class RegressionBInternalToExternal(unittest.TestCase):
    """The relationship the renderer used to suppress."""

    def setUp(self):
        self.doc = document(
            [entity("a", "A")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more",
                          target_model=OTHER)],
        )

    def test_a_relationship_to_an_external_target_is_rendered(self):
        root = render_logical_data_model(self.doc)
        self.assertEqual(node_ids(root), {"a", boundary_node_id(OTHER, "b")})
        self.assertEqual(edges(root), {"a-to-b": ("a", boundary_node_id(OTHER, "b"))})

    def test_the_external_target_is_not_moved_to_the_source_position(self):
        source, target = edges(render_logical_data_model(self.doc))["a-to-b"]
        self.assertEqual(source, "a")
        self.assertEqual(target, boundary_node_id(OTHER, "b"))

@requires_workspace
class RegressionCExternalToInternal(unittest.TestCase):
    """The mirror case, handled just as mechanically."""

    def test_a_relationship_from_an_external_source_is_rendered(self):
        doc = document(
            [entity("b", "B")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more",
                          source_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(node_ids(root), {boundary_node_id(OTHER, "a"), "b"})
        self.assertEqual(edges(root), {"a-to-b": (boundary_node_id(OTHER, "a"), "b")})

    def test_both_boundary_directions_render_the_same_number_of_edges(self):
        outward = document(
            [entity("a", "A")],
            [relationship("r", "a", "exactly-one", "b", "zero-or-more", target_model=OTHER)],
        )
        inward = document(
            [entity("b", "B")],
            [relationship("r", "a", "exactly-one", "b", "zero-or-more", source_model=OTHER)],
        )
        self.assertEqual(
            len(edges(render_logical_data_model(outward))),
            len(edges(render_logical_data_model(inward))),
        )

@requires_workspace
class RegressionDCardinality(unittest.TestCase):
    def test_cardinalities_are_rendered_on_their_own_endpoints(self):
        doc = document(
            [entity("a", "A")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more",
                          target_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(
            edge_data(root, "a-to-b", "d_cardinality"), "exactly-one / zero-or-more"
        )

    def test_cardinalities_are_not_swapped_when_the_source_is_external(self):
        doc = document(
            [entity("b", "B")],
            [relationship("a-to-b", "a", "zero-or-one", "b", "one-or-more",
                          source_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(
            edge_data(root, "a-to-b", "d_cardinality"), "zero-or-one / one-or-more"
        )

    def test_barker_arrows_follow_the_declared_endpoints(self):
        doc = document(
            [entity("b", "B")],
            [relationship("a-to-b", "a", "zero-or-one", "b", "one-or-more",
                          source_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        edge = next(root.iter(gn("edge")))
        arrows = edge.find(f"./{gn('data')}/{YN}PolyLineEdge/{YN}Arrows")
        self.assertEqual(arrows.get("source"), "crows_foot_one_optional")
        self.assertEqual(arrows.get("target"), "crows_foot_many_mandatory")

@requires_workspace
class RegressionEBoundaryNodes(unittest.TestCase):
    """A boundary node stands for an entity another instance owns, and only
    because a relationship end names it."""

    def test_an_ext_looking_local_entity_is_an_ordinary_node(self):
        # The prefix and the suffix mean nothing any more: it is declared here,
        # so it is this model's entity, drawn and coloured as one.
        doc = document(
            [entity("a", "A"), entity("b", "B"), entity("ext-c", "C (EXT)")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more")],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(node_ids(root), {"a", "b", "ext-c"})
        self.assertNotEqual(node_data(root, "ext-c", "d_role"), "external")
        self.assertEqual(node_data(root, "ext-c", "d_owning_model"), HOME)

    def test_an_unreferenced_internal_entity_is_still_rendered(self):
        doc = document(
            [entity("a", "A"), entity("b", "B"), entity("c", "C")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more")],
        )
        self.assertEqual(node_ids(render_logical_data_model(doc)), {"a", "b", "c"})

    def test_one_node_per_foreign_entity_however_often_it_is_reached(self):
        doc = document(
            [entity("a", "A"), entity("c", "C")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more", target_model=OTHER),
             relationship("c-to-b", "c", "exactly-one", "b", "zero-or-more", target_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(node_ids(root), {"a", "c", boundary_node_id(OTHER, "b")})

    def test_the_same_id_in_two_models_gives_two_nodes(self):
        doc = document(
            [entity("b", "B")],
            [relationship("b-to-b", "b", "exactly-one", "b", "zero-or-more", target_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        self.assertEqual(node_ids(root), {"b", boundary_node_id(OTHER, "b")})
        self.assertEqual(edges(root), {"b-to-b": ("b", boundary_node_id(OTHER, "b"))})

    def test_the_boundary_node_names_its_owner_and_states_nothing_else(self):
        owner = document([entity("b", "B THING")], [], OTHER, name="Other Instance")
        doc = document(
            [entity("a", "A")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more", target_model=OTHER)],
        )
        root = render_logical_data_model(doc, {OTHER: owner})
        node_id = boundary_node_id(OTHER, "b")
        self.assertEqual(node_data(root, node_id, "d_role"), "external")
        self.assertEqual(node_data(root, node_id, "d_owning_model"), OTHER)
        self.assertEqual(node_data(root, node_id, "d_label"), "B THING")
        self.assertIsNone(node_data(root, node_id, "d_attributes"))
        self.assertIn("a-to-b", node_data(root, node_id, "d_definition"))
        label = node(root, node_id).find(f".//{YN}NodeLabel").text
        self.assertEqual(label.splitlines()[0], "B THING")
        self.assertIn("Other Instance", label)
        border = node(root, node_id).find(f".//{YN}BorderStyle")
        self.assertEqual(border.get("type"), "dashed")
        # a local node states its owner too
        self.assertEqual(node_data(root, "a", "d_owning_model"), HOME)

    def test_without_the_owning_model_the_end_itself_is_shown(self):
        doc = document(
            [entity("a", "A")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more", target_model=OTHER)],
        )
        root = render_logical_data_model(doc)
        label = node(root, boundary_node_id(OTHER, "b")).find(f".//{YN}NodeLabel").text
        self.assertEqual(label.splitlines()[0], "b")
        self.assertIn(OTHER, label)

@requires_workspace
class StructuralValidationTest(unittest.TestCase):
    """Structural rejection stays; semantic judgement does not return."""

    def test_an_undeclared_relationship_endpoint_is_rejected(self):
        from model_visualisation import TransformError

        doc = document(
            [entity("a", "A")],
            [relationship("a-to-ghost", "a", "exactly-one", "ghost", "zero-or-more")],
        )
        with self.assertRaises(TransformError):
            render_logical_data_model(doc)

    def test_a_relationship_without_a_local_end_is_rejected(self):
        from model_visualisation import TransformError

        doc = document(
            [entity("a", "A")],
            [relationship("x", "p", "exactly-one", "q", "zero-or-more",
                          source_model=OTHER, target_model=OTHER)],
        )
        with self.assertRaises(TransformError):
            render_logical_data_model(doc)

    def test_an_undeclared_supertype_is_rejected(self):
        from model_visualisation import TransformError

        subtype = entity("a", "A")
        subtype["specialization"] = {"supertype": "ghost"}
        with self.assertRaises(TransformError):
            render_logical_data_model(document([subtype], []))

    def test_an_unsupported_barker_cardinality_is_rejected(self):
        from model_visualisation import TransformError

        doc = document(
            [entity("a", "A"), entity("b", "B")],
            [relationship("a-to-b", "a", "exactly-one", "b", "zero-or-more")],
        )
        doc["relationships"][0]["target"]["cardinality"] = "many-to-many"
        with self.assertRaises(TransformError):
            render_logical_data_model(doc)

if __name__ == "__main__":
    unittest.main()
