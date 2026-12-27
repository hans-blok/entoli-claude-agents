"""
pdf_naar_chunks.py — zet een willekeurige PDF om in Markdown-chunks met front matter en een index.

Doel: Leest een PDF met PyMuPDF, herkent koppen (lettergrootte of vet, anders genummerde of losstaande korte regels), laat herhaalde kop- en voetregels weg en meldt ze, herstelt opmaak (tekens uit Wingdings of Symbol worden lijsttekens; na een koppelteken aan het regeleinde volgt geen spatie; op staande pagina's blijven met opzet afgebroken regels los; voetnoten komen als citaatblok aan het eind van de sectie; een tabel heeft minstens twee gevulde cellen), noemt onderkoppen in 00-index.md, splitst op koppen, splitst een stuk dat langer is dan --max-woorden op alinea-grenzen en schrijft per chunk een .md met YAML front matter, plus 00-index.md. Controleert eerst dat de woorden van alle chunks samen gelijk zijn aan de woorden van de PDF (de bestandsnaam als titel van tekst vóór de eerste kop telt niet mee); zo niet, dan schrijft het niets en eindigt het met code 1.
Herkomst: script-schrijver, 2026-12-22; opdracht om een PDF-notitie (EMS besluiten) in chunks te zetten. Ideeën (paginalezer, regelnormalisatie, woordcontrole) komen uit mijn-kennisbank/scripts/bron_naar_chunks.py; de code is eigen, want dat script is registergedreven en voor reglementen. Opmaakherstel: script-schrijver, 2026-12-25; chunks van de RuleSpeak Guidelines waren onbruikbaar om begrippen en regels uit af te leiden.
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
import functools
import json
import math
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
RAND_RUIM = 0.15  # zone voor kop- en voetregels bij ruime marges, met strengere voorwaarden
RUIM_DEEL = 0.4  # in de ruime zone: deel van de pagina's waarop de regel moet terugkomen
ZELFDE_HOOGTE = 0.005  # in de ruime zone: toegestaan verschil in hoogte, als deel van de pagina
ALINEA_GAP = 0.45  # witruimte tussen regels, als deel van de lettergrootte, vanaf waar een nieuwe alinea begint
LIJSTTEKEN = re.compile(r"^[•◦▪▫‣·●○■□➢➤–—*\-\uf0b7\ufffd]\s+")
EINDTEKEN = (".", ";", ",", ":", "!", "?")
STREEPJES = ("–", "—", "-")  # lijsttekens die ook een gedachtestreepje in een zin kunnen zijn
VOEGWOORDEN = {"en", "of", "and", "or"}  # hierna krijgt een koppelteken aan het regeleinde wel een spatie
VOETNOOT_FACTOR = 0.9  # een voetnoot is hoogstens dit maal de broodtekst groot
VOETNOOT_BEGIN = re.compile(r"^(\d{1,3})[.)]?\s+\S")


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
    rechts: float = 0.0
    symbool: bool = False  # begon met een opsommingsteken in een symboollettertype (al weggehaald)
    verwijzingen: tuple[str, ...] = ()  # kleine cijfers in de regel (voetnootverwijzingen)
    liggend: bool = False  # staat op een liggende pagina (dia's): daar is geen tekstkolom te bepalen


@dataclass
class Item:
    soort: str  # kop | alinea | lijst | tabel | voetnoot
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
    eigen_titel: bool = False  # titel komt niet uit de PDF (tekst vóór de eerste kop)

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


def _is_symboolteken(span: dict) -> bool:
    """Eén los teken in een symboollettertype (Wingdings, Symbol) dat als opsommingsteken dient."""
    teken = span["text"].strip()
    if len(teken) != 1:
        return False
    naam = span["font"].lower().split("+")[-1]  # zonder subsetvoorvoegsel
    if "wingdings" in naam or "webdings" in naam:
        return True  # ook als het als gewone letter wordt gelezen
    # alleen het lettertype Symbol zelf, niet bijvoorbeeld Segoe UI Symbol; letters, cijfers en formuletekens blijven
    return naam.startswith("symbol") and unicodedata.category(teken)[0] not in "LN" and unicodedata.category(teken) != "Sm"


def _zonder_eerste_teken(spans: list[dict]) -> list[dict]:
    """De spans zonder het eerste zichtbare teken (dat in een eigen span staat)."""
    i = next(i for i, s in enumerate(spans) if s["text"].strip())
    uit = list(spans)
    uit[i] = {**spans[i], "text": spans[i]["text"].replace(spans[i]["text"].strip(), "", 1)}
    return uit


def _koppel_losse_tekens(lijst: list[Regel], losse: list[tuple[Regel, str]], verwacht: Counter) -> None:
    """Een symboolteken als eigen regel hoort bij de tekst die er op dezelfde hoogte rechts van staat.

    Staat daar niets, dan is het geen opsommingsteken en blijft het als gewone regel staan.
    """
    for los, ruw in losse:
        doel = next(
            (
                r
                for r in lijst
                if r is not los
                and r.boven < los.onder
                and r.onder > los.boven
                and 0 <= r.links - los.rechts <= r.grootte * 3
            ),
            None,
        )
        if doel is None:
            continue
        doel.symbool = True
        lijst.remove(los)
        verwacht.subtract(woorden(ruw))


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
            losse: list[tuple[Regel, str]] = []  # regels die alleen uit een symboolteken bestaan
            for blok in pagina.get_text("dict", sort=True)["blocks"]:
                for r in blok.get("lines", []):
                    alle_spans = r["spans"]
                    spans = [s for s in alle_spans if s["text"].strip()]
                    if not spans:
                        continue
                    symbool = _is_symboolteken(spans[0])
                    alleen_symbool = symbool and len(spans) == 1
                    ruw = "".join(s["text"] for s in alle_spans)
                    if symbool and not alleen_symbool:
                        # het teken gaat uit de chunks en uit de verwachte woorden ('ª' telt anders als woord)
                        alle_spans = _zonder_eerste_teken(alle_spans)
                        verwacht.subtract(woorden(ruw))
                        verwacht.update(woorden("".join(s["text"] for s in alle_spans)))
                        spans = spans[1:]
                    tekens = Counter()
                    vet_tekens = 0
                    for s in spans:
                        n = len(s["text"].strip())
                        tekens[round(s["size"], 1)] += n
                        if _is_vet(s):
                            vet_tekens += n
                    tekst = _regel_tekst(alle_spans)
                    if not tekst:
                        continue
                    grootte = tekens.most_common(1)[0][0]
                    lijst.append(
                        Regel(
                            pagina=nr,
                            tekst=tekst,
                            grootte=grootte,
                            vet=vet_tekens == sum(tekens.values()),
                            boven=r["bbox"][1],
                            onder=r["bbox"][3],
                            links=r["bbox"][0],
                            rechts=r["bbox"][2],
                            liggend=pagina.rect.width > hoogte,
                            symbool=symbool and not alleen_symbool,
                            verwijzingen=tuple(
                                s["text"].strip() for s in spans if s["text"].strip().isdigit() and s["size"] <= grootte * 0.75
                            ),
                        )
                    )
                    if alleen_symbool:
                        losse.append((lijst[-1], ruw))
            _koppel_losse_tekens(lijst, losse, verwacht)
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


def _sleutel(r: Regel) -> str:
    return re.sub(r"\d+", "#", r.tekst)


def _ruime_rand(regels: list[list[Regel]], hoogtes: list[float]) -> set[int]:
    """id's van kop- en voetregels die verder van de paginarand staan dan RAND.

    Strenger dan de smalle rand: dezelfde tekst op dezelfde hoogte op genoeg pagina's, aaneengesloten
    vanaf de buitenste regel van de pagina en met witruimte tussen het blok en de rest van de tekst.
    """
    nodig = max(2, math.ceil(len(regels) * RUIM_DEEL))
    plekken: dict[str, list[tuple[int, float]]] = {}
    for p, (lijst, h) in enumerate(zip(regels, hoogtes)):
        for r in lijst:
            plekken.setdefault(_sleutel(r), []).append((p, r.boven / h))

    def herhaald(r: Regel, h: float) -> bool:
        return len({p for p, y in plekken[_sleutel(r)] if abs(y - r.boven / h) <= ZELFDE_HOOGTE}) >= nodig

    weg: set[int] = set()
    for lijst, h in zip(regels, hoogtes):
        for onderaan in (False, True):
            # van de rand naar binnen
            rij = sorted(lijst, key=lambda r: -r.onder if onderaan else r.boven)
            blok: list[Regel] = []
            for r in rij:
                in_zone = r.boven >= h * (1 - RAND_RUIM) if onderaan else r.onder <= h * RAND_RUIM
                if not (in_zone and herhaald(r, h)):
                    break
                blok.append(r)
            rest = rij[len(blok) :]
            # zolang het blok tegen de tekst aan staat, hoort de binnenste regel bij de tekst
            while blok and rest:
                if onderaan:
                    wit = min(r.boven for r in blok) - max(r.onder for r in rest)
                else:
                    wit = min(r.boven for r in rest) - max(r.onder for r in blok)
                if wit > blok[-1].grootte * ALINEA_GAP:
                    break
                rest.insert(0, blok.pop())
            weg.update(id(r) for r in blok)
    return weg


def haal_kop_voetregels(regels: list[list[Regel]], hoogtes: list[float]) -> tuple[list[list[Regel]], list[Regel]]:
    """Haalt herhaalde kop- en voetregels weg (paginanummers, lopende kop).

    Aan de smalle rand is terugkomen op twee pagina's genoeg; verder naar binnen geldt _ruime_rand.
    """
    if len(regels) < 2:
        return regels, []
    ruim = _ruime_rand(regels, hoogtes)

    def aan_rand(r: Regel, h: float) -> bool:
        return r.onder <= h * RAND * 1.5 or r.boven >= h * (1 - RAND)

    telling: Counter = Counter()
    for lijst, h in zip(regels, hoogtes):
        telling.update({_sleutel(r) for r in lijst if aan_rand(r, h)})
    over, weg = [], []
    for lijst, h in zip(regels, hoogtes):
        schoon = []
        for r in lijst:
            (weg if id(r) in ruim or (aan_rand(r, h) and telling[_sleutel(r)] >= 2) else schoon).append(r)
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


def _plak(eerder: str, volgend: str) -> str:
    """Twee regels samenvoegen; na letter plus koppelteken zonder spatie, het koppelteken blijft."""
    eerste = volgend.split()[0].strip(",.;:").lower() if volgend.split() else ""
    if re.search(r"[^\W\d_]-$", eerder) and eerste not in VOEGWOORDEN:
        return eerder + volgend
    return eerder + " " + volgend


def _had_gepast(vorige: Regel, r: Regel, platte: list[Regel]) -> bool:
    """True als het eerste woord van r nog op de vorige regel had gepast; dan is daar met opzet afgebroken.

    De rechtergrens is de op twee na verste rechterkant van regels van dezelfde grootte in dezelfde
    kolom, zodat een enkele uitschieter niet telt. Gecentreerde regels, regels op dezelfde hoogte
    (een los opsommingsteken of tabsprong) en liggende pagina's (tekstvakken van dia's, zonder
    vaste tekstkolom) blijven buiten beschouwing.
    """
    woordenlijst = r.tekst.split()
    breedte = r.rechts - r.links
    if not woordenlijst or breedte <= 0 or vorige.rechts <= 0 or re.search(r"[^\W\d_]-$", vorige.tekst):
        return False
    if r.liggend or vorige.liggend:
        return False
    if r.pagina == vorige.pagina and r.boven < vorige.boven + vorige.grootte * 0.5:
        return False  # dezelfde hoogte
    if abs((vorige.links + vorige.rechts) - (r.links + r.rechts)) <= 4 and abs(vorige.links - r.links) > 4:
        return False  # gecentreerd
    woord = woordenlijst[0]
    if woord in STREEPJES and len(woordenlijst) > 1:
        woord += " " + woordenlijst[1]
    nodig = vorige.rechts + breedte / len(r.tekst) * (len(woord) + 1) + vorige.grootte * 2  # ruime marge
    genoeg = 0
    for q in platte:
        if q.rechts >= nodig and abs(q.grootte - vorige.grootte) <= 0.5 and abs(q.links - vorige.links) <= vorige.grootte * 8:
            genoeg += 1
            if genoeg == 3:
                return True
    return False


def _zet_zin_voort(vorige: Regel, r: Regel, brood: float, platte: list[Regel]) -> bool:
    """Is het streepje vooraan r een gedachtestreepje in een doorlopende zin (en dus geen lijstteken)?"""
    rest = r.tekst[1:].lstrip()
    return (
        vorige.pagina == r.pagina
        and not vorige.tekst.endswith(EINDTEKEN)
        and r.boven - vorige.onder <= brood * ALINEA_GAP
        and rest[:1].islower()
        and not (vorige.lijstteken and abs(vorige.links - r.links) <= 2)  # volgend punt van dezelfde lijst
        and not _had_gepast(vorige, r, platte)
    )


def _ingesprongen(r: Regel, pagina: list[Regel]) -> bool:
    """Staat r verder naar rechts dan de linkermarge van zijn kolom (en niet gecentreerd)?"""
    links_ervan = [q for q in pagina if q.links < r.links - r.grootte and q.rechts > r.links]
    if len(links_ervan) < 2:
        return False
    midden = (min(q.links for q in pagina) + max(q.rechts for q in pagina)) / 2
    return abs((r.links + r.rechts) / 2 - midden) > r.grootte


def _voetnoten(
    platte: list[Regel], hoogtes: list[float], brood: float, bezet: set[int]
) -> list[tuple[list[int], str]]:
    """(indexen in platte, nummer) per voetnoot: kleine tekst onderaan de pagina die met een nummer begint.

    Het nummer moet ook als klein cijfer voorkomen, in de voetnoot zelf of als verwijzing op die pagina;
    anders is het een genummerd lijstje in kleine letters.
    """
    per_pagina: dict[int, list[int]] = {}
    for i, r in enumerate(platte):
        per_pagina.setdefault(r.pagina, []).append(i)
    uit: list[tuple[list[int], str]] = []
    for p, idx in per_pagina.items():
        h = hoogtes[p - 1]
        blok: list[int] = []
        for i in reversed(idx):
            r = platte[i]
            if i in bezet or r.grootte > brood * VOETNOOT_FACTOR or r.boven < h * 0.5:
                break
            blok.insert(0, i)
        if len(blok) == len(idx):  # een pagina met alleen kleine tekst heeft geen voetnoten
            continue
        noot: list[int] | None = None
        for i in blok:
            m = VOETNOOT_BEGIN.match(platte[i].tekst)
            if m and any(m.group(1) in platte[j].verwijzingen for j in idx):
                noot = [i]
                uit.append((noot, m.group(1)))
            elif noot is not None:
                noot.append(i)
    return uit


def bouw_items(regels: list[list[Regel]], tabellen, hoogtes: list[float]) -> list[Item]:
    platte = [r for lijst in regels for r in lijst]
    if not platte:
        return []
    brood = broodtekst_grootte(regels)
    for i, r in enumerate(platte):
        if r.grootte > brood * 1.05:
            continue
        if r.symbool:
            r.lijstteken = True
        elif LIJSTTEKEN.match(r.tekst):
            if r.tekst.startswith(STREEPJES) and i and _zet_zin_voort(platte[i - 1], r, brood, platte):
                continue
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
            grid = [
                [functools.reduce(_plak, cel_tekst[(ri, ci)]) if (ri, ci) in cel_tekst else "" for ci in range(len(rij))]
                for ri, rij in enumerate(rijen)
            ]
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

    # Voetnoten gaan uit de lopende tekst en komen als citaatblok aan het eind van de sectie met de verwijzing.
    in_noot: set[int] = set()
    noot_bij: dict[int, list[Item]] = {}  # index van de regel met de verwijzing
    for idx, nummer in _voetnoten(platte, hoogtes, brood, set(tabel_van)):
        in_noot.update(idx)
        pagina = platte[idx[0]].pagina
        doel = next(
            (j for j, q in enumerate(platte) if q.pagina == pagina and j not in idx and nummer in q.verwijzingen),
            idx[-1],
        )
        tekst = functools.reduce(_plak, (platte[j].tekst for j in idx))
        noot_bij.setdefault(doel, []).append(Item("voetnoot", "> " + tekst, pagina))
    wacht: list[Item] = []

    for i, r in enumerate(platte):
        wacht.extend(noot_bij.get(i, []))
        if i in in_noot:
            continue
        if i in tabel_van:
            if tabel_van[i] != laatste_tabel:
                items.append(tabel_items[tabel_van[i]])
                laatste_tabel = tabel_van[i]
            vorige = None
            continue
        laatste_tabel = None
        is_kop = stijl[i] if gebruik_stijl else _losse_kop(platte, i, brood)
        # een kop over meerdere regels (zelfde grootte, geen witruimte) wordt één kop
        vervolg = (
            is_kop
            and bool(items)
            and items[-1].soort == "kop"
            and vorige is not None
            and vorige.grootte == r.grootte
            and vorige.pagina == r.pagina
            and r.boven - vorige.onder <= brood * 0.2
        )
        # een vette regel in broodtekstgrootte die is ingesprongen is geen kop
        # (niet op liggende pagina's: tekstvakken van dia's hebben geen gezamenlijke linkermarge)
        if is_kop and gebruik_stijl and not vervolg and not r.liggend and r.grootte < brood * KOP_FACTOR:
            is_kop = not _ingesprongen(r, regels[r.pagina - 1])
        if is_kop:
            if gebruik_stijl:
                niveau = kopniveau.get(r.grootte, vet_niveau)
            else:
                m = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s", r.tekst)
                niveau = m.group(1).count(".") + 1 if m else 1
            if vervolg:
                items[-1].tekst = _plak(items[-1].tekst, r.tekst)
            else:
                items.extend(wacht)
                wacht.clear()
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
                doorlopen = doorlopen and not _had_gepast(vorige, r, platte)
            if doorlopen:
                # zonder horizontale overlap is het een andere kolom (door elkaar gelezen tekstvakken): dan blijft de spatie
                zelfde_kolom = r.links < vorige.rechts and r.rechts > vorige.links
                items[-1].tekst = _plak(items[-1].tekst, r.tekst) if zelfde_kolom else f"{items[-1].tekst} {r.tekst}"
            else:
                items.append(Item("alinea", r.tekst, r.pagina))
        vorige = r
    return items + wacht


def _tabel_markdown(cellen: list[list]) -> str:
    rijen = [[re.sub(r"\s+", " ", c).strip().replace("|", "\\|") for c in rij] for rij in cellen]
    rijen = [r for r in rijen if any(r)]
    if not rijen or max(len(r) for r in rijen) < 2 or sum(bool(c) for r in rijen for c in r) < 2:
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
                    eigen_titel=kop is None,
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
        # een zelf toegevoegde titel staat niet in de PDF en telt dus niet mee
        actueel.update(woorden(c.markdown() if c.eigen_titel else chunk_tekst(c)))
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
        # onderkoppen die in deze chunk staan (een kop zonder eigen tekst vormt één chunk met de volgende)
        index += [f"{inspring}  - {it.tekst.lstrip('#').strip()}" for it in c.items if it.soort == "kop"]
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
    items = bouw_items(regels, tabellen, hoogtes)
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
        print(f"  overgeslagen kop-/voetregels: {len(weggelaten)}; hun woorden tellen mee in de controle")
        soorten: dict[str, list[int]] = {}
        for r in weggelaten:
            soorten.setdefault(_sleutel(r), []).append(r.pagina)
        for tekst, paginas in soorten.items():
            print(f"    {len(paginas)}x (pagina {bereik(paginas)}): {tekst}")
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
