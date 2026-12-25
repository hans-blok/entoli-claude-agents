"""The model contract determines the notation. The caller does not choose it.

    model contract
         │
         ├──────────────┬──────────────┐
         ▼              ▼              ▼
        CDM            LDM            TDM
         │              │              │
    conceptual        Barker      PostgreSQL
     notation        notation       physical
         │              │              │
         └──────────────┼──────────────┘
                        ▼
                 shared GraphML emitter

These tests are about that architecture rather than about any one diagram:
that each layer reaches exactly one notation, that nothing outside the
validated contract selects it, and that what each notation draws is what its
layer actually states.

Self-tests of the tool (entoli-claude-agents): what needs no model of a workspace. The
cases that render the real models of entoli-adm stay in entoli-adm/tests/test_contract_driven_notation.py."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from graphml_env import requires_workspace  # noqa: E402

import create_graphml_diagram as entry  # noqa: E402
import graphml_emitter as emitter  # noqa: E402
import graphml_render_model  # noqa: E402
import graphml_render_tdm  # noqa: E402

CLI = [sys.executable, str(ROOT / "scripts/create_graphml_diagram.py")]

@requires_workspace
class TheContractSelectsTheNotation(unittest.TestCase):
    """Requirements 1-3, 7."""

    def test_the_mapping_is_stated_once_and_covers_every_contract(self):
        self.assertEqual(
            {name: (c.model, c.notation) for name, c in entry.MODEL_CONTRACTS.items()},
            {entry.LOGICAL_SCHEMA: ("LDM", "Barker"),
             entry.TECHNICAL_SCHEMA: ("TDM", "PostgreSQL physical")})

    def test_an_unsupported_contract_fails_clearly(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "x.json"
            source.write_text('{"nothing": "that matches a contract"}', encoding="utf-8")
            with self.assertRaises(entry.TransformError):
                entry.transform(source, Path(d) / "out.graphml")

@requires_workspace
class TheCallerCannotChooseTheNotation(unittest.TestCase):
    """Requirements 4-6."""

    def test_the_cli_offers_no_notation_option(self):
        help_text = subprocess.run(CLI + ["--help"], capture_output=True,
                                   text=True).stdout
        for forbidden in ("--notation", "--model-type", "--barker",
                          "--conceptual", "--physical", "--edge-labels", "--plain"):
            self.assertNotIn(forbidden, help_text)

    def test_no_renderer_takes_a_notation_argument(self):
        import inspect
        for fn in (graphml_render_model.render_conceptual_model,
                   graphml_render_model.render_logical_data_model,
                   graphml_render_tdm.convert):
            with self.subTest(fn=fn.__name__):
                self.assertNotIn("notation", inspect.signature(fn).parameters)

@requires_workspace
class TheRendererLeavesTheSourceAlone(unittest.TestCase):
    """Moved here when test_create_graphml_diagram.py was retired: the two
    guarantees that hold for every layer and belong to no notation."""

    def test_a_repeated_json_member_is_rejected_for_every_layer(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "bad.json"
            source.write_text('{"model":{},"model":{}}', encoding="utf-8")
            with self.assertRaisesRegex(entry.TransformError, "duplicate JSON member"):
                entry.read_document(source)

class OneSharedEmitter(unittest.TestCase):
    """Requirements 20-22."""

    def test_no_renderer_holds_a_graphml_namespace_or_serialiser_of_its_own(self):
        for module in ("graphml_render_model.py", "graphml_render_tdm.py",
                       "create_graphml_diagram.py"):
            source = (ROOT / "scripts" / module).read_text(encoding="utf-8")
            with self.subTest(module=module):
                self.assertNotIn("graphml.graphdrawing.org", source)
                self.assertNotIn("ET.tostring", source)

if __name__ == "__main__":
    unittest.main()
