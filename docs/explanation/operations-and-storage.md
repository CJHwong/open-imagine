# Shared operations and storage

The UI and API use the same application use cases and model checks.
One active operation owns the engine, and the others wait in line.
The page sends its jobs with a private key, so other callers see only that something runs.
The top bar of the page says so too, and offers to stop it.
The server continues running jobs after a tab becomes hidden.

Models load on demand. When another model runs, the [memory policy](../reference/configuration.md) decides whether the last one stays loaded.
Batches reuse supported models and conditioning within one reservation, rather than letting competing requests load different engines.
This reduces repeated setup where measured beneficial; it does not imply all items compute in parallel.
See [Design decisions](design-decisions.md) for the workload-specific results and fallback paths.

Browser persistence and server retention serve different purposes.
The page keeps words, references and results in IndexedDB, for its address and port.
**Forget everything when I close this page** moves them into the memory of the tab and clears the disk.

The gallery draws only the works near the visible part. [The page](page.md) records these rules.

While a job of the page runs, the page requests a screen wake lock where
the browser supports it. The lock is released on completion, loss of status, or leaving the page,
and requested again when a busy tab becomes visible. Browser permission, power settings, and
secure-context requirements can prevent acquisition; generation does not depend on it.

The server retains recent metadata and outputs in memory for API clients and open tabs.
Public results expire after 10 minutes, 32 operations, or 256 MiB, whichever limit comes first.
A restart clears public results. API results exist before the page opens; opening a page is not required to save them in server memory.
Download outputs you need to keep beyond these limits.

Private operations store encrypted results in `~/.local/share/open-imagine/private-results/private-results.sqlite3`.
The original caller key permits repeated downloads until deletion or one hour after completion.
Completed private results survive restart. Public requests never show private operations.
The server checks expiry during requests, once per minute in the background, and on startup.
Requests reject expired results immediately. Background deletion can follow expiry by about one minute.
The GPU worker blocks on its queue between calls. These scheduling changes leave model caching unchanged.
