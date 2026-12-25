"""Contract, semantic mapping, classification and CLI regression tests
for the technical renderer and the canonical GraphML entry point."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from graphml_env import requires_workspace  # noqa: E402

import create_graphml_diagram as entry  # noqa: E402
import graphml_render_tdm as export  # noqa: E402

NS = {"g": export.G, "y": export.Y}
DECISION = {"rationale": "Explicit test decision", "authority": "Test fixture"}

def table(tid, role="domain"):
    return {
        "id": tid, "schema": "review", "name": tid, "definition": "Test table",
        "source": {"kind": "entity", "entity": {"model": "test", "entity": tid}, "entityKind": role},
        "columns": [{"id": "id", "name": "id", "dataType": {"base": "integer"}, "nullable": False,
                     "default": None, "source": {"kind": "attribute", "attribute": {
                         "model": "test", "entity": tid, "attribute": "id"}}}],
        "primaryKey": {"id": tid + "-pk", "name": tid + "_pk", "columns": ["id"],
                       "timing": "not-deferrable", "source": {"identifiers": [], "decision": DECISION}},
        "uniqueConstraints": [], "foreignKeys": [], "checkConstraints": [], "indexes": []}

def fk(owner, target, fid=None):
    return {"id": fid or owner + "-fk", "name": (fid or owner + "-fk").replace("-", "_"),
            "columns": ["id"], "target": {"table": target, "columns": ["id"]},
            "source": {"model": "test", "relationship": "rel"}, "onDelete": "NO ACTION",
            "onUpdate": "RESTRICT", "match": "SIMPLE", "timing": "not-deferrable", "decision": DECISION}

def physical(doc):
    """Give the fixture its Table Codes and convention-based names.

    The contract requires both, so a fixture without them is not a TDM. This
    applies the same rules the generator does, which keeps the fixtures honest
    rather than exempt. Call it again after mutating a document.
    """
    tables = doc["tables"]
    reference = [t for t in tables if t["source"].get("entityKind") == "reference"]
    other = [t for t in tables if t not in reference]
    for first, group in ((101, reference), (120, other)):
        for n, t in enumerate(sorted(group, key=lambda t: t["name"])):
            t["code"] = first + n
    codes = {t["id"]: t["code"] for t in tables}
    for t in tables:
        t["primaryKey"]["name"] = f"PK_{t['code']}"
        for group, prefix in (("uniqueConstraints", "UC"), ("checkConstraints", "CK"),
                              ("indexes", "IX")):
            for n, c in enumerate(sorted(t[group], key=lambda c: c["id"]), start=1):
                c["name"] = f"{prefix}_{t['code']}_{n:02d}"
        counters = {}
        for c in sorted(t["foreignKeys"], key=lambda c: c["id"]):
            parent = codes[c["target"]["table"]]
            counters[parent] = counters.get(parent, 0) + 1
            c["name"] = f"FK_{t['code']}_{parent}_{counters[parent]:02d}"
    return doc

def document(*tables):
    return physical({"model": {"id": "test", "name": "Test", "version": "1.0.0",
                               "date": "2026-09-21", "definition": "Test model",
                               "target": {"databaseSystem": "postgresql"},
                               "basedOn": {"model": "test-ldm"}},
                     "tables": list(tables), "specializationDecisions": []})

def datum(element, key):
    return element.find(f"g:data[@key='{key}']", NS).text

def optional_datum(element, key):
    """The value of a data key the renderer writes only when the fact exists."""
    found = element.find(f"g:data[@key='{key}']", NS)
    return None if found is None else found.text

@requires_workspace
class MappingTests(unittest.TestCase):
    def setUp(self):
        self.parent = table("parent")
        self.child = table("child")
        self.child["foreignKeys"] = [fk("child", "parent")]
        self.doc = document(self.parent, self.child)

    def test_complete_source_roundtrip_and_topology(self):
        original = copy.deepcopy(self.doc)
        root = ET.fromstring(export.convert(self.doc))
        graph = root.find("g:graph", NS)
        self.assertEqual(json.loads(datum(graph, "document")), original)
        self.assertEqual(self.doc, original)
        nodes = graph.findall("g:node", NS)
        self.assertEqual(len(nodes), 2)  # the two tables; no legend node is drawn
        tables = [n for n in nodes if datum(n, "kind") == "table"]
        self.assertEqual({n.get("id") for n in tables}, {"t_parent", "t_child"})
        for n in tables:
            t = json.loads(datum(n, "table"))
            self.assertIn(t, original["tables"])
            self.assertIn("PK", datum(n, "label"))
            self.assertIn("integer", datum(n, "label"))
        edge = graph.find("g:edge", NS)
        self.assertEqual((edge.get("source"), edge.get("target")), ("t_child", "t_parent"))
        self.assertEqual(json.loads(datum(edge, "fk")), self.child["foreignKeys"][0])
        self.assertEqual(json.loads(datum(edge, "pairs")), [{"sourceId": "id", "sourceName": "id", "targetId": "id", "targetName": "id"}])

    def test_yed_supported_node_label_deserialization(self):
        # Regression: the XSD accepts FreeNodeLabelModel, but desktop yEd
        # raises "Deserialization of [y:FreeNodeLabelModel: null] not supported".
        # SmartNodeLabelModel is present in yEd's own saved realizer XML.
        root = ET.fromstring(export.convert(self.doc))
        labels = root.findall(".//y:NodeLabel", NS)
        self.assertTrue(labels)
        self.assertFalse(root.findall(".//y:FreeNodeLabelModel", NS))
        self.assertFalse(root.findall(".//y:FreeNodeLabelModelParameter", NS))
        for label in labels:
            self.assertEqual(label.get("modelName"), "internal")
            self.assertIn(label.get("modelPosition"), ("t", "c"))
            self.assertIsNone(label.find("y:LabelModel", NS))
            self.assertIsNone(label.find("y:ModelParameter", NS))

    def test_plain_is_standard_flat_graph_without_extensions(self):
        root = ET.fromstring(export.convert(self.doc, styled=False))
        self.assertEqual(root.tag, "{" + export.G + "}graphml")
        self.assertEqual(len(root.findall("g:graph/g:node", NS)), 2)
        self.assertFalse(any(e.tag.startswith("{" + export.Y + "}") for e in root.iter()))
        keys = {k.get("id"): k.get("for") for k in root.findall("g:key", NS)}
        for parent in root.iter():
            for d in parent.findall("g:data", NS):
                self.assertEqual(keys[d.get("key")], parent.tag.split("}")[1])

    def test_composite_pairs_preserve_order_and_column_order(self):
        for t in self.doc["tables"]:
            c = copy.deepcopy(t["columns"][0])
            c.update(id="z", name="second")
            t["columns"].append(c)
            t["primaryKey"]["columns"] = ["z", "id"]
        f = self.child["foreignKeys"][0]
        f["columns"], f["target"]["columns"] = ["id", "z"], ["z", "id"]
        graph = export.build_graph(self.doc, export.classify_tables(self.doc))
        export.validate_tdm(self.doc)
        self.assertEqual([(p["sourceName"], p["targetName"]) for p in graph.edges[0].pairs], [("id", "second"), ("second", "id")])
        label = "\n".join(graph.nodes[0].rows)
        # Column order is the contract's, and the node no longer quotes names.
        self.assertLess(label.index("id"), label.index("second"))
        # The label is the physical key name; the ordered pairs it stands for
        # are asserted above, and travel with the edge as graph data.
        self.assertEqual(graph.edges[0].label, f["name"])

    def test_special_characters_and_exact_qualified_names(self):
        self.parent["schema"] = 'Case & <schema>'
        self.parent["name"] = 'A."B"'
        self.parent["columns"][0]["name"] = "日本語<&>"
        out = export.convert(self.doc)
        root = ET.fromstring(out)
        self.assertIn(b"&amp;", out)
        self.assertIn(b"&lt;", out)
        self.assertEqual(json.loads(datum(root.find("g:graph", NS), "document")), self.doc)
        labels = "\n".join(datum(n, "label") for n in root.findall("g:graph/g:node", NS))
        # The node shows the physical name unquoted, so the name itself is
        # what has to survive XML escaping.
        self.assertIn('A."B"', labels)

    def test_postgresql_features_and_sql_preserved_not_evaluated(self):
        t = self.parent
        c = copy.deepcopy(t["columns"][0])
        c.update(id="amount", name="amount", dataType={"base": "numeric", "precision": 9, "scale": -2}, nullable=True,
                 default={"expression": "round(1.25::numeric, -2)", "decision": DECISION})
        t["columns"].append(c)
        t["uniqueConstraints"] = [{"id": "uq", "name": "unique_amount", "columns": ["amount"], "timing": "deferrable-initially-deferred",
                                   "nullsDistinct": False, "source": {"identifiers": [], "decision": DECISION}}]
        t["checkConstraints"] = [{"id": "check", "name": "amount_check", "expression": "amount >= 0 AND amount < 1000",
                                 "source": {"kind": "technical-rule", "rule": "fixture"}, "decision": DECISION}]
        t["indexes"] = [{"id": "idx", "name": "amount_index", "method": "btree", "unique": True, "nullsDistinct": True,
                         "keys": [{"column": "amount", "direction": "DESC", "nulls": "FIRST"}], "decision": DECISION}]
        physical(self.doc)   # the fixture changed; re-apply the convention
        root = ET.fromstring(export.convert(self.doc))
        label = datum(root.find("g:graph/g:node[@id='t_parent']", NS), "label")
        # The node shows the datatype. The options, the default, the check and
        # the index are no longer drawn; they are asserted where the renderer
        # still preserves them unevaluated, in the document data.
        self.assertIn("numeric(9,-2)", label)
        for gone in ["DEFAULT", "NULLS NOT DISTINCT", "deferrable-initially-deferred",
                     "CHECK", "btree"]:
            self.assertNotIn(gone, label)
        document = json.dumps(json.loads(datum(root.find("g:graph", NS), "document")))
        for fact in ["round(1.25::numeric, -2)", "deferrable-initially-deferred",
                     "btree", "DESC"]:
            self.assertIn(fact, document)
        self.assertEqual(json.loads(datum(root.find("g:graph", NS), "document")), self.doc)

    def test_all_contract_types(self):
        cases = [({"base": b}, b) for b in ["text", "smallint", "integer", "bigint", "boolean", "date", "uuid", "varchar", "numeric", "interval"]]
        cases += [({"base": "varchar", "length": 23}, "varchar(23)"), ({"base": "numeric", "precision": 4, "scale": 6}, "numeric(4,6)"),
                  ({"base": "timestamp", "precision": 0}, "timestamp(0) WITHOUT TIME ZONE"),
                  ({"base": "timestamptz", "precision": 6}, "timestamp(6) WITH TIME ZONE"),
                  ({"base": "time"}, "time WITHOUT TIME ZONE"), ({"base": "interval", "precision": 2}, "interval(2)")]
        for dtype, label in cases:
            with self.subTest(dtype=dtype):
                self.parent["columns"][0]["dataType"] = dtype
                export.validate_tdm(document(self.parent))
                self.assertEqual(export.postgres_type(dtype), label)

    def test_determinism_reordering_names_and_full_labels(self):
        self.assertEqual(export.convert(self.doc), export.convert(copy.deepcopy(self.doc)))
        a = export.build_graph(self.doc, export.classify_tables(self.doc))
        self.doc["tables"].reverse()
        b = export.build_graph(self.doc, export.classify_tables(self.doc))
        self.assertEqual(a.nodes, b.nodes)
        self.assertEqual(a.edges, b.edges)
        root = ET.fromstring(export.convert(self.doc, full_labels=True))
        # A full edge label names the tables by their physical names, unquoted.
        self.assertIn("child", datum(root.find("g:graph/g:edge", NS), "elabel"))
        self.child["name"] = "renamed"
        root = ET.fromstring(export.convert(self.doc))
        self.assertIsNotNone(root.find("g:graph/g:node[@id='t_child']", NS))

    def test_a_table_without_a_schema_is_unqualified_and_states_none(self):
        del self.parent["schema"]
        del self.child["schema"]
        export.validate_tdm(self.doc)
        self.assertEqual(export.qualified(self.parent), '"parent"')
        root = ET.fromstring(export.convert(self.doc))
        for node in root.findall("g:graph/g:node", NS):
            self.assertIsNone(optional_datum(node, "schema"))
        self.assertNotIn(b"public", export.convert(self.doc))

    def test_a_stated_schema_is_kept_beside_an_unqualified_table(self):
        del self.child["schema"]
        self.assertEqual(export.qualified(self.parent), '"review"."parent"')
        root = ET.fromstring(export.convert(self.doc))
        schemas = {n.get("id"): optional_datum(n, "schema") for n in root.findall("g:graph/g:node", NS)}
        self.assertEqual(schemas, {"t_parent": "review", "t_child": None})

    def test_unqualified_tables_share_one_namespace(self):
        del self.parent["schema"]
        del self.child["schema"]
        self.child["name"] = "parent"
        with self.assertRaises(export.ExportError):
            export.validate_tdm(self.doc)

    def test_an_unqualified_name_may_not_equal_a_qualified_one(self):
        # The implementer may place the unqualified table in `review` too.
        del self.child["schema"]
        self.child["name"] = "parent"
        with self.assertRaises(export.ExportError) as ctx:
            export.validate_tdm(self.doc)
        self.assertIn("review.parent", str(ctx.exception))

    def test_cycles_self_loops_parallel_fks_and_multiple_schemas(self):
        self.parent["foreignKeys"] = [fk("parent", "child"), fk("parent", "parent", "self")]
        self.child["foreignKeys"].append(fk("child", "parent", "parallel"))
        self.child["schema"] = "different"
        physical(self.doc)   # the fixture changed; re-apply the convention
        a = export.convert(self.doc)
        self.assertEqual(a, export.convert(self.doc))
        root = ET.fromstring(a)
        self.assertEqual(len(root.findall("g:graph/g:edge", NS)), 4)
        graph = export.build_graph(self.doc, export.classify_tables(self.doc))
        self.assertGreaterEqual(abs(graph.nodes[0].y - graph.nodes[1].y), min(n.height for n in graph.nodes))

    def test_unique_index_can_back_fk_and_pair_length_is_checked(self):
        self.parent["primaryKey"]["timing"] = "deferrable-initially-immediate"
        self.parent["indexes"] = [{"id": "backing", "name": "backing", "method": "btree", "unique": True,
            "nullsDistinct": True, "keys": [{"column": "id", "direction": "ASC", "nulls": "LAST"}], "decision": DECISION}]
        physical(self.doc)   # the fixture changed; re-apply the convention
        export.validate_tdm(self.doc)
        c = copy.deepcopy(self.child["columns"][0])
        c.update(id="second", name="second")
        self.child["columns"].append(c)
        self.child["foreignKeys"][0]["columns"].append("second")
        with self.assertRaisesRegex(export.ExportError, "Invalid FK column pairing"):
            export.convert(self.doc)

    def test_generic_graphml_reader(self):
        try:
            import networkx
        except ImportError:
            self.skipTest("Optional independent GraphML reader is not installed")
        import io
        graph = networkx.read_graphml(io.BytesIO(export.convert(self.doc, styled=False)))
        self.assertEqual(set(graph.nodes), {"t_parent", "t_child"})
        self.assertEqual(set(graph.edges), {("t_child", "t_parent")})
        self.assertEqual(json.loads(graph.nodes["t_parent"]["semantic.table"]), self.parent)

class ClassificationTests(unittest.TestCase):
    def test_roles_and_precedence_without_name_heuristics(self):
        ref, assoc, ordinary, parent = table("ref", "reference"), table("assoc", "associative"), table("ref-misleading"), table("parent")
        junction = table("arbitrary-name")
        junction["source"] = {"kind": "relationship", "relationship": {"model": "test", "relationship": "rel"}, "decision": DECISION}
        junction["foreignKeys"] = [fk("arbitrary-name", "parent")]
        assoc["foreignKeys"] = [fk("assoc", "ref")]
        parent["foreignKeys"] = [fk("parent", "assoc"), fk("parent", "arbitrary-name", "second")]
        ordinary["foreignKeys"] = [fk("ref-misleading", "ref-misleading")]
        doc = document(ref, assoc, ordinary, parent, junction)
        roles = export.classify_tables(doc)
        self.assertEqual({k: v[0] for k, v in roles.items()}, {"ref": "reference", "assoc": "junction", "ref-misleading": "ordinary", "parent": "parent", "arbitrary-name": "junction"})
        root = ET.fromstring(export.convert(doc))
        expected = {"ref": "#E8F5E9", "assoc": "#FFFFFF", "ref-misleading": "#E3F2FD", "parent": "#E3F2FD", "arbitrary-name": "#FFFFFF"}
        for tid, colour in expected.items():
            n = root.find(f"g:graph/g:node[@id='t_{tid}']", NS)
            self.assertEqual(n.find("g:data/y:ShapeNode/y:Fill", NS).get("color"), colour)
            self.assertEqual(datum(n, "role"), roles[tid][0])

    def test_two_fks_do_not_make_junction_and_missing_fk_is_not_invented(self):
        a, b, c = table("a"), table("b"), table("c")
        c["foreignKeys"] = [fk("c", "a"), fk("c", "b", "other")]
        c["columns"][0]["source"] = {"kind": "relationship", "relationship": {"model": "test", "relationship": "external"},
                                    "referencedAttribute": {"model": "external", "entity": "outside", "attribute": "code"}}
        doc = document(a, b, c)
        self.assertEqual(export.classify_tables(doc)["c"][0], "ordinary")
        root = ET.fromstring(export.convert(doc, styled=False))
        self.assertEqual(len(root.findall("g:graph/g:edge", NS)), 2)
        self.assertTrue(any("without a declared matching FK" in f for f in export.review_findings(doc)))

@requires_workspace
class ValidationTests(unittest.TestCase):
    def setUp(self):
        a, b = table("a"), table("b")
        b["foreignKeys"] = [fk("b", "a")]
        self.doc = document(a, b)

    def test_invalid_inputs_are_rejected(self):
        def bad_target(d): d["tables"][1]["foreignKeys"][0]["target"]["table"] = "missing"
        def bad_column(d): d["tables"][1]["foreignKeys"][0]["target"]["columns"] = ["missing"]
        def nullable_pk(d): d["tables"][0]["columns"][0]["nullable"] = True
        def duplicate_id(d): d["tables"][1]["primaryKey"]["id"] = "a-pk"
        def duplicate_name(d): d["tables"][1]["name"] = "a"
        def duplicate_col(d): d["tables"][0]["columns"].append(copy.deepcopy(d["tables"][0]["columns"][0]))
        def wrong_type(d): d["tables"][0]["columns"][0]["dataType"] = {"base": "string"}
        def unsupported(d): d["tables"][0]["columns"][0]["identity"] = "always"
        def target_not_unique(d): d["tables"][0]["primaryKey"]["timing"] = "deferrable-initially-immediate"
        def bad_xml(d): d["model"]["name"] = "bad\x01"
        def wrong_platform(d): d["model"]["target"]["databaseSystem"] = "mysql"
        def missing_decision(d): d["tables"][0]["source"]["kind"] = "concrete-subtype"
        def bad_date(d): d["model"]["date"] = "2026-02-30"
        for change in [bad_target, bad_column, nullable_pk, duplicate_id, duplicate_name, duplicate_col, wrong_type,
                       unsupported, target_not_unique, bad_xml, wrong_platform, missing_decision, bad_date]:
            with self.subTest(change=change.__name__):
                doc = copy.deepcopy(self.doc)
                change(doc)
                with self.assertRaises(export.ExportError):
                    export.convert(doc)

    def test_cli_failure_does_not_replace_existing_output_or_source(self):
        with tempfile.TemporaryDirectory() as directory:
            inp, out = Path(directory) / "model.json", Path(directory) / "model.graphml"
            inp.write_text(json.dumps(self.doc), encoding="utf-8")
            before = inp.read_bytes()
            cmd = [sys.executable, str(ROOT / "scripts/create_graphml_diagram.py"),
                   "--input", str(inp), "--output", str(out)]
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            saved = out.read_bytes()
            run = subprocess.run(cmd[:-1] + [str(inp)], capture_output=True)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(inp.read_bytes(), before)
            inp.write_text('{"tables":[]}', encoding="utf-8")
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(out.read_bytes(), saved)

    def test_duplicate_json_members_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "bad.json"
            p.write_text('{"model":{},"model":{}}', encoding="utf-8")
            with self.assertRaisesRegex(entry.TransformError, "duplicate JSON member"):
                entry.read_document(p)

if __name__ == "__main__":
    unittest.main()
