"""A video record with every reference kind, and the plan the studio's own controller gives it.

The Mac stub serves MiniMax H3 on MLX, whose Generate takes no reference clip or listed sound
yet. The tray checks need one that does, so they hand the page the CUDA H3 record, widened to
the limits a multimodal mode declares, and answer its plan with `plan_request` run on that same
record. The labels are the controller's, not a copy of its rule.
"""

import json
from dataclasses import asdict, replace

from studio.l1_entities.errors import StudioError
from studio.l1_entities.reference import AUDIO, REFERENCE, VIDEO
from studio.l3_interface_adapters.controllers.video_controller import plan_request
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import minimax_h3_cuda_capabilities


def _widened(kind):
    if kind.kind == VIDEO:
        return replace(kind, maximum=3)
    if kind.kind == AUDIO and kind.role == REFERENCE:
        return replace(kind, maximum=3)
    return kind


def multimodal_capabilities(backend_id="minimax_h3"):
    """CUDA H3's record, its Generate taking 3 clips and 3 sounds beside keyframes, 12 in all."""
    base = minimax_h3_cuda_capabilities()
    modes = tuple(
        replace(
            mode,
            references=tuple(_widened(kind) for kind in mode.references),
            clips_with_keyframes=True,
            max_media_references=12,
        )
        if mode.id == "generate"
        else mode
        for mode in base.modes
    )
    return replace(base, modes=modes, backend_id=backend_id)


def record_json(capabilities):
    return json.loads(json.dumps(asdict(capabilities), default=list))


def plan_answer(body, capabilities):
    """The status and the document the plan route would give this body on `capabilities`."""
    try:
        request = plan_request(body, capabilities.backend_id, capabilities)
    except StudioError as error:
        return 400, {"error": str(error)}
    document = {
        "backend": request.backend,
        "mode": request.mode,
        "estimate": None,
        "reference_labels": [{"kind": one.kind, "labels": list(one.labels)} for one in request.reference_labels],
    }
    if request.label_notes:
        document["label_notes"] = list(request.label_notes)
    return 200, document
