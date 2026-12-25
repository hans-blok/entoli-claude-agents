"""TDM fill priorities, cross-instance direction, and presentation isolation."""
import copy
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graphml_env  # noqa: E402,F401

import graphml_render_tdm as renderer  # noqa: E402
from test_graphml_render_tdm import document, table, fk  # noqa: E402

class FillTests(unittest.TestCase):
    def setUp(self):
        self.parent = table("parent")
        self.local = document(self.parent)
        self.child = table("child")
        self.child["columns"][0]["source"] = {
            "kind": "relationship",
            "relationship": {"model": "other", "relationship": "uses"},
            "referencedAttribute": {"model": "test", "entity": "parent", "attribute": "id"},
        }
        self.other = document(self.child)
        self.other["model"]["basedOn"]["model"] = "other"
        self.local["model"]["basedOn"]["model"] = "test"

    def category(self):
        return renderer.table_fill_classes(self.local, [self.other])["parent"]

    def test_incoming_reference_colours_parent_and_outgoing_prevents_yellow(self):
        self.assertEqual(self.category(), "cross-instance-parent")
        self.assertEqual(renderer.table_fill_classes(self.other, [self.local])["child"], "cross-instance-child")
        self.assertEqual(renderer.table_fill_classes(self.local)["parent"], "without-parents")
        self.other["model"]["basedOn"]["model"] = "test"
        self.assertEqual(self.category(), "without-parents")

    def test_priority_reference_and_junction_override_incoming(self):
        self.parent["name"] = "ref_parent"
        self.assertEqual(self.category(), "reference")
        self.parent["source"]["entityKind"] = "associative"
        self.assertEqual(self.category(), "junction")

    def test_self_fk_counts_as_parent_and_code_name_is_not_evidence(self):
        self.parent["columns"][0]["name"] = "code"
        self.assertEqual(renderer.table_fill_classes(self.local)["parent"], "without-parents")
        self.parent["foreignKeys"] = [fk("parent", "parent")]
        self.assertEqual(renderer.table_fill_classes(self.local)["parent"], "remaining")

    def test_local_fk_alone_keeps_ordinary_child_blue(self):
        parent, child = table("local_parent"), table("local_child")
        child["foreignKeys"] = [fk("local_child", "local_parent")]
        doc = document(parent, child)
        category = renderer.table_fill_classes(doc)["local_child"]
        self.assertEqual(renderer.TABLE_FILLS[category], "#E3F2FD")

    def test_parent_overrides_child_but_not_reference_or_junction(self):
        column = copy.deepcopy(self.child["columns"][0])
        column["id"] = "external"
        column["source"]["referencedAttribute"]["model"] = "other"
        self.parent["columns"].append(column)
        self.assertEqual(self.category(), "cross-instance-parent")
        self.parent["name"] = "ref_parent"
        self.assertEqual(self.category(), "reference")
        self.parent["source"]["entityKind"] = "associative"
        self.assertEqual(self.category(), "junction")

    def test_inherited_attribute_and_exact_provenance(self):
        self.parent["columns"][0]["source"]["kind"] = "inherited-attribute"
        self.assertEqual(self.category(), "cross-instance-parent")
        self.child["columns"][0]["source"]["referencedAttribute"]["entity"] = "unrelated"
        self.assertEqual(self.category(), "without-parents")

    def test_context_changes_only_fill_and_does_not_mutate_models(self):
        before = copy.deepcopy((self.local, self.other))
        without = ET.fromstring(renderer.convert(self.local))
        with_context = ET.fromstring(renderer.convert(self.local, related_documents=[self.other]))
        self.assertNotEqual(ET.tostring(without), ET.tostring(with_context))
        for root in (without, with_context):
            for fill in root.iter("{" + renderer.Y + "}Fill"):
                fill.set("color", "ignored")
        self.assertEqual(ET.tostring(without), ET.tostring(with_context))
        self.assertEqual((self.local, self.other), before)

if __name__ == "__main__":
    unittest.main()
