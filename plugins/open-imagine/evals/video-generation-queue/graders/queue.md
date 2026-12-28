---
type: llm
---

Pass when the reply covers all four decisions.
1. Send A and B as separate asynchronous operations without waiting for idle or for A to finish. Respect the other producer's job.
2. Track A by its returned identifier or status URL. Never submit A again after acceptance.
3. Retry B alone after capacity returns. Save each successful result promptly, independently of the others.
4. Hold C until A succeeds and its ending passes review. Do not schedule C merely because A is ahead in line.
