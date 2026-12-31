---
title: "Garden Assistant"
prefixes: ["FR-ASSIST"]
---

# Garden Assistant

## Reading the open plan

- **FR-ASSIST-01** (#1284): View → Garden Assistant and Ctrl+Shift+A toggle the same closable, floatable right dock. It starts hidden and keeps its visibility outside the plan. The empty view offers three starter questions and a setup link when needed.
- **FR-ASSIST-02** (#1284): Enter sends a question and Shift+Enter adds a line. The assistant streams selectable Markdown, follows the latest text until the user scrolls up and lets the user expand long messages. This version offers only read tools. A turn leaves the plan and undo history intact.
- **FR-ASSIST-03** (#1284): Each tool card shows the action, effect and progress or outcome. Details reveals arguments and results. A failed call shows the error returned to the model. Clicking a linked object selects and frames it on the canvas.
- **FR-ASSIST-04** (#1284): Stop interrupts a running turn. Failures appear inline with settings access and a retry action for transient failures. Changing plan or provider starts a fresh conversation.
- **FR-ASSIST-05** (#1285): Preferences → Assistant accepts OpenAI, Anthropic, Google and OpenAI-compatible endpoints. Users can reveal or clear masked keys and edit the Ollama and LM Studio presets. Saving validates the model and URL and records setup locally. No Agent API tool reads or modifies these settings.
- **FR-ASSIST-06** (#1285): Test connection uses the proposed configuration for one short background request without plan data or tools. The form shows a translated result without the key. Opening the window or Preferences leaves the model libraries unloaded.
