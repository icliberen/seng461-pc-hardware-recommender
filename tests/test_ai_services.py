from types import SimpleNamespace

import pytest
from google.genai import types

from app import create_app
from app.services import (
    AdvisorError,
    GeminiAdvisorProvider,
    HardwareAdvisorService,
    MockAdvisorProvider,
    evaluate_build_compatibility,
    extract_grounding_sources,
    get_advisor_service,
    parse_advisor_response,
)


def _complete_parts(psu_name: str = "Corsair RM750e (750W)") -> list[dict]:
    return [
        {"category": "CPU", "name": "Ryzen 5 7600", "price": 189.0, "specs": "6C/12T"},
        {"category": "Motherboard", "name": "MSI B650 Gaming Plus", "price": 159.0, "specs": "AM5"},
        {"category": "RAM", "name": "32GB DDR5-6000", "price": 98.0, "specs": "CL30"},
        {"category": "Storage", "name": "1TB NVMe Gen4", "price": 74.0, "specs": "M.2"},
        {"category": "GPU", "name": "RTX 4070 Super", "price": 589.0, "specs": "12GB"},
        {"category": "Case", "name": "Montech Air 903", "price": 65.0, "specs": "ATX"},
        {"category": "PSU", "name": psu_name, "price": 99.0, "specs": "80+ Gold"},
    ]


def test_parse_advisor_response_strips_block_and_recomputes_total():
    raw = (
        "Here is your 1440p build.\n\n\n"
        "<build_json>\n"
        "```json\n"
        "{\n"
        '  "build_name": "1440p Rig",\n'
        '  "currency": "usd",\n'
        '  "use_case": "Gaming",\n'
        '  "total_price": 9999.00,\n'
        '  "estimated_wattage": "450W",\n'
        '  "compatibility_status": "compatible",\n'
        '  "parts": [\n'
        '    {"category": "processor", "name": "Ryzen 5 7600", "price": "$189.50"},\n'
        '    {"category": "mobo", "name": "MSI B650", "price": "159,25"},\n'
        '    {"category": "memory", "name": "32GB DDR5", "price": 98.0},\n'
        '    {"category": "ssd", "name": "1TB NVMe", "price": 74.0},\n'
        '    {"category": "chassis", "name": "Air 903", "price": 65.0},\n'
        '    {"category": "power supply", "name": "RM750e 750W", "price": 99.0}\n'
        "  ]\n"
        "}\n"
        "```\n"
        "</build_json>\n"
    )

    markdown, build = parse_advisor_response(raw)
    assert markdown == "Here is your 1440p build."
    assert "<build_json>" not in markdown
    assert build is not None
    assert build["currency"] == "USD"
    assert build["estimated_wattage"] == 450
    assert build["total_price"] == 684.75
    assert [part["category"] for part in build["parts"]] == [
        "CPU",
        "Motherboard",
        "RAM",
        "Storage",
        "Case",
        "PSU",
    ]
    assert build["compatibility_status"] == "compatible"


def test_parse_advisor_response_recovers_trailing_commas_and_handles_broken_json():
    recoverable = (
        "Updated build:\n"
        "<build_json>"
        '{"build_name": "Trailing Comma", "parts": [{"category": "CPU", "name": "i5-14600K", "price": 299.0,}],}'
        "</build_json>"
    )
    markdown, build = parse_advisor_response(recoverable)
    assert markdown == "Updated build:"
    assert build is not None
    assert build["total_price"] == 299.0

    broken = "Only text <build_json>{not valid json at all</build_json>"
    broken_md, broken_build = parse_advisor_response(broken)
    assert broken_md == "Only text"
    assert broken_build is None

    no_block_md, no_block_build = parse_advisor_response("Plain comparison answer.")
    assert no_block_md == "Plain comparison answer."
    assert no_block_build is None


def test_evaluate_build_compatibility_statuses():
    ok = evaluate_build_compatibility(
        {
            "estimated_wattage": 450,
            "compatibility_status": "unknown",
            "parts": _complete_parts("RM750e 750W"),
        }
    )
    assert ok["compatibility_status"] == "compatible"
    assert "300W headroom" in ok["compatibility_notes"]

    tight = evaluate_build_compatibility(
        {
            "estimated_wattage": 460,
            "compatibility_status": "compatible",
            "parts": _complete_parts("RM500 500W"),
        }
    )
    assert tight["compatibility_status"] == "warning"
    assert "headroom is tight" in tight["compatibility_notes"].lower()

    undersized = evaluate_build_compatibility(
        {
            "estimated_wattage": 600,
            "compatibility_status": "compatible",
            "parts": _complete_parts("CV450 450W"),
        }
    )
    assert undersized["compatibility_status"] == "incompatible"
    assert "below estimated system load" in undersized["compatibility_notes"]

    missing_core = evaluate_build_compatibility(
        {
            "estimated_wattage": 200,
            "compatibility_status": "compatible",
            "parts": [{"category": "CPU", "name": "Ryzen 5 7600", "price": 189.0}],
        }
    )
    assert missing_core["compatibility_status"] == "warning"
    assert "Missing core components" in missing_core["compatibility_notes"]

    preserved_incompatible = evaluate_build_compatibility(
        {
            "estimated_wattage": 400,
            "compatibility_status": "incompatible",
            "compatibility_notes": "AM5 CPU does not fit LGA1700 board.",
            "parts": _complete_parts("RM750e 750W"),
        }
    )
    assert preserved_incompatible["compatibility_status"] == "incompatible"


def test_extract_grounding_sources_deduplicates_and_derives_domain():
    fake_response = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(
                            web=SimpleNamespace(
                                uri="https://pcpartpicker.com/product/123",
                                title="PCPartPicker Listing",
                                domain=None,
                            )
                        ),
                        SimpleNamespace(
                            web=SimpleNamespace(
                                uri="https://pcpartpicker.com/product/123",
                                title="Duplicate Listing",
                                domain="pcpartpicker.com",
                            )
                        ),
                        SimpleNamespace(
                            web=SimpleNamespace(
                                uri="https://www.amd.com/en/products/cpu",
                                title="AMD Ryzen Specs",
                                domain="amd.com",
                            )
                        ),
                        SimpleNamespace(web=None),
                    ]
                )
            )
        ]
    )

    sources = extract_grounding_sources(fake_response)
    assert sources == [
        {
            "title": "PCPartPicker Listing",
            "url": "https://pcpartpicker.com/product/123",
            "domain": "pcpartpicker.com",
        },
        {
            "title": "AMD Ryzen Specs",
            "url": "https://www.amd.com/en/products/cpu",
            "domain": "amd.com",
        },
    ]
    assert extract_grounding_sources(SimpleNamespace(candidates=[])) == []


def test_gemini_provider_with_injected_client_passes_search_tool():
    captured: dict = {}

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return SimpleNamespace(
                text=(
                    "Live grounded pick.\n\n"
                    "<build_json>"
                    '{"build_name":"Live Rig","currency":"USD","estimated_wattage":420,'
                    '"parts":[{"category":"CPU","name":"Ryzen 5 7600","price":189.0},'
                    '{"category":"Motherboard","name":"B650","price":150.0},'
                    '{"category":"RAM","name":"32GB DDR5","price":95.0},'
                    '{"category":"Storage","name":"1TB NVMe","price":70.0},'
                    '{"category":"Case","name":"ATX Case","price":65.0},'
                    '{"category":"PSU","name":"750W Gold","price":99.0}]}'
                    "</build_json>"
                ),
                candidates=[
                    SimpleNamespace(
                        grounding_metadata=SimpleNamespace(
                            grounding_chunks=[
                                SimpleNamespace(
                                    web=SimpleNamespace(
                                        uri="https://example.com/ryzen",
                                        title="Ryzen Live Price",
                                        domain="example.com",
                                    )
                                )
                            ]
                        )
                    )
                ],
            )

    fake_client = SimpleNamespace(models=FakeModels())
    provider = GeminiAdvisorProvider(
        api_key="fake-key",
        model_name="gemini-2.5-flash",
        client=fake_client,
    )
    service = HardwareAdvisorService(provider)

    result = service.advise(
        user_message="Build a $700 gaming PC",
        history=[
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello! What is your budget?"},
        ],
        preferences={"currency": "USD", "target_budget": 700},
    )

    assert captured["model"] == "gemini-2.5-flash"
    assert [c.role for c in captured["contents"]] == ["user", "model", "user"]
    assert isinstance(captured["config"], types.GenerateContentConfig)
    assert captured["config"].tools[0].google_search is not None
    assert "Preferred currency: USD" in captured["config"].system_instruction

    assert result.ai_mode == "live"
    assert result.reply_markdown == "Live grounded pick."
    assert result.build is not None
    assert result.build["total_price"] == 668.0
    assert result.grounding_sources[0]["domain"] == "example.com"


def test_gemini_provider_maps_upstream_errors():
    class RateLimitModels:
        def generate_content(self, **_kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")

    class FailureModels:
        def generate_content(self, **_kwargs):
            raise RuntimeError("Connection reset")

    rate_provider = GeminiAdvisorProvider(
        api_key="k",
        client=SimpleNamespace(models=RateLimitModels()),
    )
    with pytest.raises(AdvisorError) as rate_exc:
        rate_provider.generate("Build PC", [], "sys")
    assert rate_exc.value.status_code == 429

    fail_provider = GeminiAdvisorProvider(
        api_key="k",
        client=SimpleNamespace(models=FailureModels()),
    )
    with pytest.raises(AdvisorError) as fail_exc:
        fail_provider.generate("Build PC", [], "sys")
    assert fail_exc.value.status_code == 502


def test_mock_provider_and_service_flows():
    service = HardwareAdvisorService(MockAdvisorProvider())

    with pytest.raises(ValueError, match="empty"):
        service.advise("   ")

    initial = service.advise(
        "Build a $1200 1440p gaming PC",
        preferences={"currency": "EUR"},
    )
    assert initial.ai_mode == "mock"
    assert initial.build is not None
    assert initial.build["currency"] == "EUR"
    assert len(initial.build["parts"]) == 8
    assert initial.grounding_sources

    cheaper = service.advise(
        "Lower the budget by 15%",
        current_build=initial.build,
    )
    assert cheaper.build is not None
    assert cheaper.build["total_price"] < initial.build["total_price"]

    compare = service.advise(
        "Compare RTX 4070 Super vs RX 7800 XT",
        current_build=cheaper.build,
    )
    assert compare.build is None
    assert "Comparison" in compare.reply_markdown
    assert compare.grounding_sources


def test_get_advisor_service_factory_selection(app):
    mock_service = get_advisor_service(app.config)
    assert mock_service.provider.ai_mode == "mock"

    live_app = create_app(
        "testing",
        config_overrides={"GEMINI_API_KEY": "test-live-key", "USE_MOCK_AI": False},
    )
    live_service = get_advisor_service(live_app.config)
    assert live_service.provider.ai_mode == "live"
    assert live_service.provider.model_name == "gemini-2.5-flash"
