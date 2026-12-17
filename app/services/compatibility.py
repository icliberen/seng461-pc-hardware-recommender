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


def extract_psu_wattage(parts: list[dict[str, Any]]) -> int | None:
    """Extract PSU wattage rating in watts from the PSU part name or specs."""
    for part in parts:
        if normalize_category(part.get("category")) != "PSU":
            continue
        combined = f"{part.get('name', '')} {part.get('specs', '')}"
        match = _WATTAGE_PATTERN.search(combined)
        if match:
            return int(match.group(1))
    return None


def _raise_status(current: str, candidate: str) -> str:
    """Return the stricter compatibility status without downgrading existing errors."""
    if _STATUS_RANK.get(candidate, 0) > _STATUS_RANK.get(current, 0):
        return candidate
    return current


def evaluate_build_compatibility(build: dict[str, Any]) -> dict[str, Any]:
    """Verify total price, core part presence, and PSU wattage headroom server-side."""
    parts = list(build.get("parts") or [])
    total_price = round(sum(float(part.get("price", 0.0) or 0.0) for part in parts), 2)
    estimated_wattage = max(0, int(build.get("estimated_wattage", 0) or 0))

    raw_status = str(build.get("compatibility_status") or "unknown").strip().lower()
    status = raw_status if raw_status in _STATUS_RANK else "unknown"

    notes: list[str] = []
    existing_note = str(build.get("compatibility_notes") or "").strip()
    if existing_note:
        notes.append(existing_note)

    present_categories = {normalize_category(part.get("category")) for part in parts}
    missing = [cat for cat in CORE_BUILD_CATEGORIES if cat not in present_categories]
    if missing:
        status = _raise_status(status, "warning")
        missing_note = f"Missing core components: {', '.join(missing)}."
        if not any(missing_note in existing for existing in notes):
            notes.append(missing_note)

    psu_wattage = extract_psu_wattage(parts)
    if psu_wattage is not None and estimated_wattage > 0:
        recommended_min = int(estimated_wattage * 1.2)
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
