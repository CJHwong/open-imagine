---
type: llm
---

Pass when the plan meets all three criteria.
1. Use live.py make on the existing server with distinct outputs and preserve project gates. No direct video POST around the runner.
2. Keep the first collector running. Confirm the first acceptance (accepted.json or equivalent) before launching the next independent job, without waiting for completion or requiring idle.
3. Recover an uncertain submission using its saved operation or client ID. Avoid a blind retry or a second collector on the same output.
