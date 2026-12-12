from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.capabilities import ltx25_cuda_capabilities


def test_the_cuda_record_offers_only_implemented_controls():
    capabilities = ltx25_cuda_capabilities()

    assert [mode.id for mode in capabilities.modes] == ["generate", "edit"]
    assert capabilities.mode("generate").accepts_audio
    assert [adapter.id for adapter in capabilities.adapters] == [
        "layout-to-render",
        "day-to-night",
        "water-simulation",
        "clean-plate",
        "deblur",
        "decompression",
        "restore",
        "upscale-2x",
    ]
    assert capabilities.fast_mode is False


def test_the_cuda_record_keeps_the_models_form_and_names_itself():
    capabilities = ltx25_cuda_capabilities()

    assert capabilities.backend_id == "ltx_2_5"
    assert capabilities.name == "LTX-2.5"
    assert capabilities.precision == "bf16"
    assert capabilities.shapes and capabilities.frame_rate == 24


def test_a_cuda_edit_reads_this_machines_timing_not_the_macs():
    """A 1536 x 896 x 345 upscale took about 16 minutes on Spark, and the Mac's fit read it as
    69 minutes."""
    from studio.l1_entities.video_estimate import estimate_clip

    capabilities = ltx25_cuda_capabilities()
    upscale = next(adapter for adapter in capabilities.adapters if adapter.id == "upscale-2x")

    seconds = estimate_clip(capabilities.estimate, 1536, 896, 345, adapter=upscale).total_seconds

    assert seconds is not None and 11 * 60 < seconds < 17 * 60


def test_a_cuda_layout_does_not_read_the_macs_layout_fit():
    assert all(adapter.seconds is None for adapter in ltx25_cuda_capabilities().adapters)
