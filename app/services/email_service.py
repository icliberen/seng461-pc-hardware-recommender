import smtplib
from collections.abc import Mapping
from typing import Any

from flask import current_app
from flask_mail import Message

from app.extensions import mail


class EmailDeliveryError(RuntimeError):
    """Raised when SMTP email delivery fails."""


def _sanitize_header(value: Any) -> str:
    """Strip CR/LF characters from email header fields."""
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()


def format_build_summary_text(build: Mapping[str, Any]) -> str:
    """Format a PC build dictionary into a clean plain-text email summary."""
    build_name = build.get("name") or build.get("build_name") or "Recommended PC Build"
    currency = str(build.get("currency") or "USD").upper()
    use_case = build.get("use_case") or "General / Gaming"
    total_price = float(build.get("total_price") or 0.0)
    wattage = int(build.get("estimated_wattage") or 0)
    status = str(build.get("compatibility_status") or "unknown").upper()
    notes = str(build.get("compatibility_notes") or "").strip()

    lines = [
        f"AI PC Hardware Advisor — {build_name}",
        f"Use Case: {use_case}",
        f"Compatibility: {status}",
        f"Estimated Load: {wattage}W",
        "",
        "Parts List:",
    ]

    for part in build.get("parts") or []:
        category = part.get("category") or "Part"
        name = part.get("name") or "Component"
        price = float(part.get("price") or 0.0)
        specs = str(part.get("specs") or "").strip()
        spec_suffix = f" ({specs})" if specs else ""
        lines.append(f"- [{category}] {name}{spec_suffix}: {currency} {price:.2f}")

    lines.extend(["", f"Verified Total Price: {currency} {total_price:.2f}"])
    if notes:
        lines.append(f"Compatibility Notes: {notes}")
    return "\n".join(lines)


def send_build_summary_email(recipient: str, build: Mapping[str, Any]) -> dict[str, Any]:
    """Send a build summary via SMTP or log a safe console preview when unconfigured."""
    safe_recipient = _sanitize_header(recipient)
    build_name = _sanitize_header(
        build.get("name") or build.get("build_name") or "Recommended PC Build"
    )
    body = format_build_summary_text(build)

    mail_server = str(current_app.config.get("MAIL_SERVER") or "").strip()
    suppress = bool(current_app.config.get("MAIL_SUPPRESS_SEND"))

    if mail_server and not suppress:
        msg = Message(
            subject=f"PC Build Summary: {build_name}",
            recipients=[safe_recipient],
            body=body,
        )
        try:
            mail.send(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailDeliveryError(f"Failed to send email: {exc}") from exc
        return {
            "delivered": True,
            "mode": "smtp",
            "recipient": safe_recipient,
            "preview": body,
        }

    current_app.logger.info("Console Email Fallback to %s:\n%s", safe_recipient, body)
    return {
        "delivered": True,
        "mode": "console",
        "recipient": safe_recipient,
        "preview": body,
    }
