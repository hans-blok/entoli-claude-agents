"""
Tests voor scripts/pdf_naar_chunks.py.

De PDF's worden in de test met PyMuPDF gemaakt; er is geen bestand nodig.
Draaien: python -m unittest tests.test_pdf_naar_chunks  (vanuit de hoofdmap)
"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fitz  # noqa: E402

import pdf_naar_chunks as pnc  # noqa: E402


def maak_pdf(pad: Path) -> None:
    """Twee pagina's: titel, twee genummerde koppen, een lange alinea en een lijst; voetregel '1 / 2'."""
    doc = fitz.open()
    lang = " ".join(f"woord{i}" for i in range(1, 31))  # 30 woorden per alinea

    def schrijf(pagina, y, tekst, grootte=11, font="helv"):
        woorden = tekst.split()
        regels = [" ".join(woorden[i : i + 9]) for i in range(0, len(woorden), 9)]
        for regel in regels:
            pagina.insert_text((50, y), regel, fontsize=grootte, fontname=font)
            y += grootte * 1.4
        return y

    p1 = doc.new_page()
    y = schrijf(p1, 80, "Testnotitie over chunks", 24, "hebo")
    y = schrijf(p1, y + 20, "Dit is de inleiding van de notitie en hoort bij de titel.")
    y = schrijf(p1, y + 30, "1. Eerste onderwerp", 16, "hebo")
    y = schrijf(p1, y + 14, "Een korte alinea onder de eerste kop.")
    y = schrijf(p1, y + 30, "2. Tweede onderwerp", 16, "hebo")
    for n in range(3):  # drie alinea's van 30 woorden: samen 90 woorden
        y = schrijf(p1, y + 14, f"Alinea{n} " + lang)
    p1.insert_text((290, 800), "1 / 2", fontsize=7)

    p2 = doc.new_page()
    y = schrijf(p2, 80, "3. Derde onderwerp", 16, "hebo")
    y = schrijf(p2, y + 14, "Voor het derde onderwerp is nodig:")
    for item in ("\u2022 eerste punt van de lijst", "\u2022 tweede punt van de lijst"):
        y = schrijf(p2, y + 2, item)
    p2.insert_text((290, 800), "2 / 2", fontsize=7)
    doc.save(pad)
    doc.close()


def draai(*args: str) -> tuple[int, str, str]:
    uit, fout = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(uit), contextlib.redirect_stderr(fout):
        code = pnc.main(list(args))
    return code, uit.getvalue(), fout.getvalue()


class PdfNaarChunksTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.pdf = self.dir / "Test Notitie.pdf"
        maak_pdf(self.pdf)

    def tearDown(self):
        self._tmp.cleanup()

    def test_standaard_uitvoermap_en_splitsing_op_koppen(self):
        code, _, _ = draai(str(self.pdf))
        self.assertEqual(code, 0)
        uitvoer = self.dir / "Test Notitie-chunks"
        namen = sorted(p.name for p in uitvoer.glob("*.md"))
        self.assertEqual(
            namen,
            [
                "00-index.md",
                "01-testnotitie-over-chunks.md",
                "02-1-eerste-onderwerp.md",
                "03-2-tweede-onderwerp.md",
                "04-3-derde-onderwerp.md",
            ],
        )

    def test_front_matter_en_index(self):
        draai(str(self.pdf))
        uitvoer = self.dir / "Test Notitie-chunks"
        tekst = (uitvoer / "04-3-derde-onderwerp.md").read_text(encoding="utf-8")
        kop = tekst.split("---")[1]
        for veld in ("auteur", "datum_aanmaak", "datum_laatste_wijziging", "doel", "bron-pdf", "paginabereik", "chunknummer"):
            self.assertRegex(kop, rf"(?m)^{veld}: ")
        self.assertIn('auteur: "hans-blok"', kop)
        self.assertIn('paginabereik: "2"', kop)
        self.assertIn("chunknummer: 4", kop)
        self.assertIn("- eerste punt van de lijst", tekst)  # lijstteken wordt een Markdown-lijst
        index = (uitvoer / "00-index.md").read_text(encoding="utf-8")
        self.assertIn("(02-1-eerste-onderwerp.md)", index)
        self.assertIn("(04-3-derde-onderwerp.md)", index)
        self.assertNotIn("1 / 2", "".join(p.read_text(encoding="utf-8") for p in uitvoer.glob("0[1-4]*.md")))

    def test_lange_chunk_splitst_op_alinea_grenzen(self):
        code, _, _ = draai(str(self.pdf), "--max-woorden", "40")
        self.assertEqual(code, 0)
        delen = sorted((self.dir / "Test Notitie-chunks").glob("*tweede-onderwerp*.md"))
        self.assertEqual(len(delen), 3)  # drie alinea's van 30 woorden, maximum 40
        for deel in delen:
            tekst = deel.read_text(encoding="utf-8")
            alineas = re.findall(r"(?m)^Alinea\d ", tekst)
            self.assertEqual(len(alineas), 1)  # nooit een alinea doormidden
            self.assertRegex(tekst, r'(?m)^deel: "\d van 3"')

    def test_woorden_van_chunks_gelijk_aan_pdf(self):
        draai(str(self.pdf))
        verwacht = pnc.Counter(pnc.woorden("\n".join(p.get_text() for p in fitz.open(self.pdf))))
        actueel = pnc.Counter()
        for p in (self.dir / "Test Notitie-chunks").glob("0[1-9]*.md"):
            actueel.update(pnc.woorden(p.read_text(encoding="utf-8").split("---", 2)[2]))
        actueel.update(pnc.woorden("1 / 2 2 / 2"))  # de overgeslagen voetregels
        self.assertEqual(verwacht, actueel)

    def test_opnieuw_draaien_wijzigt_niets(self):
        uitvoer = self.dir / "uit"
        draai(str(self.pdf), "--output", str(uitvoer))
        voor = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in uitvoer.glob("*.md")}
        code, tekst, _ = draai(str(self.pdf), "--output", str(uitvoer))
        na = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in uitvoer.glob("*.md")}
        self.assertEqual(code, 0)
        self.assertEqual(voor, na)
        self.assertIn("nieuw: 0, gewijzigd: 0", tekst)
        self.assertEqual(draai(str(self.pdf), "--output", str(uitvoer), "--check")[0], 0)

    def test_check_schrijft_niets_en_meldt_verschil(self):
        uitvoer = self.dir / "uit"
        code, _, _ = draai(str(self.pdf), "--output", str(uitvoer), "--check")
        self.assertEqual(code, 1)
        self.assertFalse(uitvoer.exists())

    def test_verouderde_chunks_verdwijnen_eigen_bestanden_blijven(self):
        uitvoer = self.dir / "uit"
        draai(str(self.pdf), "--output", str(uitvoer), "--max-woorden", "40")
        (uitvoer / "notities.md").write_text("eigen bestand\n", encoding="utf-8")
        draai(str(self.pdf), "--output", str(uitvoer))
        self.assertFalse(list(uitvoer.glob("*deel-2*")))
        self.assertTrue((uitvoer / "notities.md").exists())

    def test_mislukte_controle_geeft_code_1_en_schrijft_niets(self):
        uitvoer = self.dir / "uit"
        with mock.patch.object(pnc, "maak_chunks", return_value=[]):
            code, _, fout = draai(str(self.pdf), "--output", str(uitvoer))
        self.assertEqual(code, 1)
        self.assertFalse(uitvoer.exists())
        self.assertIn("niets geschreven", fout)

        orig = pnc.maak_chunks

        def verlies(*a, **k):  # laat een alinea vallen
            chunks = orig(*a, **k)
            chunks[1].items = chunks[1].items[:-1] if len(chunks[1].items) > 1 else chunks[1].items
            chunks[2].items = chunks[2].items[:1]
            return chunks

        with mock.patch.object(pnc, "maak_chunks", side_effect=verlies):
            code, _, fout = draai(str(self.pdf), "--output", str(uitvoer))
        self.assertEqual(code, 1)
        self.assertFalse(uitvoer.exists())
        self.assertIn("niet in de chunks", fout)

    def test_ontbrekend_bestand_geeft_code_2(self):
        code, _, fout = draai(str(self.dir / "bestaat-niet.pdf"))
        self.assertEqual(code, 2)
        self.assertIn("geen bestand", fout)


if __name__ == "__main__":
    unittest.main()
