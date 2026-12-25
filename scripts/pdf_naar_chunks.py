"""
pdf_naar_chunks.py — zet een willekeurige PDF om in Markdown-chunks met front matter en een index.

Doel: Leest een PDF met PyMuPDF, herkent koppen (lettergrootte of vet, anders genummerde of losstaande korte regels), splitst op koppen, splitst een stuk dat langer is dan --max-woorden op alinea-grenzen en schrijft per chunk een .md met YAML front matter, plus 00-index.md. Controleert eerst dat de woorden van alle chunks samen gelijk zijn aan de woorden van de PDF; zo niet, dan schrijft het niets en eindigt het met code 1.
Herkomst: script-schrijver, 2026-12-22; opdracht om een PDF-notitie (EMS besluiten) in chunks te zetten. Ideeën (paginalezer, regelnormalisatie, woordcontrole) komen uit mijn-kennisbank/scripts/bron_naar_chunks.py; de code is eigen, want dat script is registergedreven en voor reglementen.
Soort: CLI
Aanroep: python scripts/pdf_naar_chunks.py <pdf> [--output <map>] [--max-woorden N] [--check]
Invoer: <pdf>, een PDF met tekstlaag (een gescande PDF zonder tekst geeft een foutmelding). --max-woorden is het maximum aantal woorden per chunk (standaard 400).
Uitvoer: een samenvatting op stdout. Standaard in <pdfmap>/<pdfnaam-zonder-ext>-chunks/: NN-<kop>.md per chunk en 00-index.md, UTF-8, met front matter (auteur, datum_aanmaak, datum_laatste_wijziging, doel, titel, bron-pdf, paginabereik, chunknummer). Afsluitcode 0 bij gelukt, 1 bij een mislukte woordcontrole of (met --check) bij een verschil met de map, 2 bij een gebruiksfout of onleesbare PDF.
Afhankelijkheden: Python 3.11+, PyMuPDF (import fitz, 1.23 of hoger voor tabellen)
Wijzigt: alleen de uitvoermap (--output): schrijft nieuwe of gewijzigde chunkbestanden en 00-index.md, en verwijdert daarin chunkbestanden van een eerdere run die niet meer bestaan (alleen bestanden met front matterveld bron-pdf). Een bestand met gelijke inhoud blijft ongemoeid, ook de datum. De PDF wijzigt niet. Met --check schrijft het niets.
Levenscyclus: herbruikbaar
Aanroeppunten: geen bekend
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

AUTEUR = "hans-blok"
STANDAARD_MAX_WOORDEN = 400
KOP_FACTOR = 1.1  # een regel groter dan dit maal de broodtekst is een kop
MAX_KOP_WOORDEN = 14
RAND = 0.07  # bovenste en onderste deel van de pagina waar kop- en voetregels staan
ALINEA_GAP = 0.45  # witruimte tussen regels, als deel van de lettergrootte, vanaf waar een nieuwe alinea begint
LIJSTTEKEN = re.compile(r"^[•◦▪▫‣·●○■□➢➤–—*\-\uf0b7\ufffd]\s+")
EINDTEKEN = (".", ";", ",", ":", "!", "?")


@dataclass
class Regel:
    pagina: int
    tekst: str
    grootte: float
    vet: bool
    boven: float
    onder: float
    links: float
    lijstteken: bool = False


@dataclass
class Item:
    soort: str  # kop | alinea | lijst | tabel
    tekst: str
    pagina: int
    niveau: int = 0  # alleen bij een kop


@dataclass
class Chunk:
    titel: str
    niveau: int
    items: list[Item]  # zonder de eerste kop
    paginas: list[int]
    deel: int = 1
    delen: int = 1
    bestand: str = ""
    nummer: int = 0

    def markdown(self) -> str:
        blokken: list[str] = []
        vorige = None
        for it in self.items:
            if it.soort == "lijst" and vorige == "lijst":
                blokken[-1] += "\n" + it.tekst
            else:
                blokken.append(it.tekst)
            vorige = it.soort
        return "\n\n".join(blokken)


def woorden(tekst: str) -> list[str]:
    return re.findall(r"\w+", tekst.lower())


# ---------------------------------------------------------------------------
# PDF lezen
# ---------------------------------------------------------------------------


def _is_vet(span: dict) -> bool:
    return bool(span["flags"] & 16) or "bold" in span["font"].lower() or "black" in span["font"].lower()


def _is_mono(span: dict) -> bool:
    naam = span["font"].lower()
    return bool(span["flags"] & 8) or any(m in naam for m in ("mono", "courier", "consolas"))


def _regel_tekst(spans: list[dict]) -> str:
    """Tekst van een regel; een niet-lege monospace-reeks komt tussen backticks."""
    delen: list[str] = []
    mono: list[str] = []

    def sluit() -> None:
        if mono:
            code = "".join(mono)
            kern = code.strip()
            if kern:
                voor = " " if code[:1].isspace() else ""
                na = " " if code[-1:].isspace() else ""
                delen.append(f"{voor}`{kern}`{na}")
            else:
                delen.append(code)
            mono.clear()

    for s in spans:
        if _is_mono(s):
            mono.append(s["text"])
        else:
            sluit()
            delen.append(s["text"])
    sluit()
    tekst = re.sub(r"\s+", " ", "".join(delen)).strip()
    tekst = re.sub(r"\(\s+`", "(`", tekst)
    tekst = re.sub(r"`\s+([,.;:)])", r"`\1", tekst)
    return tekst


def lees_paginas(pad: Path):
    """Geeft (regels per pagina, tabellen per pagina, verwachte woorden, aantal paginas)."""
    import fitz  # PyMuPDF

    regels: list[list[Regel]] = []
    tabellen: list[list[tuple[tuple[float, float, float, float], list[list[str]]]]] = []
    verwacht: Counter = Counter()
    with fitz.open(pad) as doc:
        for nr, pagina in enumerate(doc, start=1):
            verwacht.update(woorden(pagina.get_text()))
            hoogte = pagina.rect.height
            lijst: list[Regel] = []
            for blok in pagina.get_text("dict", sort=True)["blocks"]:
                for r in blok.get("lines", []):
                    spans = [s for s in r["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    tekens = Counter()
                    vet_tekens = 0
                    for s in spans:
                        n = len(s["text"].strip())
                        tekens[round(s["size"], 1)] += n
                        if _is_vet(s):
                            vet_tekens += n
                    tekst = _regel_tekst(r["spans"])
                    if not tekst:
                        continue
                    lijst.append(
                        Regel(
                            pagina=nr,
                            tekst=tekst,
                            grootte=tekens.most_common(1)[0][0],
                            vet=vet_tekens == sum(tekens.values()),
                            boven=r["bbox"][1],
                            onder=r["bbox"][3],
                            links=r["bbox"][0],
                        )
                    )
            regels.append(lijst)
            tabellen_pagina = []
            try:
                for t in pagina.find_tables().tables:
                    rijen = [[tuple(c) if c else None for c in rij.cells] for rij in t.rows]
                    # een kader om de hele pagina of één rij is geen tabel
                    if len(rijen) >= 2 and max(len(r) for r in rijen) >= 2:
                        tabellen_pagina.append((tuple(t.bbox), rijen))
            except Exception:  # tabeldetectie is een extraatje; zonder blijft het gewone tekst
                tabellen_pagina = []
            tabellen.append(tabellen_pagina)
        paginahoogtes = [p.rect.height for p in doc]
        aantal = doc.page_count
    return regels, tabellen, verwacht, aantal, paginahoogtes


def haal_kop_voetregels(regels: list[list[Regel]], hoogtes: list[float]) -> tuple[list[list[Regel]], list[Regel]]:
    """Haalt regels aan de rand weg die op minstens twee pagina's terugkomen (paginanummers, lopende kop)."""
    if len(regels) < 2:
        return regels, []

    def sleutel(r: Regel) -> str:
        return re.sub(r"\d+", "#", r.tekst)

    def aan_rand(r: Regel, h: float) -> bool:
        return r.onder <= h * RAND * 1.5 or r.boven >= h * (1 - RAND)

    telling: Counter = Counter()
    for lijst, h in zip(regels, hoogtes):
        telling.update({sleutel(r) for r in lijst if aan_rand(r, h)})
    over, weg = [], []
    for lijst, h in zip(regels, hoogtes):
        schoon = []
        for r in lijst:
            (weg if aan_rand(r, h) and telling[sleutel(r)] >= 2 else schoon).append(r)
        over.append(schoon)
    return over, weg


# ---------------------------------------------------------------------------
# Structuur herkennen
# ---------------------------------------------------------------------------


def broodtekst_grootte(regels: list[list[Regel]]) -> float:
    teller: Counter = Counter()
    for lijst in regels:
        for r in lijst:
            teller[r.grootte] += len(r.tekst)
    return teller.most_common(1)[0][0]


def _stijl_kop(r: Regel, brood: float) -> bool:
    if r.lijstteken or len(r.tekst.split()) > MAX_KOP_WOORDEN or r.tekst.endswith((".", ";", ",", ":")):
        return False
    return r.grootte >= brood * KOP_FACTOR or (r.vet and r.grootte >= brood * 0.95 and r.grootte >= brood)


def _losse_kop(lijst: list[Regel], i: int, brood: float) -> bool:
    """Terugval zonder stijlverschil: genummerde kop of korte losstaande regel zonder eindteken."""
    r = lijst[i]
    if r.lijstteken or r.tekst.endswith(EINDTEKEN) or len(r.tekst.split()) > 8:
        return False
    if re.match(r"^\d+(\.\d+)*[.)]?\s+\S", r.tekst):
        return True
    ruim = brood * ALINEA_GAP
    voor = i == 0 or r.boven - lijst[i - 1].onder > ruim or lijst[i - 1].pagina != r.pagina
    na = i + 1 == len(lijst) or lijst[i + 1].boven - r.onder > ruim or lijst[i + 1].pagina != r.pagina
    return voor and na


def bouw_items(regels: list[list[Regel]], tabellen) -> list[Item]:
    platte = [r for lijst in regels for r in lijst]
    if not platte:
        return []
    brood = broodtekst_grootte(regels)
    for r in platte:
        m = LIJSTTEKEN.match(r.tekst)
        if m and r.grootte <= brood * 1.05:
            r.lijstteken = True

    # Tabellen: de regels binnen een tabel gaan in de cel waarin ze staan (zo blijft elk woord behouden).
    tabel_van: dict[int, int] = {}  # index in platte -> tabelnummer
    tabel_items: dict[int, Item] = {}
    nr = 0
    for p in range(1, len(regels) + 1):
        for bbox, rijen in tabellen[p - 1]:
            idx = [
                i
                for i, r in enumerate(platte)
                if r.pagina == p
                and bbox[0] - 2 <= r.links <= bbox[2]
                and bbox[1] - 2 <= (r.boven + r.onder) / 2 <= bbox[3] + 2
            ]
            cel_tekst: dict[tuple[int, int], list[str]] = {}
            compleet = bool(idx)
            for i in idx:
                r = platte[i]
                midden = (r.boven + r.onder) / 2
                plek = next(
                    (
                        (ri, ci)
                        for ri, rij in enumerate(rijen)
                        for ci, c in enumerate(rij)
                        if c and c[0] - 2 <= r.links <= c[2] and c[1] - 2 <= midden <= c[3] + 2
                    ),
                    None,
                )
                if plek is None:
                    compleet = False
                    break
                cel_tekst.setdefault(plek, []).append(r.tekst)
            if not compleet:
                continue
            grid = [[" ".join(cel_tekst.get((ri, ci), [])) for ci in range(len(rij))] for ri, rij in enumerate(rijen)]
            md = _tabel_markdown(grid)
            if not md:
                continue
            for i in idx:
                tabel_van[i] = nr
            tabel_items[nr] = Item("tabel", md, p)
            nr += 1

    stijl = [_stijl_kop(r, brood) for r in platte]
    gebruik_stijl = any(stijl)
    items: list[Item] = []
    laatste_tabel = None
    vorige: Regel | None = None
    kopniveau: dict[int, int] = {}
    if gebruik_stijl:
        groottes = sorted({r.grootte for r, s in zip(platte, stijl) if s and r.grootte > brood * 1.0 and r.grootte >= brood * KOP_FACTOR}, reverse=True)
        kopniveau = {g: n for n, g in enumerate(groottes, start=1)}
        vet_niveau = len(groottes) + 1
    for i, r in enumerate(platte):
        if i in tabel_van:
            if tabel_van[i] != laatste_tabel:
                items.append(tabel_items[tabel_van[i]])
                laatste_tabel = tabel_van[i]
            vorige = None
            continue
        laatste_tabel = None
        is_kop = stijl[i] if gebruik_stijl else _losse_kop(platte, i, brood)
        if is_kop:
            if gebruik_stijl:
                niveau = kopniveau.get(r.grootte, vet_niveau)
            else:
                m = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s", r.tekst)
                niveau = m.group(1).count(".") + 1 if m else 1
            # een kop over meerdere regels (zelfde grootte, geen witruimte) wordt één kop
            if (
                items
                and items[-1].soort == "kop"
                and vorige is not None
                and vorige.grootte == r.grootte
                and vorige.pagina == r.pagina
                and r.boven - vorige.onder <= brood * 0.2
            ):
                items[-1].tekst += " " + r.tekst
            else:
                items.append(Item("kop", r.tekst, r.pagina, niveau))
            vorige = r
            continue
        if r.lijstteken:
            items.append(Item("lijst", "- " + LIJSTTEKEN.sub("", r.tekst, count=1), r.pagina))
        else:
            doorlopen = False
            if items and items[-1].soort in ("alinea", "lijst") and vorige is not None:
                if vorige.pagina == r.pagina:
                    doorlopen = r.boven - vorige.onder <= brood * ALINEA_GAP
                else:
                    doorlopen = not vorige.tekst.endswith(EINDTEKEN[:1] + EINDTEKEN[4:])
            if doorlopen:
                items[-1].tekst += " " + r.tekst
            else:
                items.append(Item("alinea", r.tekst, r.pagina))
        vorige = r
    return items


def _tabel_markdown(cellen: list[list]) -> str:
    rijen = [[re.sub(r"\s+", " ", c).strip().replace("|", "\\|") for c in rij] for rij in cellen]
    rijen = [r for r in rijen if any(r)]
    if not rijen or max(len(r) for r in rijen) < 2:
        return ""
    breedte = max(len(r) for r in rijen)
    rijen = [r + [""] * (breedte - len(r)) for r in rijen]
    uit = ["| " + " | ".join(rijen[0]) + " |", "|" + "---|" * breedte]
    uit += ["| " + " | ".join(r) + " |" for r in rijen[1:]]
    return "\n".join(uit)


# ---------------------------------------------------------------------------
# Chunks maken
# ---------------------------------------------------------------------------


def _w(it: Item) -> int:
    return len(it.tekst.split())


def maak_chunks(items: list[Item], max_woorden: int, naam: str) -> list[Chunk]:
    """Splitst op koppen; een kop zonder eigen tekst gaat samen met de volgende kop in één chunk."""
    groepen: list[list[Item]] = []
    for it in items:
        if it.soort == "kop":
            if groepen and not any(x.soort != "kop" for x in groepen[-1]):
                groepen[-1].append(it)
            else:
                groepen.append([it])
        else:
            if not groepen:
                groepen.append([])
            groepen[-1].append(it)

    chunks: list[Chunk] = []
    for groep in groepen:
        if groep and groep[0].soort == "kop":
            kop, rest = groep[0], list(groep[1:])
            titel, niveau = kop.tekst, kop.niveau
            eerste_pagina = kop.pagina
        else:
            kop, rest = None, list(groep)
            titel, niveau = naam, 1
            eerste_pagina = rest[0].pagina if rest else 1
        # Rest: gewone items en eventuele extra koppen als onderkop.
        basis = kop.niveau if kop else 0
        gemaakt = []
        for x in rest:
            if x.soort == "kop":
                rel = min(6, max(2, x.niveau - basis + 1))
                gemaakt.append(Item("kop", "#" * rel + " " + x.tekst, x.pagina, x.niveau))
            else:
                gemaakt.append(x)
        delen: list[list[Item]] = [[]]
        telling = 0
        for x in gemaakt:
            if delen[-1] and telling + _w(x) > max_woorden:
                delen.append([])
                telling = 0
            delen[-1].append(x)
            telling += _w(x)
        for d, deel in enumerate(delen, start=1):
            paginas = [it.pagina for it in deel] + ([eerste_pagina] if d == 1 else [])
            chunks.append(
                Chunk(
                    titel=titel,
                    niveau=niveau,
                    items=deel,
                    paginas=paginas or [eerste_pagina],
                    deel=d,
                    delen=len(delen),
                )
            )
    return chunks


def slug(tekst: str) -> str:
    s = unicodedata.normalize("NFKD", tekst).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:50] or "chunk"


def bereik(paginas: list[int]) -> str:
    lo, hi = min(paginas), max(paginas)
    return str(lo) if lo == hi else f"{lo}-{hi}"


def geef_namen(chunks: list[Chunk]) -> None:
    breedte = max(2, len(str(len(chunks))))
    for n, c in enumerate(chunks, start=1):
        c.nummer = n
        extra = f"-deel-{c.deel}" if c.delen > 1 and c.deel > 1 else ""
        c.bestand = f"{n:0{breedte}d}-{slug(c.titel)}{extra}.md"


def chunk_tekst(c: Chunk) -> str:
    """Inhoud van een chunk zonder front matter. Een vervolgdeel herhaalt de kop niet."""
    lichaam = c.markdown()
    if c.deel == 1:
        return f"# {c.titel}\n\n{lichaam}\n" if lichaam else f"# {c.titel}\n"
    return f"{lichaam}\n"


# ---------------------------------------------------------------------------
# Controle
# ---------------------------------------------------------------------------


def controleer(chunks: list[Chunk], weggelaten: list[Regel], verwacht: Counter) -> list[str]:
    """Meldingen; leeg als de woorden van de chunks (plus de weggelaten kop- en voetregels) gelijk zijn aan die van de PDF."""
    actueel: Counter = Counter()
    for c in chunks:
        actueel.update(woorden(chunk_tekst(c)))
    for r in weggelaten:
        actueel.update(woorden(r.tekst))
    if not verwacht:
        return ["de PDF bevat geen tekst (gescande PDF zonder tekstlaag?)"]
    meldingen = []
    kort = (verwacht - actueel)
    if kort:
        meldingen.append("woorden in de PDF maar niet in de chunks: " + ", ".join(f"{w} (x{n})" for w, n in sorted(kort.items())[:10]))
    teveel = actueel - verwacht
    if teveel:
        meldingen.append("woorden in de chunks maar niet in de PDF: " + ", ".join(f"{w} (x{n})" for w, n in sorted(teveel.items())[:10]))
    return meldingen


# ---------------------------------------------------------------------------
# Schrijven
# ---------------------------------------------------------------------------


def _fm(velden: list[tuple[str, object]]) -> str:
    regels = ["---"]
    for k, v in velden:
        regels.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")  # JSON-tekst is geldige YAML
    regels.append("---")
    return "\n".join(regels) + "\n"


def _zonder_datums(s: str) -> str:
    return re.sub(r"^(datum_aanmaak|datum_laatste_wijziging): .*$", "", s, flags=re.M)


def _aanmaakdatum(pad: Path) -> str | None:
    if not pad.exists():
        return None
    m = re.search(r'^datum_aanmaak: "?([\d-]+)"?\s*$', pad.read_text(encoding="utf-8"), flags=re.M)
    return m.group(1) if m else None


def bepaal_bestanden(chunks: list[Chunk], pdf: Path, totaal_paginas: int, uitvoer: Path, vandaag: str) -> dict[str, str]:
    """Naam -> volledige inhoud. Datums blijven staan als de inhoud niet verandert."""
    inhoud: dict[str, str] = {}
    for c in chunks:
        deel = f" (deel {c.deel} van {c.delen})" if c.delen > 1 else ""
        velden = [
            ("auteur", AUTEUR),
            ("datum_aanmaak", vandaag),
            ("datum_laatste_wijziging", vandaag),
            ("doel", f"Chunk {c.nummer} van {len(chunks)} uit {pdf.name}: {c.titel}{deel}."),
            ("titel", c.titel),
            ("bron-pdf", pdf.name),
            ("paginabereik", bereik(c.paginas)),
            ("chunknummer", c.nummer),
        ]
        if c.delen > 1:
            velden.append(("deel", f"{c.deel} van {c.delen}"))
        inhoud[c.bestand] = _fm(velden) + "\n" + chunk_tekst(c)

    index = ["# Inhoudsopgave", "", f"Bron: `{pdf.name}`, {totaal_paginas} pagina's, {len(chunks)} chunks.", ""]
    laagste = min(c.niveau for c in chunks)
    for c in chunks:
        inspring = "  " * min(3, c.niveau - laagste)
        deel = f" (deel {c.deel} van {c.delen})" if c.delen > 1 else ""
        n = len(woorden(c.markdown()))
        index.append(f"{inspring}- [{c.titel}{deel}]({c.bestand}) — pagina {bereik(c.paginas)}, {n} woorden")
    velden = [
        ("auteur", AUTEUR),
        ("datum_aanmaak", vandaag),
        ("datum_laatste_wijziging", vandaag),
        ("doel", f"Inhoudsopgave van de chunks van {pdf.name}."),
        ("bron-pdf", pdf.name),
        ("paginabereik", f"1-{totaal_paginas}" if totaal_paginas > 1 else "1"),
        ("chunknummer", 0),
    ]
    inhoud["00-index.md"] = _fm(velden) + "\n" + "\n".join(index) + "\n"

    # Bestaande bestanden: inhoud (los van de datums) gelijk laten, aanmaakdatum behouden.
    for naam, tekst in list(inhoud.items()):
        pad = uitvoer / naam
        if not pad.exists():
            continue
        oud = pad.read_text(encoding="utf-8")
        if _zonder_datums(oud) == _zonder_datums(tekst):
            inhoud[naam] = oud
        else:
            aanmaak = _aanmaakdatum(pad)
            if aanmaak:
                inhoud[naam] = re.sub(r'^datum_aanmaak: .*$', f'datum_aanmaak: {json.dumps(aanmaak)}', tekst, count=1, flags=re.M)
    return inhoud


def verouderd(uitvoer: Path, nieuw: set[str]) -> list[Path]:
    """Chunkbestanden van een eerdere run die niet meer bestaan (herkenbaar aan het veld bron-pdf)."""
    if not uitvoer.is_dir():
        return []
    uit = []
    for p in sorted(uitvoer.glob("*.md")):
        if p.name in nieuw or not re.match(r"^\d+-", p.name):
            continue
        kop = p.read_text(encoding="utf-8").split("---", 2)
        if len(kop) >= 3 and re.search(r"^bron-pdf: ", kop[1], flags=re.M):
            uit.append(p)
    return uit


# ---------------------------------------------------------------------------
# Hoofdprogramma
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    for stroom in (sys.stdout, sys.stderr):
        if hasattr(stroom, "reconfigure"):
            stroom.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Zet een PDF om in Markdown-chunks met front matter en 00-index.md.")
    ap.add_argument("pdf", type=Path, help="de PDF")
    ap.add_argument("--output", type=Path, help="uitvoermap (standaard <pdfmap>/<pdfnaam>-chunks)")
    ap.add_argument("--max-woorden", type=int, default=STANDAARD_MAX_WOORDEN, help="maximum aantal woorden per chunk (standaard %(default)s)")
    ap.add_argument("--check", action="store_true", help="schrijf niets; eindig met 1 als de uitvoermap niet overeenkomt")
    args = ap.parse_args(argv)

    pdf: Path = args.pdf
    if not pdf.is_file():
        print(f"FOUT: geen bestand: {pdf}", file=sys.stderr)
        return 2
    if args.max_woorden < 1:
        print("FOUT: --max-woorden moet minstens 1 zijn", file=sys.stderr)
        return 2
    uitvoer = args.output or pdf.parent / f"{pdf.stem}-chunks"

    try:
        regels, tabellen, verwacht, aantal, hoogtes = lees_paginas(pdf)
    except ImportError:
        print("FOUT: PyMuPDF ontbreekt (pip install pymupdf)", file=sys.stderr)
        return 2
    except Exception as fout:  # onleesbare of beschadigde PDF
        print(f"FOUT: kan de PDF niet lezen: {fout}", file=sys.stderr)
        return 2

    regels, weggelaten = haal_kop_voetregels(regels, hoogtes)
    items = bouw_items(regels, tabellen)
    chunks = maak_chunks(items, args.max_woorden, pdf.stem)
    geef_namen(chunks)

    meldingen = controleer(chunks, weggelaten, verwacht) if chunks else ["de PDF bevat geen tekst (gescande PDF zonder tekstlaag?)"]
    if meldingen:
        print(f"FOUT: woordcontrole mislukt voor {pdf.name}; niets geschreven.", file=sys.stderr)
        for m in meldingen:
            print("  " + m, file=sys.stderr)
        return 1

    vandaag = dt.date.today().isoformat()
    inhoud = bepaal_bestanden(chunks, pdf, aantal, uitvoer, vandaag)
    nieuw = [n for n in inhoud if not (uitvoer / n).exists()]
    gewijzigd = [n for n in inhoud if (uitvoer / n).exists() and (uitvoer / n).read_text(encoding="utf-8") != inhoud[n]]
    weg = verouderd(uitvoer, set(inhoud))

    print(f"{pdf.name}: {aantal} pagina's, {len(chunks)} chunks; woordcontrole in orde")
    if weggelaten:
        print(f"  overgeslagen kop-/voetregels: {len(weggelaten)} (bijvoorbeeld '{weggelaten[0].tekst}'); hun woorden tellen mee in de controle")
    for c in chunks:
        if c.delen == 1 and len(woorden(c.markdown())) > args.max_woorden:
            print(f"  let op: {c.bestand} heeft meer dan {args.max_woorden} woorden en is niet verder te splitsen (één alinea)")
    print(f"  uitvoermap: {uitvoer}")
    print(f"  nieuw: {len(nieuw)}, gewijzigd: {len(gewijzigd)}, ongewijzigd: {len(inhoud) - len(nieuw) - len(gewijzigd)}, te verwijderen: {len(weg)}")

    if args.check:
        verschil = bool(nieuw or gewijzigd or weg)
        print("  --check: " + ("uitvoermap wijkt af" if verschil else "uitvoermap is actueel"))
        return 1 if verschil else 0

    uitvoer.mkdir(parents=True, exist_ok=True)
    for naam in nieuw + gewijzigd:
        (uitvoer / naam).write_text(inhoud[naam], encoding="utf-8", newline="\n")
    for p in weg:
        p.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
