"""Fail-closed class identities, credentials and recipient selection."""

import hmac
from collections import Counter

from .state import DEFAULT_OPTIONS

# Fixed key for constant-time credential comparison; not a secret by itself.
_COMPARE_KEY = b"astrbot_plugin_astrahomework/credential"


def class_credentials(config):
    """Any malformed/ambiguous class disables the registry; never use api_token.

    Names and tokens are stripped before uniqueness checks. Names are stable,
    case-sensitive identities, not editable display aliases. Tokens are printable
    ASCII without internal whitespace (safe for HTTP Authorization headers).
    """
    entries = config.get("classes", [])
    if not isinstance(entries, list):
        return {}
    credentials = {}
    tokens = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return {}
        name, token = entry.get("class_name"), entry.get("token")
        if not isinstance(name, str) or not isinstance(token, str):
            return {}
        name, token = name.strip(), token.strip()
        if (
            not name
            or not token
            or name in credentials
            or token in tokens
            or any(ord(c) < 33 or ord(c) > 126 for c in token)
        ):
            return {}
        credentials[name] = token
        tokens.add(token)
    return credentials


def authenticated_class(config, authorization):
    """Return the class owning this bearer credential, or None.

    Compares fixed-length digests so neither the token length nor its content
    leaks through comparison timing. Only printable ASCII headers are accepted;
    any malformed class registry fails closed (see class_credentials).

    Args:
        config: Plugin configuration.
        authorization: Raw ``Authorization`` header value.

    Returns:
        The matching class name, or None when unauthenticated.
    """
    if not isinstance(authorization, str) or not authorization.isascii():
        return None
    provided = hmac.digest(_COMPARE_KEY, authorization.encode(), "sha256")
    for name, token in class_credentials(config).items():
        expected = hmac.digest(_COMPARE_KEY, f"Bearer {token}".encode(), "sha256")
        if hmac.compare_digest(provided, expected):
            return name
    return None


def matching_groups(config, class_name, *, enabled_only=True):
    """Duplicate UMOs are denied altogether, even across different classes."""
    if not isinstance(class_name, str) or class_name not in class_credentials(config):
        return []
    configured = config.get("groups", [])
    if not isinstance(configured, list):
        return []
    counts = Counter(
        g.get("umo")
        for g in configured
        if isinstance(g, dict) and isinstance(g.get("umo"), str)
    )
    return [
        {**DEFAULT_OPTIONS, **g}
        for g in configured
        if isinstance(g, dict)
        and isinstance(g.get("umo"), str)
        and g["umo"].strip()
        and counts[g["umo"]] == 1
        and g.get("class_name") == class_name
        and (not enabled_only or g.get("enabled") is True)
    ]


def refresh_class_options(config):
    """Dashboard reads config.schema at runtime; save triggers plugin reload.

    Do not rewrite the on-disk schema or patch core/dashboard code. Unsaved
    class edits cannot update another template's options; save/reopen first.
    """
    schema = getattr(config, "schema", None)
    if isinstance(schema, dict):
        field = (
            schema.get("groups", {})
            .get("templates", {})
            .get("group", {})
            .get("items", {})
            .get("class_name")
        )
        if isinstance(field, dict):
            field["options"] = ["", *class_credentials(config)]
