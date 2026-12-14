from studio.l3_interface_adapters.api.openapi import openapi_document


def test_prompt_assistant_routes_publish_their_request_contracts_in_openapi():
    paths = openapi_document()["paths"]
    root = "/api/v1/prompts"
    assert paths[root]["get"]["operationId"] == "describePromptAssistant"
    for suffix, required in (
        ("enhance", {"prompt", "target_model"}),
        ("refine", {"prompt", "instruction", "target_model"}),
        ("model", {"model"}),
    ):
        operation = paths[f"{root}/{suffix}"]["post"]
        schema = operation["requestBody"]["content"]["application/json"]["schema"]
        assert set(schema["required"]) == required
        assert {"200", "400", "409"} <= operation["responses"].keys()
        if suffix != "model":
            assert schema["properties"]["custom_instructions"] == {
                "type": "string",
                "maxLength": 2000,
                "description": schema["properties"]["custom_instructions"]["description"],
            }
