"""Calibrated memory estimate for FLUX.3 Klein on the Mac. No engine is loaded.

Office M5 Pro, 64 GiB, eight-bit weights, main 11f5a11a, 2026-12-06, a fresh studio per run, the
memory check off. The figure is the one admission reads: the drop in `vm_stat` free plus inactive
pages from the submit to the end of the request. Two runs per case, 16 steps:

  case                                         drop GiB
  generate 512                                 21.44, 21.89 (21.02 at 50 steps)
  generate 768                                 27.04, 28.59
  generate 1024                                34.99, 37.63
  edit 512, one 1024 x 1024 reference          26.63, 26.45
  edit 1024, one 1024 x 1024 reference         33.61, 33.60

The steps do not move the peak. A run that compresses memory reads low, and the 1 MP cases did
so in three of five runs: generate 1024 compressed 27.4 GiB on one run, and with the memory check
on a generate 1024 compressed 23.1 and dropped 37.66, and an edit at 1024 compressed 29.8 and
dropped 38.40, above both of its clean runs. Their drop is not stable, so a request above 768 x 768,
or an edit above 512 x 512, has no estimate. Two references (28.72 and 30.65 at 512, 42.51 and
42.35 at 1024, with 5 to 35 GiB compressed) and a 4032 x 3024 reference (46.46 and 46.68, with 37
GiB compressed) also read low, so they and any input above 1 MP have no estimate either.
"""

from collections.abc import Mapping

from studio.l3_interface_adapters.gateways.memory.inputs import _has_loras, _image_size, _reference_sizes

MARGIN_GIB = 1.5
# (largest output area, GiB before the margin), each just above its highest row.
GENERATE_GIB = ((512 * 512, 22.0), (768 * 768, 28.7))
ONE_REFERENCE_GIB = ((512 * 512, 26.8),)
MEASURED_REFERENCE_PIXELS = 1024 * 1024
MATCH_PIXELS = 1024 * 1024


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode not in ("generate", "edit") or _has_loras(payload.get("loras")):
        return None
    if payload.get("mask") or payload.get("each_reference"):
        return None
    references = _reference_sizes(payload.get("references"), payload.get("reference_sizes"))
    if references is None or len(references) > 1 or (mode == "edit" and not references):
        return None
    if any(width * height > MEASURED_REFERENCE_PIXELS for width, height in references):
        return None
    area = _output_area(payload.get("size", "1024x1024"), references)
    if area is None:
        return None
    return _stair(ONE_REFERENCE_GIB if references else GENERATE_GIB, area)


def _output_area(size: object, references: tuple[tuple[int, int], ...]) -> int | None:
    """The output's pixel count. Match follows the first reference, capped at 1 MP, as the
    gateway does; a reference here is already within that cap."""
    if size == "match":
        if not references:
            return MATCH_PIXELS
        width, height = references[0]
        return width * height
    width, height = _image_size(size)
    if width is None or height is None:
        return None
    return width * height


def _stair(table: tuple[tuple[int, float], ...], area: int) -> float | None:
    for largest, peak in table:
        if area <= largest:
            return round(peak + MARGIN_GIB, 2)
    return None
