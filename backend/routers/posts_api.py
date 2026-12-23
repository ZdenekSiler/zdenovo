"""REST API for blog posts CRUD operations."""

import json
import logging
import re
import uuid
from datetime import date as Date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from data.categories import categorize, load_categories
from data.posts import search_posts as _search_posts
from db import get_conn, row_to_dict
from rate_limit import limiter
from visitor import get_or_create_visitor, set_visitor_cookie

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api/posts", tags=["posts"])


# ─── Schemas ──────────────────────────────────────────────────────────────────

class Source(BaseModel):
    """External reference for a blog post."""
    title: str
    url: str
    summary: str


class PostIn(BaseModel):
    """Request body for creating or updating a post."""
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    tags: list[str] = Field(default_factory=list)
    content: str = Field(..., min_length=1)
    date: Date = Field(default_factory=Date.today)
    image: str | None = None
    sources: list[Source] = Field(default_factory=list)
    category: str | None = None


class PostOut(BaseModel):
    """Response body for a blog post."""
    slug: str
    title: str
    summary: str
    tags: list[str]
    content: str
    date: Date
    image: str | None = None
    reading_time: int | None = None
    sources: list[Source] = Field(default_factory=list)
    reactions: int = 0
    reactions_down: int = 0
    views: int = 0
    series_id: str | None = None
    series_order: int | None = None
    category: str | None = None


class SeriesAssignIn(BaseModel):
    """Request body for assigning a post to a series."""
    series_id: str | None = None
    series_order: int | None = None


class CategoryAssignIn(BaseModel):
    """Request body for assigning a post to a category."""
    category: str | None = None


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _slugify(title: str) -> str:
    """Convert a title to a URL-safe slug."""
    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    return slug[:80]


def _get_require_admin() -> Callable:
    """Lazy-load require_admin to avoid circular imports."""
    from routers.auth import require_admin
    return require_admin


# ─── Routes ───────────────────────────────────────────────────────────────────

@router.get("", response_model=list[PostOut])
def list_posts() -> list[PostOut]:
    """List all published posts (newest first)."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM posts ORDER BY date DESC"
        ).fetchall()
    return [row_to_dict(r) for r in rows]


@router.get("/search", response_model=list[PostOut])
def search_posts(q: str) -> list[PostOut]:
    """Full-text search over posts (title, summary, tags, content)."""
    return _search_posts(q)


@router.get("/{slug}", response_model=PostOut)
def get_post(slug: str) -> PostOut:
    """Get a single post by slug."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM posts WHERE slug = ?", (slug,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return row_to_dict(row)


@router.post("", response_model=PostOut, status_code=201)
def create_post(body: PostIn, _: None = Depends(_get_require_admin())) -> PostOut:
    """Create a new post (admin only)."""
    slug = _slugify(body.title)
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT slug FROM posts WHERE slug = ?", (slug,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail=f"Slug '{slug}' already exists")
        conn.execute(
            "INSERT INTO posts (slug, title, date, summary, tags, content, image, sources, category) VALUES (?,?,?,?,?,?,?,?,?)",
            (slug, body.title, body.date.isoformat(), body.summary, json.dumps(body.tags), body.content, body.image,
             json.dumps([s.model_dump() for s in body.sources]), body.category),
        )
    return {**body.model_dump(), "slug": slug}


@router.put("/{slug}", response_model=PostOut)
def update_post(slug: str, body: PostIn, _: None = Depends(_get_require_admin())) -> PostOut:
    """Update a post (admin only)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT slug FROM posts WHERE slug = ?", (slug,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Post not found")
        conn.execute(
            """UPDATE posts
               SET title=?, date=?, summary=?, tags=?, content=?, image=?, sources=?, category=?
               WHERE slug=?""",
            (body.title, body.date.isoformat(), body.summary, json.dumps(body.tags), body.content, body.image,
             json.dumps([s.model_dump() for s in body.sources]), body.category, slug),
        )
    return {**body.model_dump(), "slug": slug}


@router.delete("/{slug}", status_code=204)
def delete_post(slug: str, _: None = Depends(_get_require_admin())) -> None:
    """Delete a post (admin only)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM comments WHERE post_slug = ?", (slug,))
        result = conn.execute("DELETE FROM posts WHERE slug = ?", (slug,))
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Post not found")


@router.post("/{slug}/unpublish", status_code=204)
def unpublish_post(slug: str, _: None = Depends(_get_require_admin())) -> None:
    """Move a published post back to drafts (admin only)."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM posts WHERE slug = ?", (slug,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Post not found")
        post = row_to_dict(row)
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """INSERT INTO drafts (id, slug, title, date, summary, tags, content, image,
               generated_at, topic_id, status, sources)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', 'pending', ?)""",
            (str(uuid.uuid4()), post["slug"], post["title"], post["date"].isoformat(),
             post["summary"], json.dumps(post["tags"]), post["content"], post["image"], now,
             json.dumps(post.get("sources", []))),
        )
        conn.execute("DELETE FROM comments WHERE post_slug = ?", (slug,))
        conn.execute("DELETE FROM posts WHERE slug = ?", (slug,))


_REACTION_COLUMN = {"up": "reactions", "down": "reactions_down"}


def _cast_reaction(slug: str, direction: str, request: Request) -> HTMLResponse:
    """Record one visitor's vote (changing it if they already voted) and return the new count."""
    visitor, new_raw = get_or_create_visitor(request)
    column = _REACTION_COLUMN[direction]
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM posts WHERE slug = ?", (slug,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Post not found")
        prev = conn.execute(
            "SELECT direction FROM post_reactions WHERE post_slug = ? AND visitor_key = ?",
            (slug, visitor),
        ).fetchone()
        prev_direction = prev["direction"] if prev else None
        if prev_direction != direction:
            conn.execute(
                """INSERT INTO post_reactions (post_slug, visitor_key, direction, created_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(post_slug, visitor_key)
                   DO UPDATE SET direction = excluded.direction, created_at = excluded.created_at""",
                (slug, visitor, direction, datetime.now(timezone.utc).isoformat()),
            )
            # Adjust the cached totals incrementally so counts from before this table existed survive.
            conn.execute(f"UPDATE posts SET {column} = {column} + 1 WHERE slug = ?", (slug,))
            if prev_direction:
                old_column = _REACTION_COLUMN[prev_direction]
                conn.execute(f"UPDATE posts SET {old_column} = {old_column} - 1 WHERE slug = ?", (slug,))
        count = conn.execute(f"SELECT {column} FROM posts WHERE slug = ?", (slug,)).fetchone()[column]
    response = HTMLResponse(content=str(count))
    set_visitor_cookie(response, new_raw)
    return response


@router.post("/{slug}/react", response_class=HTMLResponse)
@limiter.limit("3/minute")
def react_to_post(slug: str, request: Request) -> HTMLResponse:
    """Thumbs-up reaction: one vote per anonymous visitor (rate limited). Returns the count for HTMX."""
    return _cast_reaction(slug, "up", request)


@router.post("/{slug}/react-down", response_class=HTMLResponse)
@limiter.limit("3/minute")
def react_down_to_post(slug: str, request: Request) -> HTMLResponse:
    """Thumbs-down reaction: one vote per anonymous visitor (rate limited). Returns the count for HTMX."""
    return _cast_reaction(slug, "down", request)


@router.patch("/{slug}/series", status_code=204)
def assign_post_series(
    slug: str, body: SeriesAssignIn, _: None = Depends(_get_require_admin())
) -> None:
    """Assign or unassign a post's series (admin only)."""
    with get_conn() as conn:
        post = conn.execute("SELECT slug FROM posts WHERE slug = ?", (slug,)).fetchone()
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found")
        if body.series_id is not None:
            series = conn.execute(
                "SELECT id FROM series WHERE id = ?", (body.series_id,)
            ).fetchone()
            if series is None:
                raise HTTPException(status_code=404, detail="Series not found")
        conn.execute(
            "UPDATE posts SET series_id = ?, series_order = ? WHERE slug = ?",
            (body.series_id, body.series_order, slug),
        )


@router.patch("/{slug}/category", status_code=204)
def assign_post_category(
    slug: str, body: CategoryAssignIn, _: None = Depends(_get_require_admin())
) -> None:
    """Assign or unassign a post's category (admin only)."""
    if body.category is not None:
        valid_ids = {c["id"] for c in load_categories()}
        if body.category not in valid_ids:
            raise HTTPException(status_code=422, detail=f"Unknown category '{body.category}'")
    with get_conn() as conn:
        post = conn.execute("SELECT slug FROM posts WHERE slug = ?", (slug,)).fetchone()
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found")
        conn.execute("UPDATE posts SET category = ? WHERE slug = ?", (body.category, slug))


@router.post("/categorize-all")
def categorize_all_posts(_: None = Depends(_get_require_admin())) -> dict:
    """Auto-assign a category to every post that doesn't have one yet, using the same
    tag-overlap heuristic as topic discovery (admin only). Only ever touches posts with
    category IS NULL, so it never clobbers a manual assignment made via PATCH — safe to
    re-run any time to pick up newly-published, still-uncategorized posts."""
    categories = load_categories()
    with get_conn() as conn:
        rows = conn.execute("SELECT slug, tags FROM posts WHERE category IS NULL").fetchall()
        uncategorized_posts = [(row["slug"], json.loads(row["tags"])) for row in rows]
        categorized = 0
        for post_slug, tags in uncategorized_posts:
            cat_id = categorize(tags, categories)
            if cat_id:
                conn.execute("UPDATE posts SET category = ? WHERE slug = ?", (cat_id, post_slug))
                categorized += 1
        total = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    return {
        "total": total,
        "categorized": categorized,
        "uncategorized": len(uncategorized_posts) - categorized,
    }
