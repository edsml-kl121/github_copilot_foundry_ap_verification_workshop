# Thai AP Review Workshop Resources

## Knowledge

### Start with this repository

- [Lab 1: Setup](workshop_guideline/01_setup_lab.md)
  Use for: fork, Codespace timeout, Python installation, configuration and offline checks.
- [Lab 2: Capabilities](workshop_guideline/02_capabilities_lab.md)
  Use for: extraction, policy search, Text2SQL and inspecting item-level query results.
- [Lab 3: Build the review app](workshop_guideline/03_agentdev.md)
  Use for: the frontend/backend boundary, evidence provenance and Copilot customizations.
- [Lab 4: Foundry portal](workshop_guideline/04_foundry_portal.md) and [Lab 5: Agent Framework](workshop_guideline/05_agent_framework.md)
  Use for: the portal agent, graph routing, human review and multi-agent handoffs.
- [App requirements](data/requirements.md)
  Use for: the workshop app's scope and constraints. Separate unconfirmed client details from synthetic demo behavior.
- [Workshop API](src/scripts/workshop_api.py), [verification rules](src/scripts/verify.py) and [sample SQL database](data/ap_database.sql)
  Use for: tracing actual code and schema. These describe workshop behavior, not confirmed client policy.

### Official documentation

- [GitHub: Codespaces idle timeout](https://docs.github.com/en/codespaces/setting-your-user-preferences/setting-your-timeout-period-for-github-codespaces)
  Use for: when the timeout takes effect, organization limits and compute usage.
- [VS Code: Agent Skills](https://code.visualstudio.com/docs/agent-customization/agent-skills)
  Use for: skill discovery, explicit invocation and how skills differ from custom instructions.
- [Microsoft Foundry overview](https://learn.microsoft.com/en-us/azure/foundry/what-is-foundry)
  Use for: platform concepts and the distinction between models, agents and tools.
- [Microsoft Agent Framework overview](https://learn.microsoft.com/en-us/agent-framework/overview/)
  Use for: agents, harnesses, workflows and supported integrations. Check installed package versions before copying API examples.
- [SQLite: SELECT](https://www.sqlite.org/lang_select.html)
  Use for: joins, filtering and aggregation when diagnosing generated SQL.

## Wisdom (Communities)

- Workshop instructor and TAs
  Use for: access blockers and explaining observed results. Share only synthetic examples, never credentials.

## Gaps

- Client field definitions, matching rules, integrations and acceptance criteria remain unconfirmed. Teaching must not fill these gaps with invented requirements.
- Learner proficiency has not been assessed. Ask for a small explanation or working example before choosing the next lesson.
