import pytest


# ── GET /api/posts ────────────────────────────────────────────────────────────

def test_list_posts_returns_200(client):
    r = client.get("/api/posts")
    assert r.status_code == 200


def test_list_posts_returns_three_seed_posts(client):
    r = client.get("/api/posts")
    assert len(r.json()) == 3


def test_list_posts_sorted_newest_first(client):
    r = client.get("/api/posts")
    dates = [p["date"] for p in r.json()]
    assert dates == sorted(dates, reverse=True)


# ── GET /api/posts/{slug} ─────────────────────────────────────────────────────

def test_get_post_returns_correct_slug(client):
    r = client.get("/api/posts/htmx-is-enough")
    assert r.status_code == 200
    assert r.json()["slug"] == "htmx-is-enough"


def test_get_post_missing_returns_404(client):
    r = client.get("/api/posts/no-such-post")
    assert r.status_code == 404


# ── POST /api/posts ───────────────────────────────────────────────────────────

_NEW_POST = {
    "title": "Hello World",
    "summary": "A test post.",
    "tags": ["test"],
    "content": "Body content here.",
}


def test_post_response_includes_image_field(client):
    r = client.get("/api/posts/htmx-is-enough")
    assert "image" in r.json()


def test_seed_post_has_image(client):
    r = client.get("/api/posts/htmx-is-enough")
    assert r.json()["image"] is not None


def test_create_post_with_image(admin_client):
    r = admin_client.post("/api/posts", json={**_NEW_POST, "title": "Image Post", "image": "https://example.com/img.jpg"})
    assert r.status_code == 201
    assert r.json()["image"] == "https://example.com/img.jpg"


def test_create_post_without_image_defaults_null(admin_client):
    r = admin_client.post("/api/posts", json=_NEW_POST)
    assert r.status_code == 201
    assert r.json()["image"] is None


def test_update_post_sets_image(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    r = admin_client.put("/api/posts/hello-world", json={**_NEW_POST, "image": "https://example.com/new.jpg"})
    assert r.status_code == 200
    assert r.json()["image"] == "https://example.com/new.jpg"


def test_create_post_returns_201(admin_client):
    r = admin_client.post("/api/posts", json=_NEW_POST)
    assert r.status_code == 201


def test_create_post_slug_derived_from_title(admin_client):
    r = admin_client.post("/api/posts", json=_NEW_POST)
    assert r.json()["slug"] == "hello-world"


def test_create_post_duplicate_returns_409(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    r = admin_client.post("/api/posts", json=_NEW_POST)
    assert r.status_code == 409


def test_create_post_missing_title_returns_422(admin_client):
    r = admin_client.post("/api/posts", json={"summary": "x", "content": "x"})
    assert r.status_code == 422


def test_create_post_requires_admin(client):
    r = client.post("/api/posts", json=_NEW_POST, follow_redirects=False)
    assert r.status_code == 303


# ── PUT /api/posts/{slug} ─────────────────────────────────────────────────────

def test_update_post_returns_200(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    r = admin_client.put("/api/posts/hello-world", json={**_NEW_POST, "summary": "Updated."})
    assert r.status_code == 200
    assert r.json()["summary"] == "Updated."


def test_update_post_missing_returns_404(admin_client):
    r = admin_client.put("/api/posts/no-such-post", json=_NEW_POST)
    assert r.status_code == 404


# ── DELETE /api/posts/{slug} ──────────────────────────────────────────────────

def test_delete_post_returns_204(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    r = admin_client.delete("/api/posts/hello-world")
    assert r.status_code == 204


def test_delete_post_removes_it(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    admin_client.delete("/api/posts/hello-world")
    r = admin_client.get("/api/posts/hello-world")
    assert r.status_code == 404


def test_delete_post_missing_returns_404(admin_client):
    r = admin_client.delete("/api/posts/no-such-post")
    assert r.status_code == 404


# ── POST /api/posts/{slug}/unpublish ─────────────────────────────────────────

def test_unpublish_returns_204(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    r = admin_client.post("/api/posts/hello-world/unpublish")
    assert r.status_code == 204


def test_unpublish_removes_from_posts(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    admin_client.post("/api/posts/hello-world/unpublish")
    r = admin_client.get("/api/posts/hello-world")
    assert r.status_code == 404


def test_unpublish_creates_pending_draft(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    admin_client.post("/api/posts/hello-world/unpublish")
    drafts = admin_client.get("/api/drafts").json()
    assert any(d["slug"] == "hello-world" and d["status"] == "pending" for d in drafts)


def test_unpublish_preserves_title_and_content(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    admin_client.post("/api/posts/hello-world/unpublish")
    drafts = admin_client.get("/api/drafts").json()
    draft = next(d for d in drafts if d["slug"] == "hello-world")
    assert draft["title"] == _NEW_POST["title"]
    assert draft["content"] == _NEW_POST["content"]


def test_unpublish_removes_comments(admin_client):
    admin_client.post("/api/posts", json=_NEW_POST)
    admin_client.post("/api/comments", json={"post_slug": "hello-world", "author": "X", "body": "hi"})
    admin_client.post("/api/posts/hello-world/unpublish")
    comments = admin_client.get("/api/comments?post_slug=hello-world").json()
    assert comments == []


def test_unpublish_not_found_returns_404(admin_client):
    r = admin_client.post("/api/posts/no-such-post/unpublish")
    assert r.status_code == 404


# ── Reactions ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def _fresh_limiter():
    """Reaction routes share one per-IP bucket; reset it so tests don't starve each other."""
    from rate_limit import limiter
    limiter.reset()
    yield


def _new_visitor(client):
    """Forget the cookie so the next request comes from a brand-new anonymous visitor."""
    client.cookies.clear()


def test_react_up_sets_visitor_cookie(client, _fresh_limiter):
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.status_code == 200
    assert "zdn_visitor" in r.cookies


def test_react_up_same_visitor_counts_once(client, _fresh_limiter):
    client.post("/api/posts/htmx-is-enough/react")
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.text == "1"


def test_react_switch_up_to_down_moves_the_vote(client, _fresh_limiter):
    client.post("/api/posts/htmx-is-enough/react")
    r_down = client.post("/api/posts/htmx-is-enough/react-down")
    assert r_down.text == "1"
    r_up = client.post("/api/posts/htmx-is-enough/react")
    assert r_up.text == "1"
    page = client.get("/blog/htmx-is-enough").text
    assert 'id="react-up-btn"' in page and 'id="react-down-btn"' in page


def test_react_different_visitors_are_counted_separately(client, _fresh_limiter):
    client.post("/api/posts/htmx-is-enough/react")
    _new_visitor(client)
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.text == "2"


def test_react_keeps_counts_from_before_the_reactions_table(client, test_db, _fresh_limiter):
    import sqlite3
    with sqlite3.connect(test_db) as conn:
        conn.execute("UPDATE posts SET reactions = 5 WHERE slug = 'htmx-is-enough'")
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.text == "6"


def test_react_stores_no_ip_or_user_agent(client, test_db, _fresh_limiter):
    import sqlite3
    client.post("/api/posts/htmx-is-enough/react")
    with sqlite3.connect(test_db) as conn:
        cols = [row[1] for row in conn.execute("PRAGMA table_info(post_reactions)")]
        key = conn.execute("SELECT visitor_key FROM post_reactions").fetchone()[0]
    assert cols == ["post_slug", "visitor_key", "direction", "created_at"]
    assert len(key) == 64  # SHA-256 hex, not the raw cookie value


def test_post_page_marks_current_vote(client, _fresh_limiter):
    client.post("/api/posts/htmx-is-enough/react-down")
    page = client.get("/blog/htmx-is-enough").text
    assert 'id="react-down-btn"' in page
    assert "reacted" in page.split('id="react-down-btn"')[1].split(">")[0]
    assert "reacted" not in page.split('id="react-up-btn"')[1].split(">")[0]


def test_react_up_increments_count(client):
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.status_code == 200
    assert r.text == "1"

def test_react_up_returns_plain_text_not_json(client):
    r = client.post("/api/posts/htmx-is-enough/react")
    assert r.headers["content-type"].startswith("text/html")
    assert r.text.strip().isdigit()

def test_react_up_missing_post_returns_404(client):
    r = client.post("/api/posts/no-such/react")
    assert r.status_code == 404

def test_react_down_increments_count(client):
    r = client.post("/api/posts/htmx-is-enough/react-down")
    assert r.status_code == 200
    assert r.text == "1"

def test_react_down_returns_plain_text_not_json(client):
    r = client.post("/api/posts/htmx-is-enough/react-down")
    assert r.headers["content-type"].startswith("text/html")
    assert r.text.strip().isdigit()

def test_react_down_missing_post_returns_404(client):
    r = client.post("/api/posts/no-such/react-down")
    assert r.status_code == 404

def test_react_up_and_down_are_independent(client, _fresh_limiter):
    # Different visitors' up and down votes are separate counters
    up = int(client.post("/api/posts/htmx-is-enough/react").text)
    _new_visitor(client)
    down = int(client.post("/api/posts/htmx-is-enough/react-down").text)
    assert up == 1
    assert down == 1


# ── GET /api/posts/search ─────────────────────────────────────────────────────

def test_search_returns_matching_posts_by_title(client):
    r = client.get("/api/posts/search?q=HTMX")
    assert r.status_code == 200
    slugs = [p["slug"] for p in r.json()]
    assert "htmx-is-enough" in slugs

def test_search_returns_matching_posts_by_content(client):
    r = client.get("/api/posts/search?q=python")
    assert r.status_code == 200
    assert len(r.json()) > 0

def test_search_returns_matching_posts_by_tag(client):
    r = client.get("/api/posts/search?q=tooling")
    assert r.status_code == 200
    # "tooling" is a tag on the type-hints seed post
    assert any(p["slug"] == "why-i-switched-to-type-hints" for p in r.json())

def test_search_empty_query_returns_empty_list(client):
    r = client.get("/api/posts/search?q=")
    assert r.status_code == 200
    assert r.json() == []

def test_search_whitespace_query_returns_empty_list(client):
    r = client.get("/api/posts/search?q=   ")
    assert r.status_code == 200
    assert r.json() == []

def test_search_sanitizes_fts5_special_characters(client):
    # A query with FTS5 operator chars should not crash the endpoint
    r = client.get('/api/posts/search?q=python"*^()')
    assert r.status_code == 200

def test_search_respects_limit_of_10(client):
    import json
    from db import get_conn
    # Insert 15 posts all matching "uniqueterm"
    with get_conn() as conn:
        for i in range(15):
            conn.execute(
                "INSERT INTO posts (slug, title, date, summary, tags, content) VALUES (?,?,?,?,?,?)",
                (f"limit-test-{i}", f"Title {i}", "2026-01-01", "Sum", json.dumps([]), "uniqueterm content"),
            )
    r = client.get("/api/posts/search?q=uniqueterm")
    assert r.status_code == 200
    assert len(r.json()) <= 10

def test_search_results_are_json_post_objects(client):
    r = client.get("/api/posts/search?q=HTMX")
    assert r.status_code == 200
    results = r.json()
    assert len(results) > 0
    assert "slug" in results[0]
    assert "title" in results[0]
    assert "date" in results[0]


# ── PATCH /api/posts/{slug}/category ──────────────────────────────────────────

def test_post_response_includes_category_field(client):
    r = client.get("/api/posts/htmx-is-enough")
    assert r.json()["category"] is None


def test_assign_post_category_sets_category(admin_client):
    r = admin_client.patch("/api/posts/htmx-is-enough/category", json={"category": "deploy-devops-war-stories"})
    assert r.status_code == 204
    assert admin_client.get("/api/posts/htmx-is-enough").json()["category"] == "deploy-devops-war-stories"


def test_assign_post_category_clears_with_null(admin_client):
    admin_client.patch("/api/posts/htmx-is-enough/category", json={"category": "deploy-devops-war-stories"})
    r = admin_client.patch("/api/posts/htmx-is-enough/category", json={"category": None})
    assert r.status_code == 204
    assert admin_client.get("/api/posts/htmx-is-enough").json()["category"] is None


def test_assign_post_category_missing_post_returns_404(admin_client):
    r = admin_client.patch("/api/posts/no-such-post/category", json={"category": "python-backend"})
    assert r.status_code == 404


def test_assign_post_category_unknown_id_returns_422(admin_client):
    r = admin_client.patch("/api/posts/htmx-is-enough/category", json={"category": "not-a-real-category"})
    assert r.status_code == 422


def test_assign_post_category_requires_admin(client):
    r = client.patch(
        "/api/posts/htmx-is-enough/category", json={"category": "python-backend"}, follow_redirects=False
    )
    assert r.status_code == 303


# ── POST /api/posts/categorize-all ────────────────────────────────────────────

def test_categorize_all_categorizes_seed_posts(admin_client):
    resp = admin_client.post("/api/posts/categorize-all")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 3
    assert data["categorized"] == 3
    assert data["uncategorized"] == 0
    posts = {p["slug"]: p["category"] for p in admin_client.get("/api/posts").json()}
    assert posts["why-i-switched-to-type-hints"] == "python-backend"
    assert posts["designing-with-subagents"] == "ai-agents-llm"
    assert posts["htmx-is-enough"] == "deploy-devops-war-stories"


def test_categorize_all_leaves_no_match_uncategorized(admin_client):
    admin_client.post("/api/posts", json={**_NEW_POST, "title": "Woodworking Tips", "tags": ["woodworking"]})
    resp = admin_client.post("/api/posts/categorize-all")
    data = resp.json()
    assert data["uncategorized"] == 1
    assert admin_client.get("/api/posts/woodworking-tips").json()["category"] is None


def test_categorize_all_never_overwrites_manual_assignment(admin_client):
    admin_client.patch("/api/posts/htmx-is-enough/category", json={"category": "python-backend"})
    admin_client.post("/api/posts/categorize-all")
    assert admin_client.get("/api/posts/htmx-is-enough").json()["category"] == "python-backend"


def test_categorize_all_is_idempotent(admin_client):
    admin_client.post("/api/posts/categorize-all")
    resp = admin_client.post("/api/posts/categorize-all")
    data = resp.json()
    assert data["categorized"] == 0
    assert data["uncategorized"] == 0


def test_categorize_all_requires_admin(client):
    r = client.post("/api/posts/categorize-all", follow_redirects=False)
    assert r.status_code == 303


# ── /admin/posts category filter + inline picker ──────────────────────────────

def test_admin_posts_shows_category_filter_pills(admin_client):
    r = admin_client.get("/admin/posts")
    assert r.status_code == 200
    assert b"Categorize all" in r.content
    assert b"category-picker" in r.content


def test_admin_posts_filters_by_category(admin_client):
    admin_client.patch("/api/posts/why-i-switched-to-type-hints/category", json={"category": "python-backend"})
    r = admin_client.get("/admin/posts?category=python-backend")
    html = r.content.decode()
    assert "Type Hints" in html
    assert "HTMX Is Enough" not in html


def test_admin_set_post_category_sets_it(admin_client):
    r = admin_client.post("/admin/posts/htmx-is-enough/category", data={"category": "deploy-devops-war-stories"})
    assert r.status_code == 200
    assert admin_client.get("/api/posts/htmx-is-enough").json()["category"] == "deploy-devops-war-stories"


def test_admin_set_post_category_clears_with_blank(admin_client):
    admin_client.post("/admin/posts/htmx-is-enough/category", data={"category": "deploy-devops-war-stories"})
    admin_client.post("/admin/posts/htmx-is-enough/category", data={"category": ""})
    assert admin_client.get("/api/posts/htmx-is-enough").json()["category"] is None


def test_admin_set_post_category_missing_post_returns_404(admin_client):
    r = admin_client.post("/admin/posts/no-such-post/category", data={"category": "python-backend"})
    assert r.status_code == 404


def test_admin_set_post_category_unknown_id_returns_422(admin_client):
    r = admin_client.post("/admin/posts/htmx-is-enough/category", data={"category": "not-a-real-category"})
    assert r.status_code == 422


def test_admin_set_post_category_requires_admin(client):
    r = client.post(
        "/admin/posts/htmx-is-enough/category", data={"category": "python-backend"}, follow_redirects=False
    )
    assert r.status_code == 303
