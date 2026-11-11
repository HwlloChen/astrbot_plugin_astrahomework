"""Safe, actionable processing error formatting."""

import re
from urllib.parse import urlsplit, urlunsplit


def sanitize_error(value, config=None, *, limit=1000):
    """Redact credentials and capabilities from diagnostics.

    Args:
        value: Error or traceback text.
        config: Plugin configuration, possibly malformed.
        limit: Maximum output length; None preserves the complete traceback.

    Returns:
        Sanitized diagnostic text.
    """
    text = str(value)
    config = config if hasattr(config, "get") else {}
    entries = config.get("classes")
    secrets = [config.get("api_token")]
    if isinstance(entries, (list, tuple)):
        secrets.extend(
            entry.get("token") for entry in entries if isinstance(entry, dict)
        )
    for secret in sorted(
        (secret for secret in secrets if isinstance(secret, str) and secret.strip()),
        key=len,
        reverse=True,
    ):
        text = text.replace(secret, "[REDACTED]")
        text = text.replace(secret.strip(), "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(
        r"(?i)(api[_-]?(?:key|token)\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", text
    )
    text = re.sub(
        r"https?://[^\s\]\[(){}<>]+", lambda match: _safe_url(match.group()), text
    )
    text = re.sub(r"(?i)(/share/)[^/\s?#\"'<>]+", r"\1[REDACTED]", text)
    return text if limit is None else text[:limit]


def _safe_url(value):
    """Remove URL credentials, capability paths, queries, and fragments.

    Args:
        value: URL found in diagnostic text.

    Returns:
        Redacted URL or a placeholder for malformed URLs.
    """
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        if parts.port:
            host += f":{parts.port}"
        path = re.sub(r"(?i)(/share/)[^/]+", r"\1[REDACTED]", parts.path)
        return urlunsplit(
            (parts.scheme, host, path, "[REDACTED]" if parts.query else "", "")
        )
    except ValueError:
        return "[REDACTED_URL]"


def format_processing_error(stage, exc, config=None, batch=None):
    """Create a sanitized error including processing context.

    Args:
        stage: Processing or delivery stage.
        exc: Original exception (never wrapped).
        config: Plugin configuration used for redaction.
        batch: Optional batch index, total, and page range.

    Returns:
        Actionable diagnostic including the original exception type.
    """
    location = f", batch {batch}" if batch is not None else ""
    reason = sanitize_error(exc, config)
    if not reason.strip():
        reason = (
            "Operation timed out"
            if isinstance(exc, TimeoutError)
            else "No error message provided"
        )
    return sanitize_error(f"{stage}{location}: {type(exc).__name__}: {reason}", config)
