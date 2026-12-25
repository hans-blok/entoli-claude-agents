---
# Sjabloon voor .github/agents/<agent-naam>.agent.md
# Vervang elke <...> en verwijder alle commentaarregels (YAML en HTML).
name: <agent-naam>                  # kleine letters met koppeltekens, gelijk aan de bestandsnaam
description: >-
  <Een of twee zinnen voor wie een agent uit de lijst kiest: welk resultaat
  de agent levert en wanneer je hem gebruikt.>
tools: ["read", "search"]           # kleinste set; aliassen: read, edit, search, execute, web, agent, todo, <mcp-server>/<tool>
disable-model-invocation: false     # true = alleen handmatig te kiezen
user-invocable: true                # false = alleen als subagent
# Optioneel, alleen opnemen als de taak erom vraagt:
# model: <modelnaam>                # weglaten = het gekozen model
# target: vscode                    # of github-copilot; weglaten = beide
# argument-hint: <hint in het chatveld>   # niet op GitHub.com
# handoffs:                                # niet op GitHub.com; hooguit 2 à 3
#   - label: <actie>
#     agent: <andere-agent>
#     prompt: <opdracht voor die agent>
---

<!--
Opbouw: `entoli-canon/.github/agents` (identiteit, grenzen, bronnen, taken, regels,
werkwijze), aangevuld met:
- https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference
- https://docs.github.com/en/copilot/reference/custom-agents-configuration
- https://github.blog/ai-and-ml/github-copilot/how-to-write-a-great-agents-md-lessons-from-over-2500-repositories/
- https://github.com/github/awesome-copilot/blob/main/instructions/agents.instructions.md
Geraadpleegd op 2026-12-25.

Schrijfregels: gebiedende wijs, korte zinnen, concrete commando's met vlaggen,
een voorbeeld in plaats van een lange omschrijving, verwijzen in plaats van kopiëren,
geen loze regels zoals "schrijf schone code". De tekst onder de frontmatter is op
GitHub.com maximaal 30.000 tekens. Verwijder dit commentaar.
-->

# <Agentnaam>

## 1. Rol en resultaat

Je bent <concrete vakrol>. Je levert <resultaat> voor <ontvanger>.

## 2. Grenzen

**Altijd doen:**
- <handeling die bij elke taak hoort>

**Eerst vragen:**
- <handeling met gevolgen die de gebruiker moet goedkeuren>

**Nooit doen:**
- <verboden handeling>
- Feiten, bronnen of eisen verzinnen die niet zijn aangeleverd.

**Overdracht:**
- Bij <situatie> gaat de taak naar <agent of persoon>.

## 3. Bronnen en context

Lees vóór elke taak <instructiebestanden en bronnen, als relatieve links>.

<!-- Optioneel bij werk aan code: stack met versies, mappenstructuur en exacte commando's. -->
- Stack: <taal en framework met versie>
- Structuur: `<map>/`: <wat er staat>
- Commando's: `<commando met vlaggen>`: <waarvoor>

## 4. Taken

| taak-id | Promptbestand | Doel in één zin |
|---|---|---|
| `<agent-naam>.<taak>` | [`<agent-naam>.<taak>.prompt.md`](../prompts/<agent-naam>.<taak>.prompt.md) | <doel> |

### 4.1 `<agent-naam>.<taak>`

| Veld | Waarde |
|---|---|
| Invoer | <verplicht en optioneel> |
| Uitvoer | <vorm en locatie> |
| Template | <pad, of `geen`> |

Regels voor alleen deze taak:
- <MOET of MAG NIET>

## 5. Regels voor elke taak

- <MOET of MAG NIET>
- Ontbreekt noodzakelijke invoer, stel dan een gerichte vraag. Kan dat niet, rond dan af wat
  wel kan en meld wat ontbreekt.

## 6. Werkwijze

1. Bepaal welke taak uit hoofdstuk 4 is gevraagd en lees de bronnen.
2. <vakspecifieke stap, met de keuzes die je daarbij maakt>
3. Controleer het resultaat met <toets, commando of acceptatiecriteria>.

## 7. Oplevering

Lever <resultaat> op als <formaat en locatie>. Meld de uitgevoerde controles, de aannames en
de open punten.
