import math
import re
from typing import Any

CORE_BUILD_CATEGORIES: tuple[str, ...] = (
    "CPU",
    "Motherboard",
    "RAM",
    "Storage",
    "PSU",
    "Case",
)

_CATEGORY_ALIASES: dict[str, str] = {
    "cpu": "CPU",
    "processor": "CPU",
    "cooler": "Cooler",
    "cpu cooler": "Cooler",
    "air cooler": "Cooler",
    "liquid cooler": "Cooler",
    "aio": "Cooler",
    "motherboard": "Motherboard",
    "mobo": "Motherboard",
    "mainboard": "Motherboard",
    "ram": "RAM",
    "memory": "RAM",
    "storage": "Storage",
    "ssd": "Storage",
    "nvme": "Storage",
    "hdd": "Storage",
    "gpu": "GPU",
    "graphics card": "GPU",
    "video card": "GPU",
    "vga": "GPU",
    "case": "Case",
    "chassis": "Case",
    "tower": "Case",
    "psu": "PSU",
    "power supply": "PSU",
}

_STATUS_RANK: dict[str, int] = {
    "unknown": 0,
    "compatible": 1,
    "warning": 2,
    "incompatible": 3,
}

_WATTAGE_PATTERN = re.compile(r"\b(\d{3,4})\s*w\b", re.IGNORECASE)


def normalize_category(raw_category: Any) -> str:
    """Map common hardware category aliases to canonical display names."""
    cleaned = str(raw_category or "").strip()
    if not cleaned:
        return "Other"
    return _CATEGORY_ALIASES.get(cleaned.lower(), cleaned)


def _to_non_negative_float(value: Any) -> float:
    """Safely coerce a numeric value into a finite non-negative float."""
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(numeric):
        return 0.0
    return max(0.0, numeric)


def _to_non_negative_int(value: Any) -> int:
    """Safely coerce a numeric value or string like '450W' into a non-negative int."""
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(round(value))) if math.isfinite(value) else 0
    if isinstance(value, str):
        match = re.search(r"-?\d+(?:\.\d+)?", value)
        if match:
            try:
                numeric = float(match.group(0))
            except ValueError:
                return 0
            return max(0, int(round(numeric))) if math.isfinite(numeric) else 0
    return 0


def extract_psu_wattage(parts: list[dict[str, Any]]) -> int | None:
    """Extract PSU wattage rating in watts from the PSU part name, falling back to specs."""
    for part in parts:
        if normalize_category(part.get("category")) != "PSU":
            continue
        name_matches = [int(m) for m in _WATTAGE_PATTERN.findall(str(part.get("name") or ""))]
        if name_matches:
            return max(name_matches)
        spec_matches = [int(m) for m in _WATTAGE_PATTERN.findall(str(part.get("specs") or ""))]
        if spec_matches:
            return max(spec_matches)
    return None


def _raise_status(current: str, candidate: str) -> str:
    """Return the stricter compatibility status without downgrading existing errors."""
    if _STATUS_RANK.get(candidate, 0) > _STATUS_RANK.get(current, 0):
        return candidate
    return current


def evaluate_build_compatibility(build: dict[str, Any]) -> dict[str, Any]:
    """Verify total price, core part presence, and PSU wattage headroom server-side."""
    parts = list(build.get("parts") or [])
    total_price = round(sum(_to_non_negative_float(part.get("price")) for part in parts), 2)
    estimated_wattage = _to_non_negative_int(build.get("estimated_wattage"))

    raw_status = str(build.get("compatibility_status") or "unknown").strip().lower()
    status = raw_status if raw_status in _STATUS_RANK else "unknown"

    notes: list[str] = []
    existing_note = str(build.get("compatibility_notes") or "").strip()
    if existing_note:
        notes.append(existing_note)

    if parts:
        present_categories = {normalize_category(part.get("category")) for part in parts}
        missing = [cat for cat in CORE_BUILD_CATEGORIES if cat not in present_categories]
        if missing:
            status = _raise_status(status, "warning")
            missing_note = f"Missing core components: {', '.join(missing)}."
            if not any(missing_note in existing for existing in notes):
                notes.append(missing_note)

    psu_wattage = extract_psu_wattage(parts)
    if psu_wattage is not None and estimated_wattage > 0:
        recommended_min = math.ceil(estimated_wattage * 1.2)
        if psu_wattage < estimated_wattage:
            status = _raise_status(status, "incompatible")
            psu_note = (
                f"PSU wattage ({psu_wattage}W) is below estimated system load ({estimated_wattage}W)."
            )
        elif psu_wattage < recommended_min:
            status = _raise_status(status, "warning")
            psu_note = (
                f"PSU headroom is tight: {psu_wattage}W for ~{estimated_wattage}W load "
                f"(recommend at least {recommended_min}W for 20% headroom)."
            )
        else:
            headroom = psu_wattage - estimated_wattage
            psu_note = (
                f"{psu_wattage}W PSU provides {headroom}W headroom over ~{estimated_wattage}W load."
            )
        if not any(psu_note in existing for existing in notes):
            notes.append(psu_note)

    if status == "unknown" and parts:
        status = "compatible"

    deduped_notes = list(dict.fromkeys(note for note in notes if note))
    return {
        **build,
        "total_price": total_price,
        "estimated_wattage": estimated_wattage,
        "compatibility_status": status,
        "compatibility_notes": " ".join(deduped_notes),
    }
