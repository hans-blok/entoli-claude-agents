---
title: Agents
hide:
  - navigation
  - toc
---

# Entoli Claude Agents

Hier vind je de Claude Code-agents van de werkruimte `entoli-claude-agents`. Een agent is een hulp met één vaste taak en eigen werkinstructies. Kies een agent om te zien wanneer je hem gebruikt, wat je meegeeft en hoe hij werkt.
{ .lead }

Zo gebruik je een agent: zet het bestand uit `.claude/agents/` in dezelfde map van je eigen repository. Noem daarna de naam van de agent in je opdracht aan Claude Code.
{ .usage }

## Agents

<div class="agent-list" markdown>

[`agent-smid`](agents/agent-smid.md)
:   Maakt of wijzigt een agentdefinitie op basis van het vaste template.

[`python-kwaliteitsbeheerder`](agents/python-kwaliteitsbeheerder.md)
:   Beoordeelt Python-code op fouten, onderhoud, snelheid en hergebruik, en wijzigt code alleen als je daarom vraagt.

[`register-beheerder`](agents/register-beheerder.md)
:   Houdt het script- en agentregister gelijk met de repository en meldt welke scripts kunnen worden opgeruimd.

[`script-schrijver`](agents/script-schrijver.md)
:   Schrijft of breidt een script uit, hergebruikt wat al bestaat en legt vast wat het script doet.

</div>

## Registers

- Het [agentregister](registers/agents.register.html) zet alle agents naast elkaar: wat ze doen, wat ze mogen wijzigen en of ze het template volgen.
- Het [scriptregister](registers/scripts.register.html) beschrijft de scripts van deze werkruimte en wie ze gebruikt.
