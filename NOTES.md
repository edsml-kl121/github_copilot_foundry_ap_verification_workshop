# Teaching Notes

## Teaching style

- Start from [MISSION.md](MISSION.md) and ground explanations in [RESOURCES.md](RESOURCES.md).
- Keep lessons short: one concept, one runnable exercise, one observable result.
- Avoid walls of text. Use short headings, bullets and a simple plain-text diagram when useful.
- Include only the main file/function references. Explain prerequisites, expected output and side effects before commands.
- Keep app UI text and AI answers in Thai; preserve JSON keys, outcome codes and ISO dates.

## First session

- Check which lab the learner has reached and what they can already explain. Do not assume completed labs mean mastery.
- For app architecture, trace one action: React -> FastAPI -> workshop helper -> evidence/rules -> Thai UI.
- Contrast offline fixture checks with Azure-backed extraction and model calls.

## Learning state

No learner mastery is recorded yet. Create `learning-records/0001-<topic>.md` only after demonstrated understanding or explicitly stated prior knowledge. Create `lessons/`, `reference/` and `assets/` when the first lesson needs them; these generated directories are ignored by Git.
