"""
mcp_server/auth.py
------------------
Who is calling. Each person in the household gets their own private
connector link:

    https://<host>/mcp/<their token>

configured in one environment variable:

    SMARTCART_MCP_USERS="scott:<token>,lauren:<token>"

The token in the link is the credential (Claude's and ChatGPT's custom
connectors both accept a link with no separate sign-in), so treat each link
like a password. Every person reaches the same household plan; the name is
only recorded on what they change. Remove or change one person's token to cut
off that link without touching anyone else's.

Tokens shorter than MIN_TOKEN_LENGTH are ignored, and an unset variable means
no one gets in: the endpoint answers 404 until it's deliberately configured.
"""

import hashlib
import hmac
import os

MIN_TOKEN_LENGTH = 32


def parse_users(raw: str | None) -> dict[str, str]:
    """'scott:abc,lauren:def' → {'abc': 'scott', 'def': 'lauren'} (token → name)."""
    users: dict[str, str] = {}
    for part in (raw or "").split(","):
        name, sep, token = part.strip().partition(":")
        name, token = name.strip(), token.strip()
        if sep and name and len(token) >= MIN_TOKEN_LENGTH:
            users[token] = name
    return users


def resolve_user(presented: str | None, users: dict[str, str] | None = None) -> str | None:
    """The person's name if ``presented`` is one of the configured tokens."""
    if users is None:
        users = parse_users(os.getenv("SMARTCART_MCP_USERS"))
    if not presented or not users:
        return None
    a = hashlib.sha256(presented.encode()).digest()
    found = None
    for token, name in users.items():
        # Hash both sides so every comparison is equal-length and constant-time.
        if hmac.compare_digest(a, hashlib.sha256(token.encode()).digest()):
            found = name
    return found
