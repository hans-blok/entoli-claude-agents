# Claude Code — Entoli Agents

Dit bestand is het werkruimtebeleid van `entoli-claude-agents`. Het vult de [werkruimteconstitutie](CONSTITUTION.md) aan met praktische afspraken voor Claude Code.

## Begin van elke taak

1. Lees vóór elke taak in deze repository [de werkruimteconstitutie](CONSTITUTION.md).
2. De opdracht van de gebruiker is het mandaat. Is de reikwijdte of de juiste bron onduidelijk, benoem dan precies wat onduidelijk is.

## Bij elke prompt

1. Begin je antwoord met een samenvatting van de vraag of opdracht in één of twee zinnen, zodat de gebruiker ziet hoe je hem hebt begrepen.
2. Geef de chat of sessie een titel die past bij de laatste prompt. Gebruik daarvoor de beschikbare tool (in VS Code: `renameSession`). Kies een korte, beschrijvende Nederlandse titel. Is er geen tool om de titel te wijzigen, meld dat dan één keer.

De Entoli Constitutie geldt niet in deze werkruimte. Lees haar niet vóór een taak en gebruik haar hier niet als bron. Zij en de Canons staan in `entoli-canon`; wijzigingen daaraan gebeuren in die repository.

## Werkmateriaal

Zet werkmateriaal, waaronder eenmalige en tijdelijke scripts, in `temp/` (niet in git). Materiaal in `temp/` heeft geen gezag.

## Gespecialiseerde agents

Gebruik de agent die bij de taak hoort:

- scripts schrijven of wijzigen, ook tijdelijke hulpscripts: `script-schrijver`;
- Python-code beoordelen, overlap tussen scripts zoeken of een gerichte refactor doen: `python-kwaliteitsbeheerder`;
- het scriptregister (`docs/registers/scripts.register.html`) of het agentregister (`docs/registers/agents.register.html`) bijwerken: `register-beheerder`;
- een Claude-agentdefinitie maken of wijzigen: `agent-smid`;
- een GitHub Copilot custom agent of promptbestand maken: `copilot-smid`.

Lees de definitie in `.claude/agents/` voordat je op een agent vertrouwt.

## Nieuwe scripts

Lees vóór je een script schrijft of wijzigt eerst `claude-scripts.register.json` en `claude-agents.register.json` in de hoofdmap. Beide worden bij elke commit gegenereerd; wijzig ze niet met de hand.

**Bindend voor alle scripts:** volg bij het schrijven of wijzigen van een script de instructies van [`script-schrijver`](.claude/agents/script-schrijver.md), ook voor tijdelijke hulpscripts, eenmalige controles en migraties.

Leg in de docstring of commentaarheader van elk nieuw script deze velden vast, met deze namen en in deze volgorde (een korte `<script>.meta.md` ernaast als het formaat geen commentaar kent): `Doel`, `Herkomst`, `Soort` (CLI, module of task), `Aanroep`, `Invoer`, `Uitvoer`, `Afhankelijkheden`, `Wijzigt` (bestanden of gegevens die het script kan wijzigen), `Levenscyclus` (herbruikbaar, eenmalig-lokaal of tijdelijk), `Opruimen na` (alleen tijdelijke scripts), `Aanroeppunten` (bekende aanroeppunten, zodra die bestaan). Een herbruikbaar script komt ook in het scriptregister `docs/registers/scripts.register.html`. Alleen `register-beheerder` vult `laatst aantoonbaar uitgevoerd` in, op basis van bestaand uitvoerbewijs.

Python: er is geen `.venv`; draai scripts met `python` (3.11 of hoger, met PyYAML en jsonschema).

## Instellingen voor de gedeelde agents

De agents in `.claude/agents/` staan via `~/.claude/agents/` ook in andere repositories ter beschikking. Ze lezen hun instellingen uit de `CLAUDE.md` van de repository waarin ze werken, onder deze vaste labels. Ontbreekt een label, dan gelden de waarden hieronder als standaard.

- Script register: `docs/registers/scripts.register.html`
- Agent register: `docs/registers/agents.register.html`
- Agent template: `templates/claude-agent.template.md`
- GitHub agent template: `templates/github-agent.template.md`
- GitHub prompt template: `templates/github-prompt.template.md`
- Tooling workspace: `.` (deze repository)
- Script metadata fields: zie "Nieuwe scripts".

## Agentdefinities

Agents hebben een Nederlandse naam. Maak een nieuwe definitie vanuit `templates/claude-agent.template.md`.

## Oplevering

Meld de wijzigingen, de uitgevoerde controles en de open punten. Spreek de gebruiker aan in zijn of haar taal; gebruik in het Nederlands `je` en `jij`.
