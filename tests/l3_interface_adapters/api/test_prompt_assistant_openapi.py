from studio.l3_interface_adapters.api.openapi import openapi_document


def test_prompt_assistant_routes_publish_their_request_contracts_in_openapi():
    paths = openapi_document()["paths"]
    root = "/api/v1/prompts"
    assert paths[root]["get"]["operationId"] == "describePromptAssistant"
    for suffix, required in (
        ("enhance", {"prompt"}),
        ("refine", {"prompt", "instruction"}),
        ("model", {"model"}),
    ):
        operation = paths[f"{root}/{suffix}"]["post"]
        schema = operation["requestBody"]["content"]["application/json"]["schema"]
        assert set(schema["required"]) == required
        assert {"200", "400", "409"} <= operation["responses"].keys()
        if suffix != "model":
            assert schema["oneOf"] == [{"required": ["profile"]}, {"required": ["target_model"]}]
            assert schema["properties"]["custom_instructions"] == {
                "type": "string",
                "maxLength": 2000,
                "description": schema["properties"]["custom_instructions"]["description"],
            }
            assert schema["properties"]["image_labels"]["maxItems"] == 16
            assert schema["properties"]["generation_mode"]["enum"] == [
                "generate",
                "edit",
                "extend",
                "video_to_audio",
                "remake",
            ]
            result = operation["responses"]["200"]["content"]["application/json"]["schema"]["properties"]
            assert {"changed_sections", "diff", "attempts", "selected_attempt", "max_peak_memory_gib"} <= set(result)
