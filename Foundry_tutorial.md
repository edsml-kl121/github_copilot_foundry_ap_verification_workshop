# Quick reference

Full steps are in [`workshop_guideline/`](workshop_guideline/). Troubleshooting is at the end of [Lab 1](workshop_guideline/01_setup_lab.md).

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.template .env                                   # fill in Foundry values
python src/scripts/02_content_understanding.py --setup  # once per resource
python src/scripts/00_check_setup.py
```

First fork the repository, set the Codespaces idle timeout to 180 minutes, and create a Codespace on your fork's `main` branch, as shown in [Lab 1](workshop_guideline/01_setup_lab.md). Install the root `requirements.txt`, not the app specification in [data/requirements.md](data/requirements.md). Participants need the **Foundry User** role on the project; ask the instructor to provision models or check access. The Contoso documents and rules are synthetic workshop data, not client policy.

## Scripts (`src/scripts/`)

| Command | Capability |
|---|---|
| `python src/scripts/01_basic_chat.py` | Multi-turn chat |
| `python src/scripts/02_content_understanding.py [file] [--method layout-genai\|cu-fields\|compare]` | Invoice extraction |
| `python src/scripts/03_vector_search.py ["question"]` | Policy Q&A with File Search |
| `python src/scripts/04_text2sql.py ["question"]` | Read-only Text2SQL |
| `python src/scripts/05_ap_verification_pipeline.py [--offline] [--extractor layout-genai]` | Full pipeline |
| `python src/scripts/06_agent_framework.py [invoice]` | Sequential baseline |
| `python src/scripts/07_graph_workflow.py [invoice]` | Deterministic graph and AI memo |
| `python src/scripts/08_human_review.py [invoice]` | Human review pause and resume |
| `python src/scripts/09_multi_agent_handoff.py ["question"]` | Multi-agent handoff |
| `python -m unittest discover -s src/scripts -p 'test_*.py'` | Offline tests |

## App (after Lab 3)

```bash
python -m uvicorn src.backend.main:app --port 8000 --reload   # terminal 1, repo root
cd src/frontend && npm install && npm run dev                  # terminal 2
```

Python uses the `.env` API key. The Foundry portal Code tab uses Entra ID (`az login`, **Foundry User** role on the project).

## Copilot harness quick reference

- **Instructions** load automatically by workspace or matching file pattern; inspect **Chat: Open Customizations**.
- **Skills** are repeatable workflows. Type `/` in Copilot Chat and select `/ap-acceptance-test`, or ask Copilot to use that skill.
- **Bundled teaching skill:** review the [upstream source and license](.github/skills/teach/UPSTREAM.md). Invoke `/teach` explicitly in the workshop workspace as shown in Lab 3. It reads [MISSION.md](MISSION.md), [RESOURCES.md](RESOURCES.md) and [NOTES.md](NOTES.md), then creates lesson files in the current directory.
- **Custom agents:** the repo includes read/search-only `code-review` and `security-review` profiles. Ask the main agent to delegate by intent, inspect the selected specialist, then compare with `Use the code-review subagent...`. Selecting an agent in the picker instead changes your active role.
- **Delegation tools:** Copilot sessions use `task`; Local sessions can expose `runSubagent` / `#runSubagent`. Use the tool your harness provides.

## Lab 5 progression

```
Foundry portal agent: instructions + File Search
Prepared Python examples: graph -> human review -> handoff
Copilot integration exercise: memo agent + local skill -> FastAPI -> React
```

The graph, human review and handoff are runnable scripts, not prebuilt app endpoints. They use the Foundry model endpoint, not the saved portal agent. The local memo agent explicitly registers its skill; an ordinary portal prompt agent does not automatically load it. Human confirmation accepts a draft or continues the demo, never approves an invoice or payment. Keep the original rules result separate from the AI memo.
