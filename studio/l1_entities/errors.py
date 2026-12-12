class StudioError(Exception):
    """A failure the page can explain to the user in one line. The message stays English for
    an API client; `code` and `values` let a page write the same rule in its own language."""

    def __init__(self, message: str = "", code: str = "", **values: str) -> None:
        super().__init__(message)
        self.code = code
        self.values = values


def refusal_fields(error: BaseException) -> dict[str, object]:
    """The code and values a refusal carries for a page to translate, or nothing."""
    code = getattr(error, "code", "")
    if not isinstance(error, StudioError) or not code:
        return {}
    return {"error_code": code, "error_values": dict(error.values)}


class InvalidJob(StudioError, ValueError):
    """The form asked for something the backend cannot take."""


class InvalidSetting(InvalidJob):
    """A form value outside its setting's choices or range. It always carries a code."""

    def __init__(self, message: str, code: str, **values: str) -> None:
        super().__init__(message, code, **values)


class RejectedInput(InvalidJob):
    """The job's own input was refused before the engine changed state, so the loaded model
    stays as healthy as it was. Raise it only where that is proven: any other failure frees
    the model, because it may have left the engine broken."""


class UnsupportedMode(InvalidJob):
    """The active backend declares no such mode."""


class UnsupportedInput(InvalidJob):
    """The request carries an input modality, such as pictures, that the chosen model does
    not read. The studio refuses it; it never drops the input and answers without it."""


class MissingPrompt(StudioError):
    """The run has nothing to make. The mode words the message."""


class GuideUnavailable(StudioError):
    """A Prompt Profile's guide is not on disk and cannot be fetched now."""


class UnreadableImage(StudioError):
    """A reference image the server could not decode."""


class ReferenceExpired(StudioError):
    """A batch came back for a reference the server no longer holds."""


class Cancelled(StudioError):
    """A run or a rewrite stopped because the page asked it to."""


class BackendBusy(StudioError):
    """A run or a switch was asked for while a run is in flight."""


class QueueFull(StudioError):
    """The queue already holds every request it accepts."""


class UploadBusy(QueueFull):
    """The studio is reading other request bodies and cannot take this one yet."""


class InsufficientMemory(StudioError):
    """The request needs more memory than the machine can spare."""


class UnknownBackend(StudioError):
    """No backend is registered under that id."""


class BackendChanged(StudioError):
    """The page was built for a backend that is no longer the active one."""


class OperationMissing(StudioError, LookupError):
    """The operation is unknown or its retained result expired."""


class ModelNotReady(StudioError):
    """The model's files are not prepared, and a run never downloads or packs them."""

    def __init__(self, message: str, backend_id: str = ""):
        super().__init__(message)
        # The page prepares the model this names and sends the run again.
        self.backend_id = backend_id


class ModelOutOfDate(ModelNotReady):
    """The model's files are present, but its engine found them unusable on this machine,
    such as a pack built by another torch. Only a prepare may build them again."""
