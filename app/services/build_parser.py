import json
import math
import re
from typing import Any
from urllib.parse import urlparse

from app.services.compatibility import evaluate_build_compatibility, normalize_category

_BUILD_BLOCK_PATTERN = re.compile(
    r"<build_json>\s*(.*?)\s*</build_json>",
    re.IGNORECASE | re.DOTALL,
)
_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)
_TRAILING_COMMA_PATTERN = re.compile(r",\s*([}\]])")
_EXCESS_BLANK_LINES = re.compile(r"\n{3,}")
_NUMERIC_TOKEN_PATTERN = re.compile(r"-?\d[\d.,]*")


def _parse_price(value: Any) -> float:
    """Parse a numeric price or currency string safely into a non-negative float."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0.0, round(float(value), 2)) if math.isfinite(value) else 0.0
    if not isinstance(value, str):
        return 0.0

    match = _NUMERIC_TOKEN_PATTERN.search(value)
    if not match:
        return 0.0

    token = match.group(0)
    if token.startswith("-"):
        return 0.0

    if "," in token and "." in token:
        last_comma = token.rfind(",")
        last_dot = token.rfind(".")
        if last_comma > last_dot:
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        whole, _, frac = token.rpartition(",")
        if len(frac) in (1, 2):
            token = f"{whole.replace(',', '')}.{frac}"
        else:
            token = token.replace(",", "")
    elif token.count(".") > 1:
        whole, _, frac = token.rpartition(".")
        if len(frac) in (1, 2):
            token = f"{whole.replace('.', '')}.{frac}"
        else:
            token = token.replace(".", "")

    try:
        parsed = float(token)
        return max(0.0, round(parsed, 2)) if math.isfinite(parsed) else 0.0
    except ValueError:
        return 0.0


def _parse_wattage(value: Any) -> int:
    """Parse an integer wattage from an int, float, or string like '520W'."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(round(value))) if math.isfinite(value) else 0
    if isinstance(value, str):
        match = re.search(r"\d+", value)
        if match:
            return max(0, int(match.group(0)))
    return 0


def _decode_json_block(block_text: str) -> dict[str, Any] | None:
    """Decode a <build_json> payload, recovering from code fences or trailing commas."""
    cleaned = _FENCE_PATTERN.sub("", block_text.strip()).strip()
    if not cleaned:
        return None

    for candidate in (cleaned, _TRAILING_COMMA_PATTERN.sub(r"\1", cleaned)):
        try:
            parsed = json.loads(candidate)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            continue
    return None


def _normalize_build(raw_build: dict[str, Any]) -> dict[str, Any] | None:
    """Validate and normalize parsed build fields and part rows."""
    raw_parts = raw_build.get("parts")
    if not isinstance(raw_parts, list):
        return None

    normalized_parts: list[dict[str, Any]] = []
    for item in raw_parts:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        normalized_parts.append(
            {
                "category": normalize_category(item.get("category"))[:40],
                "name": name[:200],
                "price": _parse_price(item.get("price")),
                "specs": str(item.get("specs") or "").strip()[:255],
                "note": str(item.get("note") or "").strip(),
            }
        )

    if not normalized_parts:
        return None

    currency = str(raw_build.get("currency") or "USD").strip().upper() or "USD"
    normalized = {
        "build_name": (
            str(raw_build.get("build_name") or "Recommended PC Build").strip()
            or "Recommended PC Build"
        )[:160],
        "currency": currency[:10],
        "use_case": (
            str(raw_build.get("use_case") or "General / Gaming").strip()
            or "General / Gaming"
        )[:120],
        "total_price": 0.0,
        "estimated_wattage": _parse_wattage(raw_build.get("estimated_wattage")),
        "compatibility_status": str(raw_build.get("compatibility_status") or "unknown")
        .strip()
        .lower(),
        "compatibility_notes": str(raw_build.get("compatibility_notes") or "").strip(),
        "parts": normalized_parts,
    }
    return evaluate_build_compatibility(normalized)


def parse_advisor_response(raw_text: str) -> tuple[str, dict[str, Any] | None]:
    """Strip <build_json> blocks from advisor output and return clean text + build dict."""
    text = raw_text or ""
    blocks = _BUILD_BLOCK_PATTERN.findall(text)
    visible_text = _BUILD_BLOCK_PATTERN.sub("", text)
    visible_text = _EXCESS_BLANK_LINES.sub("\n\n", visible_text).strip()

    if not blocks:
        return visible_text, None

    for block in reversed(blocks):
        decoded = _decode_json_block(block)
        if decoded is not None:
            normalized = _normalize_build(decoded)
            if normalized is not None:
                return visible_text, normalized

    return visible_text, None


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    """Read an attribute or dictionary key uniformly across SDK types and test fakes."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def extract_grounding_sources(response: Any) -> list[dict[str, str]]:
    """Extract deduplicated Google Search grounding citations from a Gemini response."""
    candidates = _get_field(response, "candidates") or []
    if not candidates:
        return []

    metadata = _get_field(candidates[0], "grounding_metadata")
    chunks = _get_field(metadata, "grounding_chunks") or []

    sources: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for chunk in chunks:
        web = _get_field(chunk, "web")
        url = str(_get_field(web, "uri") or _get_field(web, "url") or "").strip()
        parsed_url = urlparse(url)
        if (
            not url
            or parsed_url.scheme.lower() not in {"http", "https"}
            or not parsed_url.netloc
            or url in seen_urls
        ):
            continue

        seen_urls.add(url)
        domain = str(_get_field(web, "domain") or "").strip()
        if not domain:
            domain = parsed_url.netloc

        title = str(_get_field(web, "title") or domain or url).strip()
        sources.append({"title": title, "url": url, "domain": domain})

    return sources
