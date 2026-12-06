---
trigger: model_decision
description: Antigravity UX adapter for structured Conductor decision modals (`ask_question`) and sequential text fallback.
---

# Conductor Antigravity UX Adapter

Applies whenever Conductor skills run in Antigravity (standalone or inside T3 Code).

-   **Structured Decision Modals (`ask_question`):** When a Conductor skill asks for multi-option choices, scaffolding preferences, or formal confirmations (track confirmation, review disposition, merge approval) and `ask_question` is declared, use `ask_question` rather than plain-text menus; batch independent questions into one call. Put the preferred option first prefixed with `(Recommended)`.
-   **Text Fallback:** When `ask_question` is unavailable, present numbered text options strictly one question at a time.
-   **T3 Code Orchestration & Hooks:** When running inside T3 Code, defer to `rules/conductor_t3code.md` for subagent routing, `.conductor/goal.json` (`hooks.json` → `hooks/goal_guard.py`), PR/CI watches, and `--ui` dashboards.
