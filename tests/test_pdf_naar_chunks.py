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

    def test_tekst_voor_eerste_kop_titel_telt_niet_mee(self):
        pdf = self.dir / "zzz naam.pdf"  # deze woorden staan niet in de PDF
        doc = fitz.open()
        pagina = doc.new_page()
        pagina.insert_text((50, 80), "Tekst zonder kop erboven, met een punt.", fontsize=11)
        pagina.insert_text((50, 130), "Eerste kop", fontsize=18, fontname="hebo")
        pagina.insert_text((50, 160), "Tekst onder de kop, ook met een punt.", fontsize=11)
        doc.save(pdf)
        doc.close()

        code, _, fout = draai(str(pdf))
        self.assertEqual(code, 0, fout)
        uitvoer = self.dir / "zzz naam-chunks"
        self.assertIn("# zzz naam", (uitvoer / "01-zzz-naam.md").read_text(encoding="utf-8"))
        self.assertIn("[zzz naam](01-zzz-naam.md)", (uitvoer / "00-index.md").read_text(encoding="utf-8"))

        orig = pnc.maak_chunks

        def verlies(*a, **k):  # laat de tekst vóór de eerste kop vallen
            chunks = orig(*a, **k)
            chunks[0].items = []
            return chunks

        with mock.patch.object(pnc, "maak_chunks", side_effect=verlies):
            code, _, fout = draai(str(pdf), "--output", str(self.dir / "uit"))
        self.assertEqual(code, 1)
        self.assertIn("niet in de chunks", fout)

    def test_voetregel_buiten_smalle_rand_weg_herhaalde_inhoud_blijft(self):
        pdf = self.dir / "voet.pdf"
        doc = fitz.open()
        for n in range(1, 6):
            p = doc.new_page(width=612, height=792)
            p.insert_text((90, 100 + 20 * n), f"Eigen tekst van blad {'abcde'[n - 1]}, met een punt.", fontsize=12)
            p.insert_text((90, 400), "Herhaalde zin midden op de pagina.", fontsize=12)
            p.insert_text((90, 730), "Vaste voettekst van de uitgever.", fontsize=10)  # boven op 91%
            p.insert_text((480, 730), f"blad -{n}-", fontsize=10)
            p.insert_text((90, 742), "Aangeboden door de uitgever.", fontsize=10)
        doc.save(pdf)
        doc.close()

        code, uit, fout = draai(str(pdf), "--max-woorden", "20")
        self.assertEqual(code, 0, fout)
        tekst = "".join(p.read_text(encoding="utf-8") for p in (self.dir / "voet-chunks").glob("*.md"))
        for weg in ("Vaste voettekst", "Aangeboden door", "blad -"):
            self.assertNotIn(weg, tekst)
        self.assertEqual(tekst.count("Herhaalde zin midden op de pagina."), 5)
        self.assertIn("overgeslagen kop-/voetregels: 15", uit)
        self.assertIn("5x (pagina 1-5): Vaste voettekst van de uitgever.", uit)

    def test_herhaalde_regel_onderaan_doorlopende_tekst_blijft(self):
        def regel(pagina, y, tekst):
            return pnc.Regel(pagina=pagina, tekst=tekst, grootte=10, vet=False, boven=y, onder=y + 11, links=90)

        # de laatste regel staat op elke pagina gelijk, maar zonder witruimte aan de tekst erboven
        regels = [[regel(p, 678, f"tekst {'abc'[p - 1]}"), regel(p, 690, "zelfde slot")] for p in (1, 2, 3)]
        over, weg = pnc.haal_kop_voetregels(regels, [792, 792, 792])
        self.assertEqual(weg, [])
        self.assertEqual(sum(len(x) for x in over), 6)

    def test_ontbrekend_bestand_geeft_code_2(self):
        code, _, fout = draai(str(self.dir / "bestaat-niet.pdf"))
        self.assertEqual(code, 2)
        self.assertIn("geen bestand", fout)


# volle regel: ruim 400 punten breed bij 11 pt, zonder eindteken
VOL = "de lange zin loopt hier door tot vlak bij de rechterkant van de kolom en gaat"


class OpmaakTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def chunks(self, regels, paginaformaat=(595, 842)) -> str:
        """Maakt één pagina met regels (x, y, tekst[, grootte[, font]]) en geeft de tekst van alle chunks."""
        pdf = self.dir / "proef.pdf"
        doc = fitz.open()
        pagina = doc.new_page(width=paginaformaat[0], height=paginaformaat[1])
        for x, y, tekst, *rest in regels:
            grootte = rest[0] if rest else 11
            font = rest[1] if len(rest) > 1 else "helv"
            pagina.insert_text((x, y), tekst, fontsize=grootte, fontname=font)
        doc.save(pdf)
        doc.close()
        code, _, fout = draai(str(pdf))
        self.assertEqual(code, 0, fout)
        uit = self.dir / "proef-chunks"
        return "\n".join(
            p.read_text(encoding="utf-8").split("\n---\n", 1)[1] for p in sorted(uit.glob("*.md")) if p.name != "00-index.md"
        )

    def test_a1_symbooltekens_herkennen(self):
        def span(font, tekst):
            return {"font": font, "text": tekst}

        for font, teken in (("Wingdings-Regular", "ª "), ("ABCDEF+Wingdings", "q"), ("SymbolMT", "• "), ("Symbol", "\uf0b7")):
            self.assertTrue(pnc._is_symboolteken(span(font, teken)), (font, teken))
        for font, teken in (("Symbol", "α"), ("Symbol", "="), ("SegoeUISymbol", "•"), ("Helvetica", "ª"), ("Wingdings", "ªª")):
            self.assertFalse(pnc._is_symboolteken(span(font, teken)), (font, teken))

    def test_a1_symboolteken_wordt_lijstteken_en_telt_niet_als_woord(self):
        # de ingebouwde lettertypes hebben geen Wingdings; 'ª' speelt hier het symboolteken
        with mock.patch.object(pnc, "_is_symboolteken", lambda s: s["text"].strip() == "ª"):
            tekst = self.chunks(
                [
                    (90, 100, "Het doel is:"),
                    (108, 130, "ª", 11, "tiro"),
                    (118, 130, "eerste verzonnen punt."),
                    (108, 145, "ª", 11, "tiro"),
                    (130, 145, "tweede verzonnen punt."),  # ruime tabsprong: aparte regel in de PDF
                ]
            )
        self.assertNotIn("ª", tekst)
        self.assertIn("- eerste verzonnen punt.\n- tweede verzonnen punt.", tekst)

    def test_a2_korte_regels_blijven_los_een_volle_regel_loopt_door(self):
        tekst = self.chunks(
            [
                (90, 100, VOL),
                (90, 114, VOL),
                (90, 128, VOL),
                (90, 142, "verder tot het einde."),
                (90, 180, "Gegeven: boer verkoopt kaas"),
                (126, 194, "boer heeft een kraam op de markt"),
                (126, 208, "klant koopt kaas"),
            ]
        )
        self.assertIn(f"{VOL} {VOL} {VOL} verder tot het einde.", tekst)
        self.assertIn("Gegeven: boer verkoopt kaas\n\nboer heeft een kraam op de markt\n\nklant koopt kaas", tekst)

    def test_a2_niet_op_een_liggende_pagina(self):
        tekst = self.chunks(
            [(90, 100, VOL), (90, 114, VOL), (90, 128, VOL), (90, 180, "tekstvak met een"), (90, 194, "korte regel")],
            paginaformaat=(842, 595),
        )
        self.assertIn("tekstvak met een korte regel", tekst)

    def test_a3_koppelteken_aan_regeleinde(self):
        self.assertEqual(pnc._plak("een door-", "loop van werk"), "een door-loop van werk")
        for voegwoord in ("en", "of", "and", "or"):
            self.assertEqual(pnc._plak("voor-", f"{voegwoord} nadelen"), f"voor- {voegwoord} nadelen")
        self.assertEqual(pnc._plak("los streepje -", "daarna"), "los streepje - daarna")
        tekst = self.chunks([(90, 100, "Dit is een voorbeeld van een her-"), (90, 114, "gebruikte kist.")])
        self.assertIn("een her-gebruikte kist.", tekst)

    def test_a3_niet_plakken_tussen_twee_kolommen(self):
        tekst = self.chunks([(90, 100, "Linker vak met een voor-"), (350, 104, "rechter vak met andere tekst.")])
        self.assertIn("een voor- rechter vak", tekst)

    def test_a4_ingesprongen_vette_regel_is_geen_kop(self):
        tekst = self.chunks(
            [
                (90, 80, "Hoofdstuk", 11, "hebo"),
                (90, 110, "Tekst bij de kop, met een punt."),
                (90, 130, "Nog een gewone regel, met een punt."),
                (126, 160, "Nieuwe versie", 11, "hebo"),
                (162, 190, "De verbeterde zin, met een punt."),
            ]
        )
        self.assertIn("# Hoofdstuk", tekst)
        self.assertIn("Nieuwe versie", tekst)
        self.assertNotRegex(tekst, r"(?m)^#+ Nieuwe versie")

    def test_a5_gedachtestreepje_in_doorlopende_zin(self):
        tekst = self.chunks(
            [
                (90, 100, VOL),
                (90, 114, VOL),
                (90, 128, VOL),
                (90, 142, "- zoals in dit voorbeeld."),
                (90, 180, "Neem mee:"),
                (90, 194, "- appels"),
                (90, 208, "- peren"),
            ]
        )
        self.assertIn(f"{VOL} - zoals in dit voorbeeld.", tekst)
        self.assertIn("- appels\n- peren", tekst)

    def test_a6_voetnoot_als_citaat_achter_de_sectie(self):
        tekst = self.chunks(
            [
                (90, 80, "Eerste kop", 16, "hebo"),
                (90, 110, "Een bewering met een verwijzing."),
                (90 + fitz.get_text_length("Een bewering met een verwijzing.", "helv", 11), 106, "1", 6),
                (90, 140, "Nog een alinea in dezelfde sectie."),
                (90, 200, "Tweede kop", 16, "hebo"),
                (90, 230, "Tekst onder de tweede kop."),
                (90, 760, "1", 6),
                (96, 763, "Zie het verzonnen handboek.", 9),
            ]
        )
        self.assertRegex(tekst, r"(?s)dezelfde sectie\.\n\n> 1 ?Zie het verzonnen handboek\..*Tweede kop")

    def test_a6_genummerd_lijstje_in_kleine_letters_is_geen_voetnoot(self):
        tekst = self.chunks([(90, 100, "Gewone tekst met genoeg woorden om de broodtekst te zijn."), (90, 700, "1. klein punt", 8)])
        self.assertNotIn(">", tekst)

    def test_a7_tabel_vraagt_twee_gevulde_cellen(self):
        self.assertEqual(pnc._tabel_markdown([["Logo", ""], ["", ""]]), "")
        self.assertIn("| Logo | Naam |", pnc._tabel_markdown([["Logo", "Naam"], ["", ""]]))

    def test_a8_onderkoppen_in_de_index_zonder_andere_indeling(self):
        self.chunks(
            [
                (90, 80, "1.0 Hoofdstuk", 18, "hebo"),
                (90, 110, "1.1 Onderdeel", 11, "hebo"),
                (90, 140, "Tekst bij het onderdeel."),
            ]
        )
        uit = self.dir / "proef-chunks"
        self.assertEqual(len(list(uit.glob("*.md"))), 2)  # één chunk plus de index
        self.assertRegex((uit / "00-index.md").read_text(encoding="utf-8"), r"(?m)^  - 1\.1 Onderdeel$")


if __name__ == "__main__":
    unittest.main()
