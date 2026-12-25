"""
graphml_env.py — testomgeving voor de GraphML-tools in entoli-claude-agents.

Doel: Zet scripts/ op sys.path en kiest de modelworkspace voor de tests; de tools bevatten zelf geen schema's en geen ldm_boundary.py, die komen uit een modelworkspace.
Herkomst: script-schrijver, 2026-12-21; de GraphML-scripts verhuisden uit entoli-adm en hun tests op synthetische documenten verhuisden mee.
Soort: module
Aanroep: import graphml_env; @graphml_env.requires_workspace (vanuit een test in tests/)
Invoer: omgevingsvariabele ENTOLI_MODEL_WORKSPACE; anders de map ../entoli-adm naast deze repository.
Uitvoer: sys.path en ENTOLI_MODEL_WORKSPACE zijn ingesteld (ook voor subprocessen van de test); requires_workspace slaat een test over als de workspace database/schemas of scripts/ldm_boundary.py mist.
Afhankelijkheden: Python 3.11+ (alleen standaardbibliotheek)
Wijzigt: niets (alleen sys.path en os.environ in het lopende proces)
Levenscyclus: herbruikbaar
Aanroeppunten: tests/test_graphml_render_model.py, test_graphml_render_tdm.py, test_tdm_graphml_fills.py, test_contract_driven_notation.py
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

ENV = "ENTOLI_MODEL_WORKSPACE"
WORKSPACE = Path(os.environ.get(ENV) or ROOT.parent / "entoli-adm")
WORKSPACE_AVAILABLE = ((WORKSPACE / "database" / "schemas").is_dir()
                       and (WORKSPACE / "scripts" / "ldm_boundary.py").is_file())
if WORKSPACE_AVAILABLE:
    os.environ[ENV] = str(WORKSPACE)

requires_workspace = unittest.skipUnless(
    WORKSPACE_AVAILABLE,
    f"no model workspace with database/schemas and scripts/ldm_boundary.py at {WORKSPACE}; "
    f"set {ENV}")
