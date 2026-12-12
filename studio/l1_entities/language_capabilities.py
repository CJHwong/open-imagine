"""What one language model declares: the prompt operations and the inputs it takes.

A language model writes prompts for a generation model. It is not a generation model, so
it has no modes, sizes or steps. The Prompt Assistant reads this record to decide, before
any weights load, whether the model can serve a request.
"""

import re
from dataclasses import dataclass

ENHANCE = "enhance"
REFINE = "refine"
OPERATIONS = (ENHANCE, REFINE)

TEXT = "text"
IMAGE = "image"
MODALITIES = (TEXT, IMAGE)


@dataclass(frozen=True)
class LanguageCapabilities:
    backend_id: str
    name: str
    description: str = ""
    operations: tuple[str, ...] = OPERATIONS
    """The prompt operations this model serves."""
    inputs: tuple[str, ...] = (TEXT,)
    """The input modalities the model reads natively. A model without "image" refuses a
    request that carries pictures; the studio never drops them in silence."""
    max_images: int = 0
    """The most pictures one request may carry. 0 for a text-only model."""
    context_tokens: int = 32_768
    """The prompt and the answer together must fit in this many tokens."""
    max_output_tokens: int = 1_024
    """The answer stops at this many tokens."""
    engine: str = "mlx"
    """The engine the model needs: "mlx", "cuda", or "" for a plugin that owns its runtime."""
    resident_gib: float | None = None
    """The memory the loaded model holds while idle, from its weights. A boundary memory
    policy keeps the model beside others only with this figure."""
    stays_resident: bool = True
    """True: the model stays loaded after a request, until a run of another model claims the
    memory. False: the model is freed after each request."""

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", self.backend_id):
            raise ValueError(f"language model id {self.backend_id!r} must use lowercase letters, digits and _")
        if not self.name.strip():
            raise ValueError(f"language model {self.backend_id} needs a name")
        if not self.operations or any(operation not in OPERATIONS for operation in self.operations):
            raise ValueError(f"language model {self.backend_id} operations must come from {OPERATIONS}")
        if TEXT not in self.inputs or any(modality not in MODALITIES for modality in self.inputs):
            raise ValueError(f"language model {self.backend_id} inputs must hold text and come from {MODALITIES}")
        if (IMAGE in self.inputs) != (self.max_images > 0):
            raise ValueError(f"language model {self.backend_id}: max_images > 0 if and only if it reads images")
        if self.max_output_tokens < 1 or self.context_tokens <= self.max_output_tokens:
            raise ValueError(f"language model {self.backend_id}: the context must hold more than the answer")

    @property
    def reads_images(self) -> bool:
        return IMAGE in self.inputs
