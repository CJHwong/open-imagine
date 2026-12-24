"""The JSON API: the page's own use cases, with JSON in and JSON out.

The page posts a form and draws an HTML fragment from its answer. A program cannot
read that fragment, so this adapter sits beside it and speaks JSON. It does not
re-implement a rule: a JSON body is turned into the same form the page sends, and
the same controller and use cases answer, so a limit or a refusal cannot differ
between the two doors.

A batch is one request here. The page follows a chain, one image per request, and
this reads that chain to its end and answers with every image in one document.

A caller that sends a private key owns its operations. The record keeps none of its
words: it holds no prompt and no settings, and only that key can read it. Its result
stays encrypted on disk for one hour and supports repeated downloads. The run itself still needs the words, and
API.md lists the copies that a run makes.
"""

import hashlib
import io
import json
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from typing import Any

import soundfile

from studio.l1_entities.errors import (
    BackendBusy,
    Cancelled,
    InvalidJob,
    ModelOutOfDate,
    OperationMissing,
    StudioError,
    UnknownBackend,
)
from studio.l1_entities.model_readiness import PREPARING, READY
from studio.l1_entities.music_examples import examples as examples_library
from studio.l1_entities.music_job import MusicResult
from studio.l1_entities.music_score_tools import mashup_scores, transform_score
from studio.l1_entities.operation import OperationOutput
from studio.l1_entities.rewrite_progress import RewriteProgress
from studio.l1_entities.run_progress import RunProgress
from studio.l1_entities.video_job import VideoResult
from studio.l1_entities.voice_job import SpeechResult
from studio.l2_use_cases.boundaries.model_readiness_gateway import ModelReadinessGateway
from studio.l2_use_cases.boundaries.operation_gateway import OperationGateway
from studio.l2_use_cases.boundaries.prompt_rewriter_gateway import PromptRewriterGateway
from studio.l2_use_cases.boundaries.studio_settings_gateway import StudioSettingsGateway
from studio.l2_use_cases.complete_operation_use_case import CompleteOperationUseCase
from studio.l2_use_cases.model_readiness_gate import require_ready
from studio.l2_use_cases.prepare_batch_use_case import BATCH_LIMIT, PrepareBatchUseCase
from studio.l2_use_cases.prepare_model_use_case import PrepareModelUseCase
from studio.l2_use_cases.run_image_use_case import RunImageResponse
from studio.l3_interface_adapters.api.audio_trim import trim_audio
from studio.l3_interface_adapters.api.music_stream import MusicStreamBuffer
from studio.l3_interface_adapters.api.openapi import openapi_document
from studio.l3_interface_adapters.api.prompt_builder import prepare_prompt
from studio.l3_interface_adapters.api.request_mapper import image_form, next_form, rewrite_form
from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
from studio.l3_interface_adapters.api.result_media import ORIGINS, ResultReads, reference_record, resolve_request
from studio.l3_interface_adapters.controllers.form_controller import FormController
from studio.l3_interface_adapters.controllers.video_controller import VideoController, run_video_mode, video_mode
from studio.l3_interface_adapters.controllers.video_media import carries_new_media, track_role
from studio.l3_interface_adapters.controllers.voice_controller import VoiceController
from studio.l3_interface_adapters.presenters.json_presenter import (
    image_document,
    lora_document,
    lora_skip_document,
    native_image_progress,
    operation_document,
    plan_document,
    progress_document,
    rewrite_document,
    studio_document,
)

COMMON_VIDEO_MODES = ("generate", "edit")


class JsonApi:
    def __init__(
        self,
        controller: FormController,
        video: VideoController | None = None,
        voice: VoiceController | None = None,
        *,
        music=None,
        operations: OperationGateway,
        completion: CompleteOperationUseCase,
        batches: PrepareBatchUseCase,
        settings: StudioSettingsGateway | None = None,
        inspect_storage=None,
        remove_assets=None,
        resource_admission: ResourceAdmission | None = None,
        memory_status: Callable[[], dict[str, object]] | None = None,
        mlx_status: Callable[[], dict[str, int] | None] | None = None,
        build: dict[str, object] | None = None,
        prepare: PrepareModelUseCase | None = None,
        readiness: ModelReadinessGateway | None = None,
        rewriters: Mapping[str, PromptRewriterGateway] | None = None,
    ) -> None:
        self._controller = controller
        self._video = video
        self._voice = voice
        self._music = music
        self._operations = operations
        self._completion = completion
        self._batches = batches
        self._resource_admission = resource_admission
        self._settings = settings
        self._inspect_storage = inspect_storage
        self._remove_assets = remove_assets
        self._memory_status = memory_status
        self._mlx_status = mlx_status
        self._build = build or {}
        self._prepare = prepare
        self._readiness = readiness
        self._rewriters = rewriters or {}
        # The stage of each running prepare, for its operation's progress.
        self._prepare_stages: dict[str, str] = {}
        self._music_streams: dict[str, MusicStreamBuffer] = {}

    def model_storage(self):
        if self._inspect_storage is None:
            return {"available": False, "models": [], "assets": [], "revision": ""}
        return {"available": True, **self._inspect_storage.execute()}

    def storage_plan(self, payload):
        if self._inspect_storage is None:
            raise InvalidJob("Model cleanup is unavailable in this Studio instance.")
        if set(payload) - {"models", "include_runtime"}:
            raise InvalidJob("Provide model IDs and the runtime option only.")
        return self._inspect_storage.execute(payload.get("models", []), payload.get("include_runtime", False))

    def remove_model_assets(self, payload):
        if self._remove_assets is None:
            raise InvalidJob("Model cleanup is unavailable in this Studio instance.")
        if set(payload) - {"models", "include_runtime", "revision"}:
            raise InvalidJob("Provide a reviewed model cleanup selection only.")
        remove_assets = self._remove_assets
        result = {}

        def remove():
            result.update(
                remove_assets.execute(
                    payload.get("models", []), payload.get("include_runtime", False), payload.get("revision")
                )
            )

        self._operations.exclusive(remove)
        return result

    def settings(self) -> dict[str, bool]:
        return {"require_memory_estimate": self._settings.require_memory_estimate() if self._settings else False}

    def update_settings(self, payload: Mapping[str, object]) -> dict[str, bool]:
        if set(payload) != {"require_memory_estimate"} or not isinstance(payload["require_memory_estimate"], bool):
            raise InvalidJob("Provide require_memory_estimate as true or false; no other settings are accepted.")
        if self._settings is None:
            raise InvalidJob("Studio settings are not configured.")
        self._settings.set_require_memory_estimate(payload["require_memory_estimate"])
        return self.settings()

    def trim_audio(self, payload: Mapping[str, Any]) -> tuple[bytes, float]:
        return trim_audio(payload)

    def image_form_run(self, form: Mapping[str, str]) -> tuple[RunImageResponse, dict[str, Any]]:
        operation_id = form.get("operation_id", "")
        if operation_id:
            index = form.get("index", "")
            if not index.isdigit():
                raise InvalidJob("index must be a whole number")
            operation = self._operations.resume(operation_id, int(index), form.get("client_id", ""))
        else:
            operation = self.reserve({**form, "kind": "image"}, source="ui")
            operation_id = operation["id"]
        try:
            self._prepare_resource(operation, form)
            response = self._controller.run(form)
            image = image_document(response)
            result = self._operations.append_image(operation_id, image)
            if response.next_run is None:
                self._operations.finish(operation_id, result)
            else:
                next_run = replace(
                    response.next_run, options={**response.next_run.options, "operation_id": operation_id}
                )
                response = replace(response, next_run=next_run)
                self._operations.pause(operation_id, next_run.index)
            return response, {**operation, "result_completed_at": image["completed_at"]}
        except Exception as error:
            self._operations.fail(operation_id, error)
            raise

    def image_run(self, payload: Mapping[str, object], mode: str) -> dict[str, Any]:
        return self.observe("image", {**payload, "mode": mode}, lambda: self._image_run(payload, mode))

    def video_run(self, payload: Mapping[str, object], mode: str) -> VideoResult:
        return self.observe("video", {**payload, "mode": mode}, lambda: self._video_run(payload, mode))

    def observe(
        self,
        kind: str,
        payload: Mapping[str, object],
        action: Callable,
        serialize: Callable | None = None,
        *,
        source: str = "api",
    ):
        operation = self.reserve({**payload, "kind": kind}, source=source)
        return self.complete(operation["id"], action, serialize, payload=payload)

    def _refuse_plaintext_engine(self, backend: str) -> None:
        """Refuse a private image run on a model whose engine reads its inputs from files."""
        try:
            capabilities = self._controller.capabilities(backend)
        except UnknownBackend:
            # The run itself reports a model that does not exist.
            return
        if not capabilities.private_operations:
            raise InvalidJob(
                f"{capabilities.name} does not take private operations. "
                "Its engine reads the prompt and the references from plaintext files. "
                "Send the request without X-Studio-Private-Key, or use another model."
            )

    def _refuse_undeclared_mode(self, backend: str, mode: str) -> None:
        """Refuse a mode beyond Generate and Edit on a runtime that does not declare it, in the
        words every mode the workspace does not offer is refused in."""
        if mode in COMMON_VIDEO_MODES:
            return
        try:
            modes = self._video_backend().capabilities(backend).modes
        except UnknownBackend:
            # The run itself reports a model that does not exist.
            return
        if mode not in (one.id for one in modes):
            raise InvalidJob("This mode is not offered for the selected workspace")

    def _refuse_private_media(self, backend: str, requests) -> None:
        """Refuse a private run that carries a reference clip, a listed audio reference or a
        source clip, on a runtime whose path for them has not passed the privacy review."""
        if not any(carries_new_media(request) for request in requests):
            return
        try:
            capabilities = self._video_backend().capabilities(backend)
        except UnknownBackend:
            # The run itself reports a model that does not exist.
            return
        if not capabilities.private_media_reviewed:
            raise InvalidJob(
                f"{capabilities.name} does not take reference clips, audio references or source clips "
                "in a private operation. Send the request without X-Studio-Private-Key, or leave them out."
            )

    def reserve(
        self, payload: Mapping[str, object], *, source: str = "api", owner: str = "", queued: bool = False
    ) -> dict[str, Any]:
        kind = payload.get("kind")
        if kind == "prepare":
            return self._reserve_prepare(payload, source=source, owner=owner, queued=queued)
        if kind not in ("image", "video", "rewrite", "voice", "music"):
            raise InvalidJob("kind must be image, video, voice, music, rewrite or prepare")
        workspace = payload.get("workspace") or (kind if kind in ("video", "voice", "music") else "image")
        if workspace not in ("image", "video", "voice", "music"):
            raise InvalidJob("workspace must be image, video, voice or music")
        if kind != "rewrite" and workspace != kind:
            raise InvalidJob("workspace must match the operation kind")
        mode = payload.get("mode") or (
            self._voice_backend().model_capabilities(payload.get("backend", "")).default_mode
            if kind == "voice"
            else "generate"
        )
        allowed_modes = ("generate", "clone", "design", "edit") if kind == "voice" else ("generate", "edit")
        if kind == "video":
            # A mode beyond Generate and Edit is offered only where the model's record
            # declares it, which is read once the model is known below. With no video model
            # configured, no record declares one.
            allowed_modes = (*COMMON_VIDEO_MODES, mode) if self._video is not None else COMMON_VIDEO_MODES
        if kind == "music":
            music_capabilities = self._music_backend().model_capabilities(payload.get("backend", ""))
            allowed_modes = (
                (*music_capabilities.modes, "retake") if music_capabilities.retake else music_capabilities.modes
            )
        if mode not in allowed_modes:
            raise InvalidJob("This mode is not offered for the selected workspace")
        if (
            kind == "voice"
            and "backend" in payload
            and (not isinstance(payload["backend"], str) or not payload["backend"])
        ):
            raise InvalidJob("backend must be a nonempty Voice model id")
        if workspace == "music":
            if kind != "music":
                raise InvalidJob("Music does not offer prompt rewriting.")
            music = self._music_backend()
            if "items" in payload:
                for item in self._batches.execute(payload):
                    music.validate(item)
            else:
                music.validate(payload)
        document = self.studio().get(workspace)
        backend = payload.get("backend") or (document["active"] if document else "")
        model = next((one["name"] for one in document["backends"] if one["id"] == backend), "") if document else ""
        if kind == "video":
            self._refuse_undeclared_mode(str(backend), str(mode))
        if self._readiness is not None:
            # Refused here, before a queue slot is taken, and again where the run claims
            # the model, because the files can go while a request waits.
            require_ready(self._readiness, str(backend))
        if owner and kind == "image":
            self._refuse_plaintext_engine(str(backend))
        batch_metadata = {}
        batch_items = None
        if "items" in payload:
            batch_items = self._batches.execute({**payload, "backend": backend})
            batch_metadata["batch_total"] = len(batch_items)
        if kind == "video":
            # The mode is settled here, so a request that leaves it out but sends an edit's
            # adapter or clip is refused now, not dropped by a Generate later.
            for request in batch_items or [payload]:
                run_video_mode(request)
                self._refuse_undeclared_mode(str(backend), str(request.get("mode") or mode))
            if owner:
                self._refuse_private_media(str(backend), batch_items or [payload])
        if self._resource_admission is not None and kind != "rewrite":
            if not queued and self._operations.busy():
                raise BackendBusy("The studio is busy. Read its state or cancel the active operation.")
            resource_payload = {
                **payload,
                "kind": kind,
                "workspace": workspace,
                "backend": backend,
                "mode": mode,
            }
            if batch_items is not None:
                resource_payload["items"] = batch_items
            self._validate_resource_requests(str(kind), resource_payload)
            # A queued request checks its headroom when its turn comes. A request this machine
            # can never hold is refused now, before it takes a slot.
            if queued:
                self._resource_admission.refuse_never_fits(resource_payload)
            else:
                self._resource_admission(resource_payload)
            coverage = self._resource_admission.coverage(resource_payload)
            if coverage is not None:
                batch_metadata["memory_check"] = coverage
        excluded = {
            "references",
            "reference",
            "pictures",
            "clip",
            "source",
            "audio",
            "reference_audio",
            "reference_token",
            "items",
            ORIGINS,
        }
        settings = {key: value for key, value in payload.items() if key not in excluded}
        # A queued request holds its media until its turn. The gateway counts that against
        # one budget, so a hundred pushed clips cannot sit in memory waiting. A studio with
        # no queue never holds one, so it pays for no measurement.
        held = len(json.dumps(payload).encode()) if queued and self._operations.queueing() else 0
        document = operation_document(
            self._operations.begin(
                {
                    **batch_metadata,
                    "payload_bytes": held,
                    "kind": kind,
                    "source": source,
                    "workspace": workspace,
                    "mode": mode,
                    "backend": backend,
                    "model": model,
                    "prompt": "" if owner else payload.get("prompt", payload.get("text", "")),
                    "width": payload.get("width"),
                    "height": payload.get("height"),
                    "num_frames": payload.get("num_frames"),
                    "frame_rate": payload.get("frame_rate"),
                    "settings": {} if owner else settings,
                    "client_id": payload.get("client_id", ""),
                    "library_id": "" if owner else payload.get("library_id", ""),
                    "owner": owner_digest(owner),
                    **self._reference_metadata(kind, payload, owner),
                },
                private_key=owner,
                queued=queued,
            )
        )
        position = self._operations.queue_position(document["id"])
        if position is not None:
            document["queue_position"] = position
        if kind == "music" and "items" not in payload:
            self._music_streams[document["id"]] = MusicStreamBuffer()
        return document

    def _admit(self, operation: Mapping[str, Any], payload: Mapping[str, object]) -> None:
        """Check a queued request when its turn comes, not when it was pushed, so a
        request that waited for memory can use the memory that is free now."""
        if self._resource_admission is None or operation["kind"] in ("rewrite", "prepare"):
            return
        resource_payload = {
            **payload,
            "kind": operation["kind"],
            "workspace": operation["workspace"],
            "backend": operation["backend"],
            "mode": operation["mode"],
        }
        if "items" in payload:
            resource_payload["items"] = self._batches.execute(
                {**payload, "kind": operation["kind"], "backend": operation["backend"]}
            )
        self._validate_resource_requests(operation["kind"], resource_payload)
        self._resource_admission(resource_payload)

    def _prepare_resource(self, operation: Mapping[str, Any], payload: Mapping[str, object]) -> None:
        if self._resource_admission is None or operation["kind"] in ("rewrite", "prepare"):
            return
        if self._operations.get(operation["id"])["status"] == "stopping":
            raise Cancelled("The operation was cancelled before it started.")
        resource_payload = {
            **payload,
            "kind": operation["kind"],
            "workspace": operation["workspace"],
            "backend": operation["backend"],
            "mode": operation["mode"],
        }
        token = payload.get("reference_token")
        if operation["kind"] == "image" and isinstance(token, str) and token:
            references = self._controller.continuation_references(token)
            mode = self._controller.capabilities(operation["backend"]).mode(operation["mode"])
            if references and payload.get("each_reference") and mode.each_reference and not payload.get("mask"):
                index = int(str(payload.get("index") or "1"))
                references = [references[(index - 1) % len(references)]]
            resource_payload["references"] = references
        if "items" in payload:
            resource_payload["items"] = self._batches.execute(
                {**payload, "kind": operation["kind"], "backend": operation["backend"]}
            )
        if operation["kind"] == "video" and self._video is not None:
            resource_payload = self._recheck_decoded(resource_payload)
        self._resource_admission.prepare(
            resource_payload,
            should_stop=lambda: self._operations.get(operation["id"])["status"] == "stopping",
        )

    def _recheck_decoded(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Check a video run again on what its model decodes of the media, in memory: the request
        names no clip's size or length, so the check before held it at the most it can be. A
        batch's items are each read the same way."""
        assert self._resource_admission is not None and self._video is not None
        items = payload.get("items")
        if isinstance(items, list):
            decoded = self._decoded_items(payload, items)
        else:
            decoded = {**self._video.media_facts(payload)}
        if decoded != payload:
            self._resource_admission.check(decoded)
        return decoded

    def _decoded_items(self, payload: Mapping[str, Any], items: list) -> dict[str, Any]:
        """A batch with each item read as one run: the shared fields and the item together, as
        admission prices them. A shared field the reading dropped, a fact the request claimed,
        leaves the shared part too, so it cannot return under an item."""
        assert self._video is not None
        shared = {key: value for key, value in payload.items() if key != "items"}
        decoded = [
            {**self._video.media_facts({**shared, **item})} if isinstance(item, Mapping) else item for item in items
        ]
        runs = [item for item in decoded if isinstance(item, Mapping)]
        kept = {key: value for key, value in shared.items() if all(key in item for item in runs)}
        return {**kept, "items": decoded}

    def _forget_media_facts(self, operation_id: str, payload: Mapping[str, object] | None) -> None:
        """Drop what the memory check read of a video operation's media, once it ends: a run that
        never came, a refusal or a cancel included, so no fact of a private clip waits behind it."""
        if payload is None or self._video is None or self._resource_admission is None:
            return
        operation = self._operations.get(operation_id)
        if operation["kind"] != "video":
            return
        self._video.forget_media_facts({"backend": operation["backend"]})

    def _validate_resource_requests(self, kind: str, payload: Mapping[str, object]) -> None:
        requests = payload.get("items")
        if not isinstance(requests, list):
            requests = [payload]
        for request in requests:
            if not isinstance(request, Mapping):
                raise InvalidJob("Each entry in items must be an object.")
            mode = str(request.get("mode") or payload.get("mode") or "generate")
            if kind == "image":
                request = self._prompt_payload(request, mode)
                form = {key: value for key, value in request.items() if isinstance(key, str) and isinstance(value, str)}
                if len(form) == len(request):
                    self._controller.plan(form)
                else:
                    self._controller.plan(image_form(request, mode))
            elif kind == "video":
                self._video_backend().plan({**request, "mode": mode})
            elif kind == "voice":
                voice_request = {**request, "mode": mode, "backend": payload["backend"]}
                if voice_request.get("seed") in (None, ""):
                    voice_request["seed"] = 0
                self._voice_backend().validate(voice_request)

    def complete(
        self,
        operation_id: str,
        action: Callable,
        serialize: Callable | None = None,
        observed: dict | None = None,
        payload: Mapping[str, object] | None = None,
    ):
        def adapted_action():
            try:
                if payload is not None:
                    self._prepare_resource(self._operations.get(operation_id), payload)
                result = action()
            except ModelOutOfDate as error:
                # The files are there, so only the engine could tell. Until a prepare
                # builds them again, the model reads as missing and the page prepares it on
                # the next run. The engine knows only its display name, so the id comes from here.
                backend = self._operations.get(operation_id)["backend"]
                error.backend_id = error.backend_id or backend
                if self._readiness is not None:
                    self._readiness.mark_unprepared(backend)
                raise
            finally:
                self._forget_media_facts(operation_id, payload)
            return OperationOutput(result, serialize(result) if serialize else result)

        completed = self._completion.execute(operation_id, adapted_action)
        if observed is not None:
            observed["finished_at"] = completed.finished_at
        return completed.value

    @staticmethod
    def _reserved_body(operation: Mapping[str, Any], payload: Mapping[str, object]) -> dict[str, Any]:
        """The job as it was reserved.

        A request that named no model runs the model the studio chose when it accepted
        the request, not the one another operation switched to while this one waited.
        A prompt rewrite has no model of its own, so it keeps the body it was sent.
        """
        body = {key: value for key, value in payload.items() if key not in ("kind", "workspace")}
        if operation["kind"] != "rewrite" and operation["backend"]:
            body["backend"] = operation["backend"]
        return body

    def abandon_operation(self, operation_id: str, error: Exception) -> None:
        """End an accepted operation whose worker thread could not start.

        The reservation is recorded before the thread exists, so a dispatch failure has
        no worker to finish the operation. Leaving it running would keep the one slot
        taken for the life of the process.
        """
        self._operations.abandon(operation_id, error)

    def execute_operation(self, operation: dict[str, Any], payload: Mapping[str, object]):
        mode = operation["mode"]
        kind = operation["kind"]
        body = self._reserved_body(operation, payload)
        stream = self._music_streams.get(operation["id"]) if kind == "music" else None
        try:
            self._operations.wait_for_turn(operation["id"])
            if self._operations.get(operation["id"]).get("pending_admission"):
                try:
                    self._admit(operation, payload)
                except Exception as error:
                    self._operations.fail(operation["id"], error)
                    raise
            result = self._execute_reserved(operation, payload, body, mode, kind)
        except BaseException as error:
            if stream is not None:
                stream.finish("cancelled" if isinstance(error, Cancelled) else "failed", str(error))
            raise
        if stream is not None:
            stream.finish("succeeded")
        return result

    def _execute_reserved(self, operation, payload, body, mode, kind):
        def action():
            if self._operations.get(operation["id"])["status"] == "stopping":
                raise Cancelled("The operation was cancelled before it started.")
            if "items" in body:
                return self._batch(operation, body)
            if kind == "music":
                music = self._music_backend()
                selected = body.get("backend", music.active_id())
                stream = self._music_streams.setdefault(operation["id"], MusicStreamBuffer())
                music.switch({"backend": selected})
                return music.run({**body, "backend": selected}, on_audio=stream.audio)
            if kind == "voice":
                voice = self._voice_backend()
                selected = body.get("backend", voice.active_id())
                voice.switch({"backend": selected})
                return voice.run({**body, "backend": selected})
            if kind == "image":
                return self._image_run(body, mode)
            if kind == "video":
                return self._video_run(body, mode, select=operation["source"] != "ui")
            if kind == "prepare":
                return self._run_prepare(operation["id"], str(body["backend"]))
            return rewrite_document(self._controller.rewrite(rewrite_form(body, operation["workspace"])))

        return self.complete(operation["id"], action, observed=operation, payload=payload)

    def operation(self, operation_id: str, viewer: str = "") -> dict[str, Any]:
        return self._operation_document(self._readable(operation_id, viewer), viewer)

    def _reference_metadata(self, kind, request: Mapping[str, Any], owner: str) -> dict[str, Any]:
        """The record of the media a video run reads, under `references`, or nothing. A private
        operation keeps none: not its media, not a digest of them. A batch keeps one per item."""
        if kind != "video" or owner or "items" in request:
            return {}
        record = reference_record(request, self._audio_role(request))
        return {"references": record} if record else {}

    def _audio_role(self, request: Mapping[str, Any]) -> str:
        """The role the run gives its audio track: the one it names, or its mode's default."""
        audio = request.get("audio")
        if not isinstance(audio, Mapping):
            return ""
        try:
            capabilities = self._video_backend().capabilities(str(request.get("backend") or ""))
            return track_role(audio, capabilities.mode(video_mode(request)))
        except StudioError:
            return ""

    def _readable(self, operation_id: str, viewer: str) -> dict[str, Any]:
        """A private record answers only its owner. Anyone else gets the answer for an
        operation that does not exist, so the record's existence does not leak."""
        record = self._operations.get(operation_id)
        if not visible(record, viewer):
            raise OperationMissing("The operation expired or does not exist.")
        return record

    def _operation_document(self, operation: dict[str, Any], viewer: str) -> dict[str, Any]:
        operation = operation_document(operation)
        position = self._operations.queue_position(operation["id"])
        if position is not None:
            operation["queue_position"] = position
        if operation["kind"] == "prepare":
            running = operation["status"] in ("running", "stopping")
            stage = self._prepare_stages.get(operation["id"], "starting") if running else operation["status"]
            operation["progress"] = {"running": running, "stage": stage, "step": 0, "total": 0}
        elif operation["status"] in ("running", "stopping"):
            operation["progress"] = (
                self.rewrite_state(viewer, operation["id"])
                if operation["kind"] == "rewrite"
                else self.progress(viewer, operation["id"])
            )
        else:
            operation["progress"] = {"running": False, "stage": operation["status"], "step": 0, "total": 0}
        # Music alternates token counts and stage-local steps. Scaling either by
        # the batch size invents a total and can put the step past the end.
        if operation.get("batch_total") and operation["kind"] != "music":
            progress = operation["progress"]
            total = progress.get("total") or 1
            index = operation.get("batch_index", 1)
            completed = operation.get("batch_completed", 0)
            step = max(completed * total, (index - 1) * total + (progress.get("step") or 0))
            operation["progress"] = {**progress, "step": step, "total": operation["batch_total"] * total}
        elif operation["source"] == "ui" and operation["kind"] == "image":
            operation["progress"] = native_image_progress(operation["progress"])
        return operation

    def _reserve_prepare(self, payload: Mapping[str, object], *, source: str, owner: str, queued: bool):
        """A prepare is an operation like a run: it takes the one slot, waits in the queue,
        reports its stage and stops through the same cancel. It carries no words of the
        caller, so it has nothing to keep private, and it takes no private key."""
        if self._prepare is None:
            raise InvalidJob("This studio prepares no models.")
        if owner:
            raise InvalidJob("A prepare takes no X-Studio-Private-Key. Send it without the header.")
        studio = self.studio()
        # A 409 names only the model to prepare, so a prepare that names no workspace looks
        # for the one that offers it.
        workspace = payload.get("workspace") or _workspace_offering(studio, payload.get("backend")) or "image"
        document = studio.get(workspace) if workspace in WORKSPACES else None
        if document is None:
            raise InvalidJob("workspace must be image, video, voice or music, and offered by this studio")
        backend = payload.get("backend") or document["active"]
        names = {one["id"]: one["name"] for one in document["backends"]}
        if backend not in names:
            raise InvalidJob(f"The {workspace} workspace offers no model called {backend!r}.")
        record = self._operations.begin(
            {
                "payload_bytes": 0,
                "kind": "prepare",
                "source": source,
                "workspace": workspace,
                "mode": "prepare",
                "backend": backend,
                "model": names[backend],
                "prompt": "",
                "width": None,
                "height": None,
                "num_frames": None,
                "frame_rate": None,
                "settings": {},
                "client_id": payload.get("client_id", ""),
                "library_id": "",
                "owner": "",
            },
            queued=queued,
        )
        reserved = operation_document(record)
        position = self._operations.queue_position(reserved["id"])
        if position is not None:
            reserved["queue_position"] = position
        return reserved

    def _run_prepare(self, operation_id: str, backend_id: str) -> dict[str, Any]:
        assert self._prepare is not None  # a prepare is reserved only when one is wired

        def on_stage(stage: str) -> None:
            self._prepare_stages[operation_id] = stage

        try:
            readiness = self._prepare.execute(backend_id, on_stage, self.cancellation_requested)
        finally:
            self._prepare_stages.pop(operation_id, None)
        return {"backend": backend_id, "state": readiness.state, "bytes": readiness.bytes_on_disk}

    def models(self) -> dict[str, Any]:
        """Each offered model and whether its files are prepared, read without loading one.

        A model whose prepare is queued or running reads as preparing, with that
        operation's id, so a page that reloads finds the download it started.
        """
        preparing = {
            one["backend"]: one["id"]
            for one in self._operations.recent()
            if one["kind"] == "prepare" and one["status"] in ("queued", "running", "stopping")
        }
        studio = self.studio()
        models = []
        for workspace in ("image", "video", "voice", "music"):
            document = studio.get(workspace)
            for backend in document["backends"] if document else ():
                models.append(self._model_entry(workspace, backend, preparing.get(backend["id"])))
        return {"models": models}

    def _model_entry(self, workspace: str, backend: Mapping[str, Any], operation_id: str | None) -> dict[str, Any]:
        entry: dict[str, Any] = {"id": backend["id"], "workspace": workspace, "name": backend["name"]}
        rewriter = self._rewriters.get(backend["id"])
        if rewriter is not None and rewriter.modes():
            entry["rewrite_modes"] = list(rewriter.modes())
        if self._readiness is None:
            return {**entry, "state": READY, "bytes": 0, "missing": []}
        readiness = self._readiness.readiness(backend["id"])
        entry.update(state=readiness.state, bytes=readiness.bytes_on_disk, missing=list(readiness.missing))
        if readiness.setup and not readiness.ready:
            entry["setup"] = readiness.setup
        if operation_id is not None:
            entry.update(state=PREPARING, operation=operation_id)
        return entry

    def resolve_sources(self, payload: Mapping[str, object], viewer: str = "") -> dict[str, Any]:
        """The run body with each medium that names an earlier result replaced by that
        result's bytes, for the request and for each batch item. The input is left as it was.
        A source, a listed reference, a picture, a keyframe and the audio track can each name one.

        A result is read as `operation_result` reads it for this caller: a private result
        answers only the key that owns it, and anyone else, like an expired or unknown id,
        gets the answer for an operation that does not exist. A private result is decrypted
        in memory, here, while the caller's key is at hand; the studio never keeps the key.

        Only a video body is read, and a batch only within the batch limit: each read holds a
        whole clip, so a body that reserve will refuse reads none. The body and its items share
        one set of reads, so a result that sixteen items name is read once and held once. Each
        item keeps its own byte budget, as on main.
        """
        if payload.get("kind", "video") != "video":
            # A page route runs any body as a video, so even a body that names no video kind
            # loses the origins only the resolver may write.
            return _without_origins(payload)
        reads = self._result_reads(viewer)
        resolved = resolve_request(payload, reads)
        items = payload.get("items")
        if isinstance(items, list) and len(items) <= BATCH_LIMIT:
            resolved["items"] = [
                _with_item_source(item, resolved, reads) if isinstance(item, Mapping) else item for item in items
            ]
        elif isinstance(items, list):
            resolved["items"] = [_without_origins(item) if isinstance(item, Mapping) else item for item in items]
        return resolved

    def _result_reads(self, viewer: str) -> ResultReads:
        def read(operation_id: str, item: int | None):
            if item is None:
                return self.operation_result(operation_id, viewer)
            return self.item_result(operation_id, item, viewer)

        return ResultReads(read)

    def operation_result(self, operation_id: str, viewer: str = ""):
        self._readable(operation_id, viewer)
        return self._operations.result(operation_id, private_key=viewer)

    def operation_plan(self, operation_id: str, viewer: str = "") -> dict[str, Any]:
        result = self.operation_result(operation_id, viewer)
        if not isinstance(result, MusicResult):
            raise InvalidJob("This operation has no Music plan.")
        plan = (result.metadata or {}).get("plan")
        if isinstance(plan, Mapping):
            return json.loads(json.dumps(plan))
        return {
            "plan_version": 1,
            "kind": "music",
            "mode": (result.metadata or {}).get("mode", "generate"),
            "seed": result.seed,
            "score": result.score,
            "seconds": result.seconds,
        }

    def music_flac(self, operation_id: str, viewer: str = "") -> bytes:
        result = self.operation_result(operation_id, viewer)
        if not isinstance(result, MusicResult) or not result.wav:
            raise InvalidJob("This operation has no Music audio to export.")
        try:
            samples, rate = soundfile.read(io.BytesIO(result.wav), dtype="float32", always_2d=True)
            output = io.BytesIO()
            soundfile.write(output, samples, rate, format="FLAC", subtype="PCM_24")
        except (RuntimeError, soundfile.LibsndfileError) as error:
            raise InvalidJob("The Music audio could not be encoded as FLAC.", "music.flac") from error
        return output.getvalue()

    def music_stream(self, operation_id: str, viewer: str = "", after: int = 0):
        record = self._readable(operation_id, viewer)
        stream = self._music_streams.get(operation_id)
        if stream is not None:
            return stream.lines(after)

        def immediate():
            yield {"type": "end", "status": record.get("status", ""), "error": ""}

        return immediate()

    def music_examples(self, query: Mapping[str, object]) -> dict[str, Any]:
        allowed = {"language", "family", "style", "query", "source"}
        unknown = sorted(set(query) - allowed)
        if unknown:
            raise InvalidJob(f"Unknown example filter: {unknown[0]}", "music.examples.filter")
        filters = {}
        for key, value in query.items():
            if isinstance(value, list):
                value = value[0] if value else ""
            if not isinstance(value, str) or len(value) > 200:
                raise InvalidJob(f"{key} must be text up to 200 characters", "music.examples.filter")
            filters[key] = value
        return examples_library(**filters)

    def score_transform(self, payload: Mapping[str, object]) -> dict[str, str]:
        allowed = {"abc", "score_semitones", "score_octaves"}
        if set(payload) - allowed:
            raise InvalidJob("Provide abc, score_semitones and score_octaves only.", "music.score_fields")
        abc = payload.get("abc")
        if not isinstance(abc, str) or not abc.strip() or len(abc) > 100000:
            raise InvalidJob("abc must contain 1 to 100000 characters", "music.score_length")
        semitones = payload.get("score_semitones", 0)
        octaves = payload.get("score_octaves", 0)
        if isinstance(semitones, bool) or not isinstance(semitones, int) or not -12 <= semitones <= 12:
            raise InvalidJob(
                "score_semitones must be a whole number from -12 to 12", "music.score_shift", field="score_semitones"
            )
        if isinstance(octaves, bool) or not isinstance(octaves, int) or not -2 <= octaves <= 2:
            raise InvalidJob(
                "score_octaves must be a whole number from -2 to 2", "music.score_shift", field="score_octaves"
            )
        return {"abc": transform_score(abc, semitones, octaves)}

    def score_mashup(self, payload: Mapping[str, object]) -> dict[str, str]:
        if set(payload) != {"melody_abc", "accompaniment_abc"}:
            raise InvalidJob("Provide melody_abc and accompaniment_abc.", "music.mashup_fields")
        melody, accompaniment = payload.get("melody_abc"), payload.get("accompaniment_abc")
        if not isinstance(melody, str) or not isinstance(accompaniment, str):
            raise InvalidJob("melody_abc and accompaniment_abc must be text.", "music.mashup_fields")
        try:
            result = mashup_scores(melody, accompaniment)
        except ValueError as error:
            raise InvalidJob(str(error), "music.mashup") from error
        return {"abc": result}

    def delete_operation(self, operation_id: str, viewer: str = "") -> None:
        if not self._readable(operation_id, viewer).get("owner"):
            raise InvalidJob("Only private operations support deletion.")
        self._operations.delete(operation_id)
        self._music_streams.pop(operation_id, None)

    def state(self, viewer: str = "") -> dict[str, Any]:
        """`busy` stays true while a private operation that this viewer cannot see runs."""
        recent = [one for one in self._operations.recent() if visible(one, viewer)]
        operations = [self._operation_document(one, viewer) for one in recent]
        active = next((one for one in operations if one["status"] in ("running", "stopping")), None)
        return {
            "active": active,
            "busy": self._operations.busy(),
            "operations": operations,
            "queue": self._operations.pressure(),
            "studio": self.studio(),
        }

    def cancel_operation(self, operation_id: str, viewer: str = "") -> None:
        self._readable(operation_id, viewer)
        self._stop(operation_id)

    def cancel_hidden(self) -> None:
        """Stop the run that the page cannot see. One GPU serves every caller, so the
        person at the page can still free it. The answer names nothing about the run."""
        active = self._operations.active()
        try:
            if active is None or visible(active, ""):
                raise BackendBusy
            self._stop(active["id"])
        except BackendBusy:
            # A run that ends between the read and the stop gets the same answer, so the
            # timing of the answer tells the caller nothing more.
            raise BackendBusy("No hidden operation is running.") from None

    def _stop(self, operation_id: str) -> None:
        operation = self._operations.stopping(operation_id)
        if operation["kind"] == "image" and operation["status"] == "stopping":
            self._controller.watch_cancel(
                operation_id,
                lambda: self._operations.cancelling(operation_id),
                lambda release: self._operations.escalate(operation_id, release),
            )

    def cancellation_requested(self) -> bool:
        active = self._operations.active()
        return active is not None and active["status"] == "stopping"

    def switch_backend(self, payload: Mapping[str, object], workspace: str) -> None:
        backend = payload.get("backend")
        if not isinstance(backend, str):
            raise InvalidJob("backend must be a model id")
        controller = self._workspace_controller(workspace)
        self._operations.exclusive(lambda: controller.switch({"backend": backend}))

    def release_model(self) -> None:
        """The explicit release frees every model, whatever the memory policy is."""
        self._operations.exclusive(lambda: self._controller.release_model(explicit=True))

    def leave_workspace(self) -> None:
        """A workspace switch frees the loaded models only under an immediate policy."""
        self._operations.exclusive(self._controller.release_model)

    def rewrite_state(self, viewer: str | None = None, operation_id: str | None = None) -> dict[str, Any]:
        return asdict(
            self._controller.rewrite_state() if viewer is None else self.rewrite_snapshot(viewer, operation_id)
        )

    def rewrite_snapshot(self, viewer: str = "", operation_id: str | None = None) -> RewriteProgress:
        return self._shared_snapshot(self._controller.rewrite_state, RewriteProgress(), viewer, operation_id)

    def progress_snapshot(self, viewer: str = "", operation_id: str | None = None) -> RunProgress:
        return self._shared_snapshot(self._controller.progress, RunProgress(), viewer, operation_id)

    def _shared_snapshot(self, read, idle, viewer: str, operation_id: str | None):
        # Do not hold the operation lock while a controller takes its progress lock.
        # Bind both sides of the read to one reservation, so another run cannot leak.
        active = self._operations.active()
        if active is None or (operation_id is not None and active["id"] != operation_id):
            return idle
        if not visible(active, viewer):
            raise OperationMissing("The operation expired or does not exist.")
        snapshot = read()
        current = self._operations.active()
        return snapshot if current is not None and current["id"] == active["id"] else idle

    def workspaces(self) -> dict[str, bool]:
        """Which optional workspaces this studio offers.

        The page draws its workspace tabs from this on the first paint, so a tab
        never appears after the layout has settled. It is the same source as the
        `voice` and `music` blocks of `studio()`.
        """
        return {"voice": self._voice is not None, "music": self._music is not None}

    def studio(self) -> dict[str, Any]:
        document = studio_document(self._controller.page())
        document["private_operations"] = True
        document["build"] = self._build
        document["settings"] = self.settings()
        if self._memory_status is not None:
            document["memory"] = self._memory_status()
            mlx = self._mlx_status() if self._mlx_status is not None else None
            if mlx is not None:
                document["memory"]["mlx"] = mlx
        if self._voice is not None:
            document["voice"] = {
                "active": self._voice.active_id(),
                "backends": self._voice.backends(),
                "capabilities": self.voice_capabilities(),
            }
        if self._music is not None:
            document["music"] = {
                "active": self._music.active_id(),
                "backends": self._music.backends(),
                "capabilities": self._music.capabilities(),
            }
        return document

    def backend_capabilities(self, workspace, backend_id):
        controller = self._workspace_controller(workspace)
        try:
            capabilities = (
                controller.model_capabilities(backend_id)
                if workspace in ("voice", "music")
                else controller.capabilities(backend_id)
            )
            return asdict(capabilities)
        except UnknownBackend as error:
            raise OperationMissing(str(error)) from None

    def _workspace_controller(self, workspace):
        if workspace == "music":
            return self._music_backend()
        if workspace == "voice":
            return self._voice_backend()
        return self._controller if workspace == "image" else self._video_backend()

    def music_capabilities(self):
        return self._music_backend().capabilities()

    def _music_backend(self):
        if self._music is None:
            raise StudioError("Music generation is not configured.")
        return self._music

    def voice_capabilities(self):
        return self._voice_backend().capabilities()

    def _voice_backend(self):
        if self._voice is None:
            raise StudioError("Voice generation is not configured.")
        return self._voice

    def item_result(self, operation_id, index, viewer: str = ""):
        if isinstance(index, str):
            if not index.isdecimal():
                raise InvalidJob("The batch item index must be a positive integer.")
            index = int(index)
        self._readable(operation_id, viewer)
        return self._operations.item_result(operation_id, index, private_key=viewer)

    def _batch(self, operation, body):
        items = self._batches.execute({**body, "kind": operation["kind"], "backend": operation["backend"]})
        effective_items = items
        operation_id = operation["id"]
        manifest = {"items": [], "completed": 0, "batch_total": len(items)}
        self._operations.retain(operation_id, manifest)

        def started(index, total):
            self._operations.batch_started(operation_id, index, total)

        def completed(index, result):
            nonlocal manifest
            item = items[index - 1]
            metadata = {
                "index": index,
                "kind": operation["kind"],
                "status": "succeeded",
                "result_url": f"/api/v1/operations/{operation_id}/items/{index}/result",
                "prompt": effective_items[index - 1].get("prompt", item.get("text", "")),
                "settings": {
                    key: value
                    for key, value in item.items()
                    if key
                    not in (
                        "references",
                        "reference",
                        "pictures",
                        "audio",
                        "reference_audio",
                        "clip",
                        "source",
                        ORIGINS,
                    )
                },
                "completed_at": time.time(),
                **self._reference_metadata(operation["kind"], item, ""),
            }
            if operation.get("private"):
                del metadata["prompt"], metadata["settings"]
                metadata.pop("references", None)
            if isinstance(result, VideoResult):
                metadata.update(
                    width=result.width,
                    height=result.height,
                    num_frames=result.num_frames,
                    frame_rate=result.frame_rate,
                    duration=round(result.seconds, 4),
                    seed=result.seed,
                    stub=result.stub,
                    loras=lora_document(result.loras),
                    lora_skips=lora_skip_document(result.lora_skips),
                )
            if isinstance(result, MusicResult):
                metadata.update(
                    seconds=result.seconds, sample_rate=result.sample_rate, seed=result.seed, stub=result.stub
                )
            if isinstance(result, SpeechResult):
                metadata.update(seconds=result.seconds, sample_rate=result.sample_rate, seed=result.seed)
                if not operation.get("private"):
                    metadata["prompt"] = result.text or metadata["prompt"]
            manifest = self._operations.batch_completed(operation_id, result, metadata)

        if operation["kind"] == "video":
            self._select_requested_backend("video", body)
            effective_items = [
                self._prompt_payload(item, str(item.get("mode") or "generate"), video=True) for item in items
            ]
            self._video_backend().run_batch(
                [{**item, "request_id": operation_id} for item in effective_items],
                completed,
                started,
                self.cancellation_requested,
            )
        elif operation["kind"] == "music":
            music = self._music_backend()
            music.switch({"backend": operation["backend"]})
            music.run_batch(items, completed, started, self.cancellation_requested)
        elif operation["kind"] == "voice":
            voice = self._voice_backend()
            voice.switch({"backend": operation["backend"]})
            voice.run_batch(items, completed, started, self.cancellation_requested)
        else:
            self._select_requested_backend("image", {"backend": operation["backend"]})
            effective_items = [self._prompt_payload(item, str(item.get("mode") or "generate")) for item in items]
            forms = [image_form(item, str(item.get("mode") or "generate")) for item in effective_items]
            self._controller.run_batch(
                forms,
                lambda index, response: completed(index, {"images": [image_document(response)]}),
                started,
                self.cancellation_requested,
            )
        return manifest

    @staticmethod
    def openapi() -> dict[str, Any]:
        return openapi_document()

    def _prompt_payload(self, payload: Mapping[str, object], mode: str, *, video: bool = False) -> dict[str, Any]:
        if not any(key in payload for key in ("looks", "template", "per_reference_prompts")):
            return dict(payload)
        backend_id = str(payload.get("backend") or "")
        if video:
            capabilities = self._video_backend().capabilities(backend_id)
            specification = asdict(capabilities.mode(mode))
            specification["templates"] = asdict(capabilities)["templates"] if mode == "generate" else []
        else:
            backend_id = backend_id or self._controller.page().active.backend_id
            specification = asdict(self._controller.capabilities(backend_id).mode(mode))
        return prepare_prompt(payload, specification, video=video)

    def _image_run(self, payload: Mapping[str, object], mode: str) -> dict[str, Any]:
        self._select_requested_backend("image", payload)
        body = self._prompt_payload(payload, mode)
        rows = body.pop("per_reference_prompts", [])
        response = self._controller.run(image_form(body, mode))
        images = [image_document(response)]
        operation = self._operations.active()
        assert operation is not None
        self._operations.retain(operation["id"], {"images": images.copy()})
        while response.next_run is not None:
            if len(images) >= BATCH_LIMIT:
                raise InvalidJob(f"A batch may hold at most {BATCH_LIMIT} images.")
            form = next_form(response.next_run)
            if rows:
                form["prompt"] = rows[(response.next_run.index - 1) % len(rows)]
            response = self._controller.run(form)
            images.append(image_document(response))
            self._operations.retain(operation["id"], {"images": images.copy()})
        return {"images": images}

    def image_plan(self, payload: Mapping[str, object]) -> dict[str, Any]:
        """What the run of this body would do, on the backend it names or the active one.

        It switches nothing and takes no lock, so it answers while a run holds the engine, and it
        records no operation. The body names its mode, because one route serves both. The Looks
        go through the run's own prompt step, because an avoid part fills the negative, and a
        negative can double the passes. The step checks the per-reference instructions as well.
        """
        mode = str(payload.get("mode") or "generate")
        sizes = payload.get("reference_sizes")
        # The prompt step counts one instruction for each picture. Sizes sent in place of the
        # pictures count as the pictures there, and only there.
        stand_in = isinstance(sizes, list) and "references" not in payload
        body = self._plan_payload({**payload, "references": sizes} if stand_in else payload, mode, "image")
        if stand_in:
            del body["references"]
        body.pop("per_reference_prompts", None)
        document = self._plan_document(self._controller.plan(image_form(body, mode)))
        # A run over the JSON API stops at this many images, so a plan refuses more.
        if document["count"] > BATCH_LIMIT:
            raise InvalidJob(f"A batch may hold at most {BATCH_LIMIT} images.")
        return document

    def video_plan(self, payload: Mapping[str, object]) -> dict[str, Any]:
        """What the run of this body would do, on the video model it names or the active one.
        Like an image plan, it switches nothing and records no operation."""
        mode = video_mode(payload)
        # A plan refuses a mode the model does not declare, as its run would.
        self._refuse_undeclared_mode(str(payload.get("backend") or ""), mode)
        return self._plan_document(self._video_backend().plan(self._plan_payload(payload, mode, "video")))

    def voice_plan(self, payload: Mapping[str, object]) -> dict[str, Any]:
        """What the voice run of this body would do. Like an image plan, it switches nothing
        and records no operation."""
        return self._audio_plan(self._voice_backend(), payload, "voice")

    def music_plan(self, payload: Mapping[str, object]) -> dict[str, Any]:
        """What the music run of this body would do. Like an image plan, it switches nothing
        and records no operation."""
        return self._audio_plan(self._music_backend(), payload, "music")

    def _audio_plan(self, controller, payload: Mapping[str, object], workspace: str) -> dict[str, Any]:
        try:
            return self._plan_document(controller.plan(payload))
        except UnknownBackend as error:
            raise InvalidJob(f"No {workspace} model is offered as {payload.get('backend')}.") from error

    def _plan_document(self, response) -> dict[str, Any]:
        """The plan, with whether the studio holds its model now, from the list that the
        state route reports."""
        if self._memory_status is None:
            return plan_document(response, None)
        resident: Any = self._memory_status()["resident"]
        return plan_document(response, response.backend in resident)

    def _plan_payload(self, payload: Mapping[str, object], mode: str, workspace: str) -> dict[str, Any]:
        """The body after the run's prompt step. The step reads the model's Looks first, so a
        model id that no model has gets the answer of any model that the plan does not offer."""
        backend_id = payload.get("backend") or ""
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a model id")
        try:
            return self._prompt_payload(payload, mode, video=workspace == "video")
        except UnknownBackend as error:
            raise InvalidJob(f"No {workspace} model is offered as {backend_id}.") from error

    def image_rewrite(self, payload: Mapping[str, object]) -> dict[str, Any]:
        return self.observe(
            "rewrite",
            {**payload, "workspace": "image"},
            lambda: rewrite_document(self._controller.rewrite(rewrite_form(payload, "image"))),
        )

    def video_rewrite(self, payload: Mapping[str, object]) -> dict[str, Any]:
        return self.observe(
            "rewrite",
            {**payload, "workspace": "video"},
            lambda: rewrite_document(self._controller.rewrite(rewrite_form(payload, "video"))),
        )

    def progress(self, viewer: str | None = None, operation_id: str | None = None) -> dict[str, Any]:
        return progress_document(
            self._controller.progress() if viewer is None else self.progress_snapshot(viewer, operation_id)
        )

    def _public_active(self):
        active = self._operations.active()
        if active is not None and not visible(active, ""):
            raise OperationMissing("The operation expired or does not exist.")
        return active

    def cancel_image(self) -> None:
        active = self._public_active()
        if active is not None and active["kind"] == "image":
            self._stop(active["id"])

    def cancel_rewrite(self) -> None:
        active = self._public_active()
        if active is not None and active["kind"] == "rewrite":
            self._stop(active["id"])

    def _select_requested_backend(self, workspace, payload):
        backend = payload.get("backend")
        if not backend:
            return
        if not isinstance(backend, str):
            raise InvalidJob("backend must be a model id")
        document = self.studio().get(workspace)
        if document and backend != document["active"]:
            controller = self._workspace_controller(workspace)
            controller.switch({"backend": backend})

    def _video_run(self, payload: Mapping[str, object], mode: str, *, select: bool = True) -> VideoResult:
        # The route names the mode, so a body cannot ask the generate route to edit a clip.
        # The page sends the model it drew its form for. A model changed in another tab is
        # refused rather than switched back, because the form's settings belong to that model.
        if select:
            self._select_requested_backend("video", payload)
        body = {**self._prompt_payload(payload, mode, video=True), "mode": mode}
        # A caller that does not want to stop the render should not have to name it. The
        # controller needs an id to tell two renders apart, so one is made here.
        if not body.get("request_id"):
            body["request_id"] = uuid.uuid4().hex
        return self._video_backend().run(body)

    def cancel_video(self, payload: Mapping[str, object], *, allow_implicit: bool = True) -> bool:
        """Stop the captured public operation, even if another render reuses its request id."""
        self._video_backend()
        request_id = payload.get("request_id")
        if not allow_implicit and (not isinstance(request_id, str) or not request_id.strip()):
            raise InvalidJob("request_id must be a nonempty string")
        active = self._public_active()
        if active is None or active["kind"] != "video":
            if not request_id:
                raise InvalidJob("No video render is active.")
            return False
        if request_id and request_id != self.progress_snapshot("", active["id"]).request_id:
            return False
        self._stop(active["id"])
        return True

    def _video_backend(self) -> VideoController:
        if self._video is None:
            raise StudioError("Video generation is not configured.")
        return self._video


def _with_item_source(item: Mapping[str, object], body: Mapping[str, Any], reads: ResultReads) -> dict[str, Any]:
    """A batch item resolved, with the origins of the body's own media that it inherits. An
    item takes each field it leaves out from the body, so it takes that field's origin too."""
    resolved = resolve_request(item, reads)
    if ORIGINS in body:
        # Set even when empty: the batch merges the body into each item, and an item that
        # replaces a field must not take the body's origin for it.
        inherited = {field: origin for field, origin in body[ORIGINS].items() if field not in item}
        resolved[ORIGINS] = {**inherited, **resolved.get(ORIGINS, {})}
    return resolved


def _without_origins(body: Mapping[str, Any]) -> dict[str, Any]:
    """A body as sent, less the origins a client may not write, at its top and in each item."""
    stripped = {key: value for key, value in body.items() if key != ORIGINS}
    items = body.get("items")
    if isinstance(items, list):
        stripped["items"] = [_without_origins(item) if isinstance(item, Mapping) else item for item in items]
    return stripped


def visible(record: Mapping[str, Any], viewer: str) -> bool:
    return record.get("owner", "") in ("", owner_digest(viewer))


def owner_digest(private_key: str) -> str:
    return hashlib.sha256(private_key.encode("ascii")).hexdigest() if private_key else ""


WORKSPACES = ("image", "video", "voice", "music")


def _workspace_offering(studio: Mapping[str, Any], backend: object) -> str | None:
    """The workspace whose models include `backend`, or None when no workspace offers it."""
    for name in WORKSPACES:
        if any(one["id"] == backend for one in (studio.get(name) or {}).get("backends", ())):
            return name
    return None
