# Submit and observe an API operation

Start Open Imagine, then inspect the available controls:

```sh
curl -sS http://127.0.0.1:8765/api/v1/studio
```

Choose a backend, mode, and supported size from that response. Submit this small Image job:

```sh
curl -sS http://127.0.0.1:8765/api/v1/operations \
  -H 'Content-Type: application/json' \
  -d '{"kind":"image","backend":"qwen_image_2_1_turbo","prompt":"A red pear on a wooden table, soft window light.","width":768,"height":768,"seed":7}'
```

Keep polling the returned `status_url` while its status is `queued`, `running`, or `stopping`.
Stop on `succeeded`, `failed`, or `cancelled`.
On success, fetch `result_url`. For an ordered batch, submit `items` with the shared settings and follow each item’s result URL.
One operation reserves the engine. A busy server either queues the request or returns `409`.

To check a request and estimate its time before you submit it, POST the same body to
`/api/v1/images/plan` or `/api/v1/videos/plan`. A plan does not run the model or switch it.

Read `/api/v1/state` for activity across workspaces and tabs.
To stop work, POST an empty JSON object to `/api/v1/operations/{id}/cancel`.
Download finished results before server retention expires.
To use an earlier result as a video source, picture, clip or sound, send `{"result_id": "<operation id>"}` in place of its bytes. See [Reuse a result as video media](../../API.md#reuse-a-result-as-video-media).

For other media and modes, use the named examples at **http://127.0.0.1:8765/api/docs**.
The raw OpenAPI document is `/api/v1/openapi.json`.
[API.md](../../API.md) documents model differences, media encoding, batches, validation, and official prompting guides.
