"""
update_canon_lock.py — werkt canon.lock.json van een Entoli-werkruimte bij naar een commit van entoli-canon en commit alleen dat bestand.

Doel: Zet in canon.lock.json het veld "commit" op de volledige SHA (met "commit_short", de verkorte hash van 8 tekens zoals GitLab die toont, en "committed_at", het tijdstip van de commit in UTC) van een entoli-canon-commit (standaard origin/main) en legt alleen dat bestand vast in een commit. Gebruikt dezelfde regels als generate_definition_documents.py in entoli-agents: canon-checkout via --canon-root, $ENTOLI_CANON_DIR of <werkruimte>/../entoli-canon; origin van die checkout moet gelijk zijn aan "repository" uit de lock (URL's vergeleken zonder slot-"/" en ".git"); de commit moet bestaan en op origin/main liggen. Weigert bij ongecommitte wijzigingen in canon.lock.json. Genereert geen Agents en pusht niet.
Herkomst: script-schrijver, 2026-12-13; opdracht om het bijwerken van canon.lock.json (besluit AG-017 in entoli-agents) deterministisch en als bewuste handeling uit te voeren.
Soort: CLI
Aanroep: python scripts/update_canon_lock.py [--workspace MAP] [--canon-root MAP] [--commit REF] [--dry-run] [--no-fetch]
Invoer: canon.lock.json in de werkruimte ("repository", "commit", "commit_short", "committed_at"); de git-checkout van entoli-canon (--canon-root); de omgevingsvariabele ENTOLI_CANON_DIR.
Uitvoer: meldingen in het Nederlands op stdout (oud -> nieuw en de vervolgstappen) en op stderr (fouten). Afsluitcode 0 bij gelukt of niets te doen, 1 bij een fout.
Afhankelijkheden: Python 3.11+ (alleen standaardbibliotheek), git (via subprocess)
Wijzigt: <werkruimte>/canon.lock.json en een commit in de werkruimte die alleen dat pad bevat (niet met --dry-run); met fetch ook de remote-tracking refs van de canon-checkout (niet met --no-fetch)
Levenscyclus: herbruikbaar
Aanroeppunten: geen bekend
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

LOCK_NAME = "canon.lock.json"
CANON_ENV = "ENTOLI_CANON_DIR"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHORT_LEN = 8  # verkorte hash zoals GitLab die toont
LOG_LIMIT = 30


class Fout(Exception):
    """Een fout die het script met een duidelijke melding afbreekt."""


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)
    except OSError as e:
        raise Fout(f"git kan niet worden gestart: {e}") from e
    if check and proc.returncode != 0:
        melding = proc.stderr.decode("utf-8", "replace").strip()
        raise Fout(melding or f"git {' '.join(args)} is mislukt")
    return proc


def git_tekst(cwd: Path, *args: str, check: bool = True) -> str:
    return git(cwd, *args, check=check).stdout.decode("utf-8", "replace").strip()


def normaliseer_url(url: str) -> str:
    url = url.strip().rstrip("/")
    return url[:-4] if url.endswith(".git") else url


def lees_lock(pad: Path) -> tuple[str, str, bytes]:
    """Geeft (repository, commit, ruwe bytes) van de lock; valideert zoals de generator."""
    if not pad.is_file():
        raise Fout(f"{pad} bestaat niet")
    raw = pad.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise Fout(f"{LOCK_NAME} is geen geldige JSON: {e}") from e
    if not isinstance(data, dict):
        raise Fout(f"{LOCK_NAME}: verwacht een object met 'repository' en 'commit'")
    extra = sorted(set(data) - {"repository", "commit", "commit_short", "committed_at"})
    if extra:
        raise Fout(f"{LOCK_NAME}: onbekende velden {', '.join(extra)}; alleen 'repository', 'commit', "
                   "'commit_short' en 'committed_at' zijn toegestaan")
    repo, commit = data.get("repository"), data.get("commit")
    if not isinstance(repo, str) or not repo:
        raise Fout(f"{LOCK_NAME}: 'repository' ontbreekt")
    if not isinstance(commit, str) or not SHA_RE.match(commit):
        raise Fout(f"{LOCK_NAME}: 'commit' is geen volledige SHA van 40 tekens")
    return repo, commit, raw


def commit_tijd(canon: Path, sha: str) -> str:
    """Tijdstip van de commit (committer date) in UTC, bijvoorbeeld 2026-12-22T15:38:24Z."""
    stempel = git_tekst(canon, "show", "-s", "--format=%ct", sha)
    return datetime.fromtimestamp(int(stempel), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def bouw_log(canon: Path, oud: str, nieuw: str) -> str:
    proc = git(canon, "log", "--oneline", f"{oud}..{nieuw}", check=False)
    if proc.returncode != 0:
        return f"(onderwerpregels niet op te halen: oude commit {oud[:12]} ontbreekt in de canon-checkout)"
    regels = proc.stdout.decode("utf-8", "replace").splitlines()
    if not regels:
        return "(geen canon-commits tussen oud en nieuw; de nieuwe commit is geen opvolger van de oude)"
    if len(regels) > LOG_LIMIT:
        rest = len(regels) - LOG_LIMIT
        regels = regels[:LOG_LIMIT] + [f"... en {rest} meer"]
    return "\n".join(regels)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Werkt canon.lock.json bij naar een commit van entoli-canon en commit alleen dat bestand. "
                    "Genereert geen Agents en pusht niet.")
    ap.add_argument("--workspace", default=".", help="hoofdmap van de werkruimte (standaard: huidige map)")
    ap.add_argument("--canon-root", default=None,
                    help="checkout van entoli-canon (standaard: $ENTOLI_CANON_DIR, anders <werkruimte>/../entoli-canon)")
    ap.add_argument("--commit", default="origin/main", metavar="REF",
                    help="commit of ref in de canon-checkout (standaard: origin/main)")
    ap.add_argument("--dry-run", action="store_true", help="toon wat er zou gebeuren; schrijf en commit niets")
    ap.add_argument("--no-fetch", action="store_true", help="doe geen 'git fetch origin' in de canon-checkout")
    args = ap.parse_args()

    workspace = Path(args.workspace).resolve()
    canon = Path(args.canon_root or os.environ.get(CANON_ENV) or workspace.parent / "entoli-canon").resolve()
    lock_pad = workspace / LOCK_NAME

    repo, huidig, raw = lees_lock(lock_pad)

    if not canon.is_dir() or git(canon, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise Fout(f"{canon} is geen git-checkout van entoli-canon (gebruik --canon-root of {CANON_ENV})")

    if not args.no_fetch:
        print(f"git fetch origin in {canon} ...")
        git(canon, "fetch", "origin")

    origin = git_tekst(canon, "remote", "get-url", "origin", check=False)
    if normaliseer_url(origin) != normaliseer_url(repo):
        raise Fout(f"{LOCK_NAME} noemt {repo}, maar origin van {canon} is {origin or '(geen)'}")

    nieuw = git_tekst(canon, "rev-parse", "--verify", f"{args.commit}^{{commit}}", check=False)
    if not SHA_RE.match(nieuw):
        raise Fout(f"'{args.commit}' is geen commit in {canon}; haal hem op met 'git -C {canon} fetch origin'")
    if git(canon, "merge-base", "--is-ancestor", nieuw, "origin/main", check=False).returncode != 0:
        raise Fout(f"commit {nieuw} ({args.commit}) ligt niet op origin/main in {canon}; er is niets gewijzigd")

    if nieuw == huidig and json.loads(raw.decode("utf-8")).get("committed_at") == commit_tijd(canon, nieuw) \
            and json.loads(raw.decode("utf-8")).get("commit_short") == nieuw[:SHORT_LEN]:
        print(f"{LOCK_NAME} wijst al naar {nieuw}; niets te doen.")
        return 0

    # Alleen dit pad wordt vastgelegd; eigen ongecommitte wijzigingen in de lock worden niet overschreven.
    if git(workspace, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise Fout(f"{workspace} is geen git-werkruimte")
    status = git_tekst(workspace, "status", "--porcelain", "--", LOCK_NAME)
    blokkade = (f"{LOCK_NAME} heeft ongecommitte wijzigingen ({status.splitlines()[0]}); commit of herstel die eerst. "
                "Er is niets gewijzigd.") if status else ""
    if blokkade and not args.dry_run:
        raise Fout(blokkade)

    log = bouw_log(canon, huidig, nieuw)
    onderwerp = f"werk canon-lock bij naar entoli-canon {nieuw[:7]}"
    body = (f"Oude commit: {huidig}\nNieuwe commit: {nieuw}\n\n"
            f"Canon-commits ({huidig[:7]}..{nieuw[:7]}):\n{log}")

    eol = b"\r\n" if b"\r\n" in raw else b"\n"
    tekst = json.dumps({"repository": repo, "commit": nieuw, "commit_short": nieuw[:SHORT_LEN],
                        "committed_at": commit_tijd(canon, nieuw)}, indent=2) + "\n"
    nieuw_bytes = tekst.replace("\n", eol.decode()).encode("utf-8")

    print(f"Canon-checkout: {canon}")
    print(f"Werkruimte:     {workspace}")
    print(f"{LOCK_NAME}: {huidig} -> {nieuw}")
    print(f"\nCommitbericht:\n{onderwerp}\n\n{body}\n")

    if args.dry_run:
        print("Dry-run: er is niets geschreven of gecommit.")
        if blokkade:
            raise Fout(f"een echte run zou weigeren: {blokkade}")
    else:
        lock_pad.write_bytes(nieuw_bytes)
        try:
            git(workspace, "commit", "-m", onderwerp, "-m", body, "--", LOCK_NAME)
        except Fout:
            lock_pad.write_bytes(raw)  # terugzetten: geen half resultaat
            raise
        print(f"{LOCK_NAME} bijgewerkt en gecommit (alleen dat bestand; niet gepusht).")

    print("\nVervolgstappen (niet door dit script uitgevoerd; vanuit de root van entoli-agents):\n"
          "  1. Genereer alle Agents opnieuw, per Kennisspecificatie:\n"
          "       python scripts/generate_definition_documents.py <code>\n"
          "     De generator leest alleen gecommitte invoer; de lock is hierboven al gecommit (AG-016).\n"
          "  2. Controleer de uitvoer zonder te schrijven (reproductie uit de vastgelegde commits en\n"
          "     controle 3a, canoncommit -> Agent Definition):\n"
          "       python scripts/generate_definition_documents.py <code> --check --reachable-from HEAD\n"
          "     Afsluitcode 0 = in orde, 1 = afwijking, 2 = alleen waarschuwingen, 3 = uitvoer loopt achter.\n"
          "     Gebruik --reachable-from origin/main (de standaard) zodra de commits gepusht zijn.\n"
          "  3. Commit de gegenereerde uitvoer apart (AG-015, AG-016). Stap 2 en 3 in één keer, en alleen bij\n"
          "     afsluitcode 0 (AG-023):\n"
          "       python scripts/commit_definition_documents.py <code> --reachable-from HEAD\n"
          "     Met --generate draait het script ook het genereren (stap 1) vooraf, in dezelfde aanroep.\n"
          "     Dit script pusht niet.")
    return 0


if __name__ == "__main__":
    for stroom in (sys.stdout, sys.stderr):
        try:
            stroom.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    try:
        sys.exit(main())
    except Fout as e:
        print(f"Fout: {e}", file=sys.stderr)
        sys.exit(1)
