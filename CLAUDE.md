# Claude Code — werkruimte-instructies

Dit bestand is in elke git-repository hetzelfde. Wat per repository verschilt, staat in `constitution.md`.

## Begin van elke taak

1. Lees altijd eerst `constitution.md` in de hoofdmap van deze repository, en volg die. `constitution.md` is onderdeel van deze instructies. Ontbreekt het bestand, meld dat.
2. Is de opdracht, de reikwijdte of de juiste bron onduidelijk, zeg dan precies wat onduidelijk is.

## Bij elke prompt

1. Begin je antwoord met een samenvatting van de vraag in één of twee zinnen.
2. Geef de sessie een korte Nederlandse titel (in VS Code: `renameSession`). Kan dat niet, meld het één keer.

## Taal

Spreek de gebruiker aan in zijn of haar taal. Schrijf Nederlands in taalniveau B1: korte zinnen, gewone woorden, actieve werkwoorden. Leg een vakterm bij het eerste gebruik uit. Gebruik `je` en `jij`.

## Agents en scripts

Vraagt de gebruiker om iets met een agent uit te voeren, of is een script nodig? Lees dan eerst deze twee registers:

- agents: `C:\git\entoli-claude-agents\claude-agents.register.json`
- scripts: `C:\git\entoli-claude-agents\claude-scripts.register.json`

Kies de agent of het script dat bij de taak past. Kijk ook naar de agents in `.claude/agents/` van deze repository en lees de definitie voordat je op een agent vertrouwt. Schrijf of wijzig scripts, ook tijdelijke, met `script-schrijver`. Werk registers bij met `register-beheerder`. Ontbreekt een register of een nodige agent, meld dat.

## Plannen

Maak je een plan, of vraag je om werk dat eerst gepland moet worden? Maak dan, als dat kan, ook een prompt om het plan uit te voeren. Een prompt is de opdrachttekst die je in een sessie van een code-agent plakt. De prompt is zonder deze sessie te begrijpen: waar het plan staat, wat het doel is, welke grenzen gelden en wat de oplevering is.

## Niets wijzigen

Vraagt de gebruiker om niets te wijzigen (bijvoorbeeld "alleen onderzoeken" of "alleen een plan"), dan mag je wel in `temp/` schrijven. Wijzig verder geen bestanden die git volgt of als nieuw zou tonen. Maak ook geen commits, branches of checkouts en genereer niets opnieuw.

## Oplevering

Meld de wijzigingen, de uitgevoerde controles en de open punten.

## Andere repositories

De **eigen repository** is de repository waarin de sessie draait. Elke andere repository is een **andere repository**.

- **Lezen** mag in elke repository.
- **Wijzigen** mag alleen in de eigen repository.

Moet er in een andere repository iets gebeuren? Voer het dan niet zelf uit, maar maak bij die repository een GitLab-issue (een taak in GitLab) aan. Zet daarin:

1. wat er moet gebeuren;
2. waarom;
3. vanuit welke repository de vraag komt.

Zet in het issue ook, als dat kan, prompts voor degene die het werk oppakt. Gebruik deze opbouw onder het kopje `Prompt voor <naam>`:

1. Een korte uitleg: er zijn twee stappen, en in welke repository je de prompt plakt.
2. **Controleer vooraf** (alleen als het nodig is): wat er eerst klaar moet zijn, en wat je doet als dat niet zo is. Zet dit boven stap 1, buiten de prompt.
3. **Stap 1: plan maken** — een prompt die alleen een plan maakt, het plan in `temp/` opslaat en wacht op beoordeling.
4. **Stap 2: plan uitvoeren** — een prompt die het beoordeelde plan uitvoert.

Lukt het aanmaken niet, meld dat en geef de tekst van het issue aan de gebruiker.

**Uitzondering:** in `entoli-claude-agents` mag je vanuit elke repository zelf nieuwe agents en scripts aanmaken. Daarvoor is geen issue nodig. Voor al het andere in `entoli-claude-agents` geldt de gewone regel.
