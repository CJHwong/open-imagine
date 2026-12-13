"""Plain JSON view models shared by HTTP entry points."""

import base64
import re
import time
from dataclasses import asdict
from typing import Any

from studio.l1_entities.estimate_stages import with_residency
from studio.l1_entities.lora import LoraSkip, LoraUse
from studio.l1_entities.reference_rows import ReferenceRowCount
from studio.l1_entities.run_progress import RunProgress
from studio.l2_use_cases.describe_studio_use_case import StudioView
from studio.l2_use_cases.plan_audio_use_case import PlanAudioResponse
from studio.l2_use_cases.plan_image_use_case import PlanImageResponse
from studio.l2_use_cases.plan_video_use_case import PlanVideoResponse
from studio.l2_use_cases.rewrite_prompt_use_case import RewriteResponse
from studio.l2_use_cases.run_image_use_case import RunImageResponse


def image_document(response: RunImageResponse) -> dict[str, Any]:
    image = response.image
    return {
        "completed_at": time.time(),
        "png_base64": base64.b64encode(image.png).decode("ascii"),
        "width": image.width,
        "height": image.height,
        "seed": image.seed,
        "steps": image.steps,
        "elapsed": round(response.elapsed, 1),
        "position": response.position,
        "mode": response.mode,
        "prompt": response.prompt,
        "reference": response.reference,
        "loras": lora_document(response.loras),
    }


def plan_document(
    response: PlanImageResponse | PlanVideoResponse | PlanAudioResponse, resident: bool | None = None
) -> dict[str, Any]:
    """What a run would do. The LoRAs join the settings when the model offers any, so a
    caller can send `effective_options` back to the run route as they are. `resident` says
    whether the studio holds the model now, and None when the studio does not say."""
    options = dict(response.effective_options)
    if response.offers_loras:
        options["loras"] = lora_document(response.loras)
    estimate = asdict(with_residency(response.estimate, resident))
    estimate["excludes"] = list(estimate["excludes"])
    estimate["stages"] = list(estimate["stages"])
    estimate["may_add"] = list(estimate["may_add"])
    document = {
        "backend": response.backend,
        "mode": response.mode,
        "count": response.count,
        "effective_options": options,
        "estimate": estimate,
    }
    if isinstance(response, PlanVideoResponse):
        document["reference_labels"] = [
            {"kind": one.kind, "labels": list(one.labels)} for one in response.reference_labels
        ]
        document["reference_rows"] = _reference_rows_document(response.reference_rows)
        if response.notes:
            document["notes"] = list(response.notes)
    return document


def _reference_rows_document(count: ReferenceRowCount | None) -> dict[str, Any]:
    """The rows the plan counts against the mode's cap, or unavailable when the mode sets none."""
    if count is None:
        return {"basis": "unavailable", "used": None, "limit": None}
    return {"basis": "computed", "used": count.used, "limit": count.limit}


def lora_document(picks: tuple[LoraUse, ...]) -> list[dict[str, Any]]:
    """The LoRAs a run used, each at the strength it got."""
    return [{"id": pick.id, "strength": pick.strength} for pick in picks]


def lora_skip_document(skips: tuple[LoraSkip, ...]) -> list[dict[str, Any]]:
    """The LoRAs a run applied only in part, and the removed blocks each one reaches."""
    return [
        {"id": skip.id, "skipped": skip.skipped, "total": skip.total, "blocks": list(skip.blocks)} for skip in skips
    ]


def rewrite_document(response: RewriteResponse) -> dict[str, Any]:
    if response.cancelled:
        return {"cancelled": True}
    return {"prompt": response.prompt, "size": response.size, "elapsed": round(response.elapsed, 1)}


def native_image_progress(progress: dict[str, Any]) -> dict[str, Any]:
    # The label and counters share one snapshot, so a continuation cannot combine
    # the next image's index with the previous image's finished counters.
    match = re.fullmatch(r"([1-9]\d*) of ([1-9]\d*)", progress.get("label", ""))
    if match is None:
        return progress
    index, count = map(int, match.groups())
    if count < 2 or index > count:
        return progress
    total = progress["total"] or 1
    step = progress["step"] if progress["total"] else 0
    return {**progress, "step": (index - 1) * total + step, "total": count * total}


def progress_document(state: RunProgress) -> dict[str, Any]:
    return {
        "running": state.running,
        "stage": state.stage,
        "step": state.step,
        "total": state.total,
        "phase": state.phase,
        "label": state.label,
        "kind": state.kind,
        "stopping": state.stopping,
        "request_id": state.request_id,
    }


def studio_document(view: StudioView) -> dict[str, Any]:
    """What the page draws, in the page's own terms, so a caller can read the sizes,
    modes, Looks and templates a model offers before it sends one."""
    image = {
        "active": view.active.backend_id,
        "backends": [
            {"id": one, "name": name, "description": text, "engine": engine}
            for one, name, text, engine in view.backends
        ],
        "capabilities": asdict(view.active),
    }
    video = None
    if view.active_video is not None:
        video = {
            "active": view.active_video.backend_id,
            "backends": [
                {"id": one, "name": name, "description": text, "engine": engine}
                for one, name, text, engine in view.video_backends
            ],
            "capabilities": asdict(view.active_video),
            "rewrite_modes": list(view.video_rewrite_modes),
        }
    return {"image": image, "video": video, "rewrite_modes": list(view.rewrite_modes)}


def operation_document(record: dict[str, Any]) -> dict[str, Any]:
    """Routes belong to the HTTP view, not the shared operation store."""
    document = dict(record)
    retained = document.pop("result_retained")
    document.pop("pending_admission", None)
    document.pop("payload_bytes", None)
    # The owner is the digest of a caller's key. A document says only that one exists,
    # and a shared record keeps its old shape.
    if document.pop("owner", ""):
        document["private"] = True
    operation_id = document["id"]
    document["status_url"] = f"/api/v1/operations/{operation_id}"
    document["result_url"] = f"/api/v1/operations/{operation_id}/result" if retained else None
    return document
