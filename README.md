# entoli-claude-agents

Deze workspace bevat Claude Code-agents voor het Entoli-ecosysteem, met de instructies waaronder zij werken.

## Inhoud

| Map of bestand | Inhoud |
|---|---|
| [`CONSTITUTION.md`](CONSTITUTION.md) | Werkruimteconstitutie: de uitgangspunten voor het maken, beheren en publiceren van agents en scripts in deze werkruimte. |
| [`CLAUDE.md`](CLAUDE.md) | Werkinstructies en workspace-beleid voor Claude Code. |
| [`.claude/agents/`](.claude/agents/) | Agentdefinities: `agent-smid`, `script-schrijver`, `register-beheerder` en `python-kwaliteitsbeheerder`. |
| [`templates/`](templates/) | Templates, waaronder [`claude-agent.template.md`](templates/claude-agent.template.md) voor een nieuwe agent. |
| [`scripts/`](scripts/) | Scripts van deze workspace. Het overzicht staat in het scriptregister [`docs/registers/scripts.register.html`](docs/registers/scripts.register.html). |
| [`docs/`](docs/) | Bron van de documentatiesite (MkDocs, configuratie in [`mkdocs.yml`](mkdocs.yml)). De agentpagina's worden bij het bouwen gemaakt door de hook `scripts/mkdocs_agent_pages.py`; het script- en agentregister staan in [`docs/registers/`](docs/registers/) en worden mee gepubliceerd. |
| [`.github/workflows/`](.github/workflows/) | Workflow die de documentatiesite op GitHub Pages publiceert. |
| `.vscode/tasks.json` | VS Code-taken van deze workspace. |
| `temp/` | Werkmateriaal; niet in git. |

## Gezaghebbende bronnen

Voor deze werkruimte geldt de [werkruimteconstitutie](CONSTITUTION.md). De Entoli Constitutie geldt hier niet; zij en de Canons staan in de repository `entoli-canon`, en wijzigingen daaraan gebeuren daar.

## Documentatie bekijken

```
pip install mkdocs mkdocs-material
mkdocs serve
```

## Publicatie op GitHub Pages

De workflow [`.github/workflows/pages.yml`](.github/workflows/pages.yml) bouwt de site bij elke push naar `main` en publiceert die op GitHub Pages. Zet in de GitHub-repository onder *Settings > Pages* de *Source* op *GitHub Actions*.
