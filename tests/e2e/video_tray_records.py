"""A video record with every reference kind, and the plan the studio's own controller gives it.

Use the production CUDA record with the stub's backend id for plan requests.
"""

import json
from dataclasses import asdict, replace

from studio.l1_entities.errors import StudioError
from studio.l3_interface_adapters.controllers.video_controller import plan_request
from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3.capabilities import minimax_h3_cuda_capabilities


def multimodal_capabilities(backend_id="minimax_h3"):
    return replace(minimax_h3_cuda_capabilities(), backend_id=backend_id)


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
    if request.notes:
        document["notes"] = list(request.notes)
    return 200, document
