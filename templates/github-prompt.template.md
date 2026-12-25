---
# Sjabloon voor .github/prompts/<agent-naam>.<taak>.prompt.md
# Vervang elke <...> en verwijder alle commentaarregels (YAML en HTML).
description: "<Eén zin die de taak noemt>"
agent: <agent-naam>                 # `name` van de custom agent, geen pad
# Optioneel, alleen als het gedrag zonder dit veld verandert:
# name: <naam na de schuine streep>
# argument-hint: "<wat de gebruiker intypt>"
# model: <modelnaam>
# tools: ["read", "search"]         # gaat vóór de tools van de agent
---

<!--
Opbouw: `entoli-canon/.github/prompts` (dunne aanroep: de agent bevat de regels en de
werkwijze, de prompt alleen taak, invoer en uitvoer). Bronnen:
- https://code.visualstudio.com/docs/agent-customization/prompt-files
- https://github.com/github/awesome-copilot/blob/main/instructions/prompt.instructions.md
Geraadpleegd op 2026-12-25.

Let op: prompt files draaien alleen in de Local-harness van VS Code. Die is verouderd en
wordt uiterlijk februari 2027 verwijderd. De opvolger is een skill
(`.github/skills/<naam>/SKILL.md`).

In de tekst mag je `${input:naam:hint}` en `${selection}` gebruiken. Verwijder dit commentaar.
-->

Voer `<agent-naam>.<taak>` uit zoals vastgelegd in
[<agent-naam>](../agents/<agent-naam>.agent.md).

## Invoer
- Verplicht: <invoer>
- Optioneel: <invoer>

## Uitvoer
- <resultaat, vorm en locatie>
