import sqlite3

import pytest

from app import BASE_DIR, app as flask_app


@pytest.fixture()
def client(tmp_path):
    """Create a test client with an isolated SQLite database."""
    database = tmp_path / "test_blog.db"
    old_database = flask_app.config["DATABASE"]
    flask_app.config.update(TESTING=True, DATABASE=database)

    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys = ON")
    with open(BASE_DIR / "schema.sql", encoding="utf-8") as schema_file:
        db.executescript(schema_file.read())
    db.commit()
    db.close()

    with flask_app.test_client() as test_client:
        yield test_client

    flask_app.config["DATABASE"] = old_database


def test_index_and_search(client):
    """The index page should show seeded posts and support text search."""
    response = client.get("/")
    assert response.status_code == 200
    assert "Первый пост" in response.get_data(as_text=True)

    search_response = client.get("/?q=теги")
    assert search_response.status_code == 200
    assert "Как устроены теги" in search_response.get_data(as_text=True)


def test_create_post_with_tags(client):
    """A submitted post should be saved with category and tags."""
    response = client.post(
        "/post/create",
        data={
            "title": "Новая статья о Flask",
            "content": "Достаточно длинный текст новой учебной статьи.",
            "category_id": "3",
            "tags": "flask, тестирование",
            "published": "on",
        },
        follow_redirects=True,
    )

    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Новая статья о Flask" in page
    assert "#тестирование" in page


def test_feed_sitemap_and_export(client):
    """Service endpoints should return expected formats."""
    rss_response = client.get("/rss")
    assert rss_response.status_code == 200
    assert rss_response.mimetype == "application/rss+xml"

    sitemap_response = client.get("/sitemap.xml")
    assert sitemap_response.status_code == 200
    assert sitemap_response.mimetype == "application/xml"

    export_response = client.get("/export.csv")
    assert export_response.status_code == 200
    assert "text/csv" in export_response.content_type
