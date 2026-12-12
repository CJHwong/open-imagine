"""Restore the measured Turbo encoder without replacing diffusion weights."""

from pathlib import Path

from studio.l3_interface_adapters.gateways.image.shared.mflux_runtime import release_mlx_buffers


def restore_text_encoder(model, *, model_path: str, quantize: int | None) -> None:
    from mflux.models.qwen21.model.qwen21_text_encoder.qwen21_text_encoder import Qwen21TextEncoder
    from mflux.models.qwen21.weights.qwen21_weight_definition import Qwen21WeightDefinition

    _load_encoder(model, Qwen21TextEncoder(), Qwen21WeightDefinition, model_path, quantize)


def restore_edit_text_encoder(model, *, model_path: str, quantize: int | None) -> None:
    """The edit model's encoder, with its vision tower, built from the config the checkpoint ships."""
    from mflux.models.qwen21.model.qwen21_text_encoder.text_encoder import QwenImage21TextEncoder
    from mflux.models.qwen21.weights.qwen_image21_weight_definition import QwenImage21WeightDefinition

    encoder = QwenImage21TextEncoder(model._component_configs["text_encoder"])
    _load_encoder(model, encoder, QwenImage21WeightDefinition, model_path, quantize)


def _load_encoder(model, encoder, definition, model_path: str, quantize: int | None) -> None:
    from mflux.models.qwen21.qwen21_initializer import Qwen21Initializer

    class EncoderOnly(definition):
        @staticmethod
        def get_components():
            return [component for component in definition.get_components() if component.name == "text_encoder"]

    bits = model.bits
    model.text_encoder = encoder
    try:
        Qwen21Initializer.load_components(model, Path(model_path), EncoderOnly, quantize, validate=True)
    except Exception:
        model.text_encoder = None
        release_mlx_buffers()
        raise
    finally:
        # The component loader changes this shared field. The transformer keeps its original precision.
        model.bits = bits
