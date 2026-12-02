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
