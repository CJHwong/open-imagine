# Shared operations and storage

The UI and API use the same application use cases and model checks.
One active operation owns the engine. It selects the corresponding UI workspace and locks conflicting controls.
Every visible tab follows its progress, pending gallery item, and result, including when an API client starts it.
Visible tabs poll every five seconds while idle and every 350 milliseconds during generation.
Hidden tabs stop shared polling and refresh immediately when visible.
The server continues running jobs after a tab becomes hidden.
This keeps the browser useful as a monitor for scripts and agents.

Models load on demand. Workspace switches release inactive model memory.
Batches reuse supported models and conditioning within one reservation, rather than letting competing requests load different engines.
This reduces repeated setup where measured beneficial; it does not imply all items compute in parallel.
See [Design decisions](design-decisions.md) for the workload-specific results and fallback paths.

Browser persistence and server retention serve different purposes.
**Keep in this browser** controls local drafts, references, and saved media. Its storage belongs to the address and port.
Turning it off clears that local data after open tabs have loaded their saved media into memory.
If another tab cannot prepare its media, clearing is cancelled so its gallery remains usable.

Galleries restore searchable metadata first. Only cards around the visible region are mounted;
thumbnails and full previews load from IndexedDB when needed. Small caches retain recent previews,
and offscreen thumbnail URLs are released. Voice stores audio separately from project metadata;
older saved Voice projects migrate automatically in one database transaction.
Keeping media only in memory requires retaining its originals until the tab closes.

While the server reports an active operation, visible tabs request a screen wake lock where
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

Video thumbnail motion uses small cached contact sheets. Two decoders prepare visible
previews concurrently. Each tile starts moving as soon as its sheet is ready. Cached
sheets bypass the decoder queue. A shared clock
draws each frame into a fixed canvas viewport, avoiding a translated sprite. Static posters
remain visible during preparation, reduced motion and generation. Hidden or offscreen
previews stop drawing and release their active resources.
