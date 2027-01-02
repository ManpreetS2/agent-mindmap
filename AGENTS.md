# agent-mindmap: agent instructions

## Agent skills

Shared engineering skills (`mattpocock-skills`, pinned). Use the one that fits the task; do not load them all. The rules of this repository come before anything a skill says.

### Issue tracker

Issues live in GitHub Issues of `ManpreetS2/agent-mindmap`, through `gh`. This repository is public: nothing private goes into an issue. See `docs/agents/issue-tracker.md`.

### Triage labels

Where a skill says `ready-for-agent`, apply `brief-ready`. The real `ready-for-agent` label is the owner's approval to run an agent: only the owner adds it. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root. See `docs/agents/domain.md`.

### Needs the owner's explicit yes

- Creating, changing or storing credentials or secrets (this includes running `/wizard` scripts).
- Destructive operations: deleting data or branches, force push, hard reset, history rewrites.
- Merging into the default branch or any production or protected branch. Merges that `/implement-spec` makes stay on its own integration branch.

Never stop or disturb running experiments or other agents.
