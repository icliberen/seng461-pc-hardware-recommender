import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai
from google.genai import types

from app.services.build_parser import extract_grounding_sources, parse_advisor_response

_BASE_SYSTEM_PROMPT = """You are an expert PC Hardware Advisor helping users design balanced, compatible PC builds and evaluate hardware using live Google Search data.

Rules:
1. Respond naturally in the same language the user writes in (for example, English or Turkish), while keeping all JSON keys inside <build_json> in English.
2. Use Google Search grounding to verify current retail pricing, socket/DDR compatibility, PCIe specs, and PSU requirements.
3. Provide clear, concise markdown reasoning (prices, bottleneck/compatibility notes, and trade-offs) before the structured block.
4. Whenever you propose, update, or optimize a PC build or parts list, append a single <build_json>...</build_json> block at the very end of your response with this exact JSON schema:
<build_json>
{
  "build_name": "Descriptive Build Name",
  "currency": "USD",
  "use_case": "1440p Gaming",
  "total_price": 1200.00,
  "estimated_wattage": 480,
  "compatibility_status": "compatible",
  "compatibility_notes": "Brief socket, RAM, and PSU headroom summary.",
  "parts": [
    {"category": "CPU", "name": "Model Name", "price": 199.99, "specs": "Key specs", "note": "Why chosen"}
  ]
}
</build_json>
5. Do NOT emit <build_json> for pure Q&A or component comparisons where no full build is proposed or updated."""

_CURRENCY_BUDGET_RE = re.compile(
    r"(?:[$€£₺]\s*(\d[\d,]*(?:\.\d{1,2})?)|(\d[\d,]*(?:\.\d{1,2})?)\s*(?:usd|eur|gbp|try|tl|dollars?|euros?|pounds?|liras?)\b)",
    re.IGNORECASE,
)
_BARE_BUDGET_RE = re.compile(
    r"(?<![a-zA-Z0-9-])\b(\d{3,6})(?:[.,]\d{1,2})?\b(?![pPwW]|gb|tb|mhz|ghz)",
    re.IGNORECASE,
)
_MODEL_PREFIX_RE = re.compile(
    r"\b(?:rtx|gtx|rx|arc|ryzen(?:\s+\d+)?|core|ultra|i[3579]|b|x|z|h|a|ddr|pcie|gen)\s*$",
    re.IGNORECASE,
)
_RATE_LIMIT_TOKENS = (
    "429",
    "quota",
    "rate limit",
    "ratelimit",
    "rate_limit",
    "too many requests",
    "resource_exhausted",
)
_COST_CUT_KEYWORDS = ("lower", "cheaper", "reduce", "cut", "budget down", "15%", "ucuz", "düşür")
_COMPARISON_KEYWORDS = ("compare", " vs ", "versus", "bottleneck", "darboğaz", "difference between")
_BUILD_ACTION_KEYWORDS = ("build", "rig", "pc for", "setup", "topla", "sistem")


class AdvisorError(RuntimeError):
    """Raised when an upstream AI provider fails or returns an unusable error."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class AdvisorResult:
    """Normalized output from an advisor turn."""

    reply_markdown: str
    build: dict[str, Any] | None
    grounding_sources: list[dict[str, str]]
    ai_mode: str
    model_name: str


class AdvisorProvider(Protocol):
    """Seam between HardwareAdvisorService and concrete LLM backends."""

    ai_mode: str
    model_name: str

    def generate(
        self,
        user_message: str,
        history: Sequence[Mapping[str, Any]],
        system_instruction: str,
        current_build: dict[str, Any] | None = None,
        preferences: Mapping[str, Any] | None = None,
    ) -> tuple[str, list[dict[str, str]]]:
        ...


def build_system_instruction(
    current_build: dict[str, Any] | None = None,
    preferences: Mapping[str, Any] | None = None,
) -> str:
    """Build system instructions including active preferences and current build context."""
    sections = [_BASE_SYSTEM_PROMPT]

    if preferences:
        currency = preferences.get("currency")
        target_budget = preferences.get("target_budget")
        pref_parts: list[str] = []
        if currency:
            pref_parts.append(f"Preferred currency: {currency}")
        if target_budget:
            pref_parts.append(f"Target budget: {target_budget}")
        if pref_parts:
            sections.append("User Preferences:\n- " + "\n- ".join(pref_parts))

    if current_build:
        sections.append(
            "Active Build Context (modify this build if the user asks for adjustments):\n"
            + json.dumps(current_build, ensure_ascii=False)
        )

    return "\n\n".join(sections)


def _extract_response_text(response: Any) -> str:
    """Extract text safely from a google-genai GenerateContentResponse."""
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text

    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return ""

    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    chunks = [
        part.text
        for part in parts
        if isinstance(getattr(part, "text", None), str) and part.text
    ]
    return "\n".join(chunks).strip()


class GeminiAdvisorProvider:
    """Live Google Gemini provider with Google Search Grounding enabled."""

    ai_mode = "live"

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        client: Any | None = None,
    ) -> None:
        if not api_key and client is None:
            raise ValueError("GEMINI_API_KEY is required for GeminiAdvisorProvider.")
        self.model_name = model_name
        self._client = client if client is not None else genai.Client(api_key=api_key)

    def generate(
        self,
        user_message: str,
        history: Sequence[Mapping[str, Any]],
        system_instruction: str,
        current_build: dict[str, Any] | None = None,
        preferences: Mapping[str, Any] | None = None,
    ) -> tuple[str, list[dict[str, str]]]:
        turns: list[tuple[str, str]] = []
        for turn in history:
            text = str(turn.get("content") or "").strip()
            if not text:
                continue
            role = "model" if turn.get("role") == "assistant" else "user"
            if not turns and role == "model":
                continue
            if turns and turns[-1][0] == role:
                turns[-1] = (role, f"{turns[-1][1]}\n\n{text}")
            else:
                turns.append((role, text))

        cleaned_user_message = user_message.strip()
        if turns and turns[-1][0] == "user":
            turns[-1] = ("user", f"{turns[-1][1]}\n\n{cleaned_user_message}")
        else:
            turns.append(("user", cleaned_user_message))

        contents = [
            types.Content(role=role, parts=[types.Part.from_text(text=text)])
            for role, text in turns
        ]

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.4,
        )

        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=contents,
                config=config,
            )
        except Exception as exc:  # pragma: no cover - mapped cleanly below
            detail = str(exc)
            lowered = detail.lower()
            is_rate_limit = any(token in lowered for token in _RATE_LIMIT_TOKENS)
            status_code = 429 if is_rate_limit else 502
            raise AdvisorError(f"Gemini API request failed: {detail}", status_code=status_code) from exc

        raw_text = _extract_response_text(response)
        if not raw_text:
            raise AdvisorError("Gemini returned an empty response.", status_code=502)

        return raw_text, extract_grounding_sources(response)


class MockAdvisorProvider:
    """Deterministic offline provider used during tests and when no API key is set."""

    ai_mode = "mock"
    model_name = "mock-hardware-advisor"

    _MOCK_SOURCES = [
        {
            "title": "PCPartPicker — Current Hardware Pricing",
            "url": "https://pcpartpicker.com/list/",
            "domain": "pcpartpicker.com",
        },
        {
            "title": "AMD & NVIDIA Official Specifications",
            "url": "https://www.techpowerup.com/gpu-specs/",
            "domain": "techpowerup.com",
        },
    ]

    _BASELINE_PARTS = [
        ("CPU", "AMD Ryzen 5 7600", 189.0, "6C/12T, AM5, 65W TDP", "Strong 1440p gaming value"),
        ("Cooler", "Thermalright Assassin X 120", 22.0, "120mm Tower Air Cooler", "Quiet and ample for 65W CPU"),
        ("Motherboard", "MSI B650 Gaming Plus WiFi", 159.0, "ATX, AM5, DDR5, PCIe 4.0", "Solid VRMs and Wi-Fi 6E"),
        ("RAM", "Corsair Vengeance 32GB (2x16GB)", 98.0, "DDR5-6000 CL30", "Sweet-spot EXPO memory speed"),
        ("Storage", "WD Black SN770 1TB", 74.0, "NVMe PCIe 4.0 M.2", "Fast OS and game load times"),
        ("GPU", "NVIDIA GeForce RTX 4070 Super", 589.0, "12GB GDDR6X, 220W TDP", "High-refresh 1440p raster and DLSS 3"),
        ("Case", "Montech Air 903 Base", 65.0, "ATX Mid-Tower, Mesh Front", "High airflow with 3 included fans"),
        ("PSU", "Corsair RM750e (750W)", 99.0, "750W 80+ Gold ATX 3.0", "Ample headroom and native 12VHPWR"),
    ]

    def generate(
        self,
        user_message: str,
        history: Sequence[Mapping[str, Any]],
        system_instruction: str,
        current_build: dict[str, Any] | None = None,
        preferences: Mapping[str, Any] | None = None,
    ) -> tuple[str, list[dict[str, str]]]:
        lowered = user_message.lower()
        currency = str((preferences or {}).get("currency") or "USD").upper()

        is_comparison = any(kw in lowered for kw in _COMPARISON_KEYWORDS)
        wants_build = any(kw in lowered for kw in _BUILD_ACTION_KEYWORDS)
        if is_comparison and not wants_build:
            return self._comparison_reply(user_message), list(self._MOCK_SOURCES)

        if current_build and any(kw in lowered for kw in _COST_CUT_KEYWORDS):
            return self._reduce_build_cost(current_build), list(self._MOCK_SOURCES)

        budget = self._resolve_budget(user_message, preferences)
        return self._build_proposal(budget, currency), list(self._MOCK_SOURCES)

    def _resolve_budget(
        self,
        user_message: str,
        preferences: Mapping[str, Any] | None,
    ) -> float:
        currency_match = _CURRENCY_BUDGET_RE.search(user_message)
        if currency_match:
            raw_amount = currency_match.group(1) or currency_match.group(2)
            cleaned = raw_amount.replace(",", "")
            try:
                value = float(cleaned)
                if value > 0:
                    return value
            except ValueError:
                pass

        for match in _BARE_BUDGET_RE.finditer(user_message):
            prefix = user_message[: match.start()]
            if _MODEL_PREFIX_RE.search(prefix):
                continue
            return float(match.group(1))

        pref_budget = (preferences or {}).get("target_budget")
        if pref_budget:
            try:
                return float(pref_budget)
            except (TypeError, ValueError):
                pass
        return 1295.0

    def _reduce_build_cost(self, current_build: dict[str, Any]) -> str:
        discounted_parts = []
        for part in current_build.get("parts", []):
            new_price = round(float(part.get("price", 0.0)) * 0.85, 2)
            base_note = str(part.get("note") or "").strip()
            note = (
                base_note
                if "(cost-optimized)" in base_note
                else f"{base_note} (cost-optimized)".strip()
            )
            discounted_parts.append({**part, "price": new_price, "note": note})
        new_total = round(sum(p["price"] for p in discounted_parts), 2)
        base_name = str(current_build.get("build_name") or "PC Build").strip()
        build_name = (
            base_name
            if "(Value Tuned)" in base_name
            else f"{base_name} (Value Tuned)"
        )
        payload = {
            "build_name": build_name,
            "currency": current_build.get("currency", "USD"),
            "use_case": current_build.get("use_case", "1440p Gaming"),
            "total_price": new_total,
            "estimated_wattage": current_build.get("estimated_wattage", 460),
            "compatibility_status": "compatible",
            "compatibility_notes": "Trimmed component pricing by ~15% while keeping core compatibility intact.",
            "parts": discounted_parts,
        }
        prose = (
            "### Cost-Optimized Build Update\n"
            f"I trimmed the component list by roughly **15%**, bringing the estimated total "
            f"to **{payload['currency']} {new_total:.2f}** while preserving full AM5/PSU compatibility."
        )
        return f"{prose}\n\n<build_json>\n{json.dumps(payload, indent=2)}\n</build_json>"

    def _comparison_reply(self, user_message: str) -> str:
        return (
            "### Hardware Comparison & Bottleneck Analysis\n"
            f"Regarding **{user_message.strip()}**:\n"
            "- **Rasterization & VRAM:** Mid-high tier 12GB–16GB GPUs pair cleanly with a 6-core/12-thread "
            "or 8-core Zen 4/5 CPU at **1440p**, keeping GPU utilization near 98–100%.\n"
            "- **Power & Thermals:** Plan for a quality **650W–750W 80+ Gold** PSU for transient spikes.\n"
            "- **Recommendation:** Choose based on whether DLSS/ray tracing or raw raster value per dollar matters most."
        )

    def _build_proposal(self, target_budget: float, currency: str) -> str:
        base_total = sum(row[2] for row in self._BASELINE_PARTS)
        scale = max(0.55, min(2.5, target_budget / base_total))
        parts = [
            {
                "category": category,
                "name": name,
                "price": round(price * scale, 2),
                "specs": specs,
                "note": note,
            }
            for category, name, price, specs, note in self._BASELINE_PARTS
        ]
        total = round(sum(part["price"] for part in parts), 2)
        payload = {
            "build_name": f"{currency} {int(round(target_budget))} Balanced Gaming PC",
            "currency": currency,
            "use_case": "1440p Gaming & Productivity",
            "total_price": total,
            "estimated_wattage": 465,
            "compatibility_status": "compatible",
            "compatibility_notes": "AM5 socket, DDR5-6000 EXPO RAM, and 750W ATX 3.0 PSU verified.",
            "parts": parts,
        }
        prose = (
            f"### Recommended {currency} {total:.2f} PC Build\n"
            "Here is a balanced **1440p gaming and productivity** parts list running on the **AM5** platform "
            "with upgrade headroom and a 750W 80+ Gold power supply.\n\n"
            "- **CPU + Motherboard:** Ryzen 5 7600 + B650 gives you a clean future CPU upgrade path.\n"
            "- **GPU + Power:** RTX 4070 Super pairs smoothly with a 750W PSU (~285W headroom)."
        )
        return f"{prose}\n\n<build_json>\n{json.dumps(payload, indent=2)}\n</build_json>"


class HardwareAdvisorService:
    """Orchestrates prompts, provider invocation, and structured build parsing."""

    def __init__(self, provider: AdvisorProvider) -> None:
        self.provider = provider

    def advise(
        self,
        user_message: str,
        history: Sequence[Mapping[str, Any]] | None = None,
        current_build: dict[str, Any] | None = None,
        preferences: Mapping[str, Any] | None = None,
    ) -> AdvisorResult:
        cleaned_message = (user_message or "").strip()
        if not cleaned_message:
            raise ValueError("User message must not be empty.")

        system_instruction = build_system_instruction(
            current_build=current_build,
            preferences=preferences,
        )
        raw_text, grounding_sources = self.provider.generate(
            user_message=cleaned_message,
            history=history or (),
            system_instruction=system_instruction,
            current_build=current_build,
            preferences=preferences,
        )
        reply_markdown, parsed_build = parse_advisor_response(raw_text)
        return AdvisorResult(
            reply_markdown=reply_markdown,
            build=parsed_build,
            grounding_sources=grounding_sources,
            ai_mode=self.provider.ai_mode,
            model_name=self.provider.model_name,
        )


def get_advisor_service(config: Mapping[str, Any]) -> HardwareAdvisorService:
    """Select the live Gemini or deterministic mock advisor based on app config."""
    api_key = str(config.get("GEMINI_API_KEY") or "").strip()
    use_mock = bool(config.get("USE_MOCK_AI"))
    if use_mock or not api_key:
        return HardwareAdvisorService(MockAdvisorProvider())

    model_name = str(config.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    return HardwareAdvisorService(
        GeminiAdvisorProvider(api_key=api_key, model_name=model_name)
    )
