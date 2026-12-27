# entoli-claude-agents

Deze workspace bevat Claude Code-agents voor het Entoli-ecosysteem, met de instructies waaronder zij werken.

## Inhoud

| Map of bestand | Inhoud |
|---|---|
| [`constitution.md`](constitution.md) | Werkruimteconstitutie: de uitgangspunten voor het maken, beheren en publiceren van agents en scripts in deze werkruimte. |
| [`CLAUDE.md`](CLAUDE.md) | Instructies voor Claude Code; in elke repository gelijk. |
| [`.claude/agents/`](.claude/agents/) | Agentdefinities: `agent-smid`, `copilot-smid`, `script-schrijver`, `register-beheerder`, `python-kwaliteitsbeheerder`, `artikelschrijver`, `begrippen-beheerder`, `entoli-sitebouwer` en `handleidingschrijver`. |
| [`claude-agents.register.json`](claude-agents.register.json) | Register van de Claude-agents in JSON, met het schema [`schemas/claude-agents.register.schema.json`](schemas/claude-agents.register.schema.json). Gegenereerd door `scripts/genereer_claude_agents_register.py`, bij elke commit door de Git-hook `scripts/hooks/pre-commit`; niet met de hand wijzigen. |
| [`claude-scripts.register.json`](claude-scripts.register.json) | Register van de scripts onder `scripts/` in JSON, met het schema [`schemas/claude-scripts.register.schema.json`](schemas/claude-scripts.register.schema.json). Lees het voordat je een script schrijft. Gegenereerd uit de metadataheaders door `scripts/genereer_claude_scripts_register.py` (met `--root` ook voor een andere repository), bij elke commit door de Git-hook `scripts/hooks/pre-commit`; niet met de hand wijzigen. |
| [`templates/`](templates/) | Templates, waaronder [`claude-agent.template.md`](templates/claude-agent.template.md) voor een nieuwe Claude-agent, en [`github-agent.template.md`](templates/github-agent.template.md) en [`github-prompt.template.md`](templates/github-prompt.template.md) voor een GitHub Copilot custom agent met promptbestand. |
| [`scripts/`](scripts/) | Scripts van deze workspace. Het overzicht staat in het scriptregister [`docs/registers/scripts.register.html`](docs/registers/scripts.register.html). |
| [`docs/`](docs/) | Bron van de documentatiesite (MkDocs, configuratie in [`mkdocs.yml`](mkdocs.yml)). De agentpagina's worden bij het bouwen gemaakt door de hook `scripts/mkdocs_agent_pages.py`; het script- en agentregister staan in [`docs/registers/`](docs/registers/) en worden mee gepubliceerd. |
| [`.github/workflows/`](.github/workflows/) | Workflow die de documentatiesite op GitHub Pages publiceert. |
| `.vscode/tasks.json` | VS Code-taken van deze workspace. |
| `temp/` | Werkmateriaal; niet in git. |

## Agents gebruiken in andere repositories

Koppel de agentmap aan je gebruikersmap. Dan zijn de agents in al je repositories beschikbaar:

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\agents" -Target "C:\git\entoli-claude-agents\.claude\agents"
```

De agents lezen het pad van het scriptregister, het agentregister en het agenttemplate, en de verplichte metadatavelden uit de instructies van de repository waarin ze werken. Zie de sectie "Instellingen voor de gedeelde agents" in [`constitution.md`](constitution.md).

## Gezaghebbende bronnen

Voor deze werkruimte geldt de [werkruimteconstitutie](constitution.md). De Entoli Constitutie geldt hier niet; zij en de Canons staan in de repository `entoli-canon`, en wijzigingen daaraan gebeuren daar.


## Publicatie op GitHub Pages

De workflow [`.github/workflows/pages.yml`](.github/workflows/pages.yml) bouwt de site bij elke push naar `main` en publiceert die op GitHub Pages. Zet in de GitHub-repository onder *Settings > Pages* de *Source* op *GitHub Actions*.
