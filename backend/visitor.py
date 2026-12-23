"""Anonymous visitor identity for post reactions.

A random cookie identifies a browser. Only its SHA-256 hash reaches the database, so a leaked
DB cannot be replayed as a cookie, and no IP address or user agent is stored.
"""

import hashlib
import os
import secrets

from fastapi import Request
from fastapi.responses import Response

from db import get_conn

COOKIE_NAME = "zdn_visitor"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # one year


def hash_visitor(raw: str) -> str:
    """Return the database key for a raw cookie value."""
    return hashlib.sha256(raw.encode()).hexdigest()


def get_or_create_visitor(request: Request) -> tuple[str, str | None]:
    """Return (visitor_key, new_raw_cookie). new_raw_cookie is set only for first-time visitors."""
    raw = request.cookies.get(COOKIE_NAME)
    if raw and len(raw) >= 20:
        return hash_visitor(raw), None
    raw = secrets.token_urlsafe(24)
    return hash_visitor(raw), raw


def set_visitor_cookie(response: Response, raw: str | None) -> None:
    """Attach the visitor cookie when a new one was minted."""
    if raw is None:
        return
    response.set_cookie(
        COOKIE_NAME,
        raw,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=os.getenv("HTTPS_ONLY", "False").lower() == "true",
    )


def get_user_vote(request: Request, slug: str) -> str | None:
    """Return 'up', 'down' or None for the current visitor on this post."""
    raw = request.cookies.get(COOKIE_NAME)
    if not raw or len(raw) < 20:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT direction FROM post_reactions WHERE post_slug = ? AND visitor_key = ?",
            (slug, hash_visitor(raw)),
        ).fetchone()
    return row["direction"] if row else None
