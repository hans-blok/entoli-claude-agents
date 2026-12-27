# Werkruimteconstitutie — entoli-claude-agents

Dit bestand beschrijft wat alleen voor deze repository geldt. Hier maken we Claude Code-agents, scripts en uitleg die meerdere canons kunnen gebruiken. Werk je in een andere repository, dan gelden daar de regels van die repository.

De Entoli Constitutie geldt hier niet. Lees haar niet vóór een taak en gebruik haar niet als bron. Zij en de Canons staan in `entoli-canon`; wijzigingen daaraan gebeuren daar.

## Uitgangspunten

1. **Helder Nederlands.** Schrijf agentinstructies, uitleg en webpagina’s in het Nederlands. Behoud de exacte spelling van veldnamen en commando’s.
2. **Hergebruik.** Elke agent of elk script heeft één duidelijk doel. Haal lokale paden, instellingen en afspraken uit de repository waarin het werkt. Maak zichtbaar als het van een bepaalde canon afhangt.
3. **Duidelijke agents.** Beschrijf wanneer je de agent gebruikt, welke invoer hij nodig heeft, wat hij mag en wat hij oplevert. Geef hem alleen de tools die bij de taak passen.
4. **Uitleg bij de bron.** Zoek eerst een bestaand script. Controleer de aanroep vóór oplevering.
5. **Wegwijzers.** Houd een README kort. Begin een pagina op GitHub Pages met wat de lezer ermee kan.
6. **Publiceer vanuit de bron.** Neem alleen materiaal op dat voor de lezers van de site is. Controleer links, voorbeelden en weergave.

## Agents

- scripts schrijven of wijzigen: `script-schrijver`;
- Python beoordelen, overlap zoeken of gericht refactoren: `python-kwaliteitsbeheerder`;
- registers in `docs/registers/` bijwerken: `register-beheerder`;
- een Claude-agent maken of wijzigen: `agent-smid`;
- een GitHub Copilot-agent of promptbestand maken: `copilot-smid`.

Agents hebben een Nederlandse naam. Maak een nieuwe definitie vanuit `templates/claude-agent.template.md`.

## Nieuwe scripts

Volg bij elk script, ook een tijdelijk hulpscript, de instructies van [`script-schrijver`](.claude/agents/script-schrijver.md). De JSON-registers in de hoofdmap worden bij elke commit gegenereerd; wijzig ze niet met de hand.

Leg in de docstring of commentaarheader van elk nieuw script deze velden vast, met deze namen en in deze volgorde (een `<script>.meta.md` ernaast als het formaat geen commentaar kent): `Doel`, `Herkomst`, `Soort` (CLI, module of task), `Aanroep`, `Invoer`, `Uitvoer`, `Afhankelijkheden`, `Wijzigt` (wat het script kan wijzigen), `Levenscyclus` (herbruikbaar, eenmalig-lokaal of tijdelijk), `Opruimen na` (alleen tijdelijke scripts), `Aanroeppunten`.

Een herbruikbaar script komt ook in `docs/registers/scripts.register.html`. Alleen `register-beheerder` vult `laatst aantoonbaar uitgevoerd` in, op basis van bestaand bewijs.

Eenmalige en tijdelijke scripts en ander werkmateriaal staan in `temp/` (niet in git, zonder gezag). Er is geen `.venv`; draai scripts met `python` (3.11 of hoger, met PyYAML en jsonschema).

## Instellingen voor de gedeelde agents

De agents in `.claude/agents/` zijn via `~/.claude/agents/` ook in andere repositories beschikbaar. Ontbreekt daar een label, dan gelden deze waarden als standaard.

- Script register: `docs/registers/scripts.register.html`
- Agent register: `docs/registers/agents.register.html`
- Agent template: `templates/claude-agent.template.md`
- GitHub agent template: `templates/github-agent.template.md`
- GitHub prompt template: `templates/github-prompt.template.md`
- Tooling workspace: `.` (deze repository)
- Script metadata fields: zie "Nieuwe scripts".
