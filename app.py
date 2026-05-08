import csv
import math
import os
import re
import sqlite3
from datetime import datetime, UTC
from io import StringIO
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from markupsafe import Markup, escape


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "database.db"
POSTS_PER_PAGE = 5


def create_app():
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
        DATABASE=DATABASE,
    )

    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject_navigation_data():
        """Make categories and tag cloud available in every template."""
        return {
            "nav_categories": get_categories_tree(),
            "tag_cloud": get_tag_cloud(),
            "current_year": datetime.now(UTC).year,
        }

    register_routes(app)
    register_error_handlers(app)
    return app

def get_db():
    """Return a SQLite connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    """Close the SQLite connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Recreate the database from schema.sql."""
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    with open(BASE_DIR / "schema.sql", encoding="utf-8") as schema_file:
        db.executescript(schema_file.read())
    db.commit()
    db.close()


def slugify(value):
    """Convert a title to a URL-friendly slug."""
    translit = {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "i",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "c",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
    value = "".join(translit.get(char, char) for char in value.lower())
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "post"


def markdownish(text):
    """Render safe, simple post text with paragraph and code block support."""
    escaped = escape(text).replace("\r\n", "\n")
    parts = re.split(r"(```.*?```)", str(escaped), flags=re.S)
    rendered_parts = []

    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            code = part.strip("`").strip()
            rendered_parts.append(f"<pre><code>{code}</code></pre>")
        else:
            paragraphs = [
                f"<p>{paragraph.replace(chr(10), '<br>')}</p>"
                for paragraph in part.split("\n\n")
                if paragraph.strip()
            ]
            rendered_parts.extend(paragraphs)
    return Markup("\n".join(rendered_parts))


def get_categories_tree():
    """Return categories with post counts for navigation."""
    rows = get_db().execute(
        """
        SELECT c.*, COUNT(p.id) AS post_count
        FROM categories AS c
        LEFT JOIN posts AS p ON p.category_id = c.id AND p.published = 1
        GROUP BY c.id
        ORDER BY c.parent_id IS NOT NULL, c.name
        """
    ).fetchall()
    return rows


def get_tag_cloud():
    """Return all tags with the number of published posts."""
    return get_db().execute(
        """
        SELECT t.id, t.name, COUNT(p.id) AS post_count
        FROM tags AS t
        LEFT JOIN post_tags AS pt ON pt.tag_id = t.id
        LEFT JOIN posts AS p ON p.id = pt.post_id AND p.published = 1
        GROUP BY t.id
        HAVING post_count > 0
        ORDER BY post_count DESC, t.name
        """
    ).fetchall()


def get_post_or_404(post_id, include_drafts=False):
    """Load a post by id or stop with 404."""
    sql = """
        SELECT p.*, c.name AS category_name, c.description AS category_description,
               c.parent_id AS category_parent_id
        FROM posts AS p
        LEFT JOIN categories AS c ON c.id = p.category_id
        WHERE p.id = ?
    """
    params = [post_id]
    if not include_drafts:
        sql += " AND p.published = 1"
    post = get_db().execute(sql, params).fetchone()
    if post is None:
        abort(404)
    return post


def get_post_tags(post_id):
    """Return tags attached to a post."""
    return get_db().execute(
        """
        SELECT t.*
        FROM tags AS t
        JOIN post_tags AS pt ON pt.tag_id = t.id
        WHERE pt.post_id = ?
        ORDER BY t.name
        """,
        (post_id,),
    ).fetchall()


def get_category_breadcrumbs(category_id):
    """Build breadcrumbs for a category using its parent chain."""
    breadcrumbs = []
    db = get_db()
    current_id = category_id

    while current_id:
        category = db.execute(
            "SELECT id, name, parent_id FROM categories WHERE id = ?",
            (current_id,),
        ).fetchone()
        if category is None:
            break
        breadcrumbs.append(category)
        current_id = category["parent_id"]

    return list(reversed(breadcrumbs))


def parse_tags(raw_tags):
    """Normalize a comma-separated tag string."""
    tags = []
    seen = set()
    for tag in raw_tags.split(","):
        normalized = re.sub(r"\s+", " ", tag.strip().lower())
        if normalized and normalized not in seen:
            tags.append(normalized[:40])
            seen.add(normalized)
    return tags


def validate_post_form(form):
    """Validate create/edit form data and return errors plus cleaned values."""
    title = form.get("title", "").strip()
    content = form.get("content", "").strip()
    category_id = form.get("category_id") or None
    published = 1 if form.get("published") == "on" else 0
    tag_names = parse_tags(form.get("tags", ""))
    errors = []

    if len(title) < 3:
        errors.append("Заголовок должен содержать минимум 3 символа.")
    if len(content) < 10:
        errors.append("Текст поста должен содержать минимум 10 символов.")
    if category_id:
        category = get_db().execute(
            "SELECT id FROM categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        if category is None:
            errors.append("Выбранная категория не существует.")

    return errors, {
        "title": title,
        "slug": slugify(title),
        "content": content,
        "category_id": category_id,
        "published": published,
        "tag_names": tag_names,
    }


def sync_post_tags(post_id, tag_names):
    """Replace a post tag set with the submitted tag names."""
    db = get_db()
    db.execute("DELETE FROM post_tags WHERE post_id = ?", (post_id,))
    for name in tag_names:
        db.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
        tag_id = db.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()[
            "id"
        ]
        db.execute(
            "INSERT OR IGNORE INTO post_tags (post_id, tag_id) VALUES (?, ?)",
            (post_id, tag_id),
        )


def register_routes(app):
    """Register all application routes."""

    @app.template_filter("markdownish")
    def markdownish_filter(text):
        return markdownish(text)

    @app.route("/")
    def index():
        """Show published posts with category filter, search and pagination."""
        page = max(request.args.get("page", 1, type=int), 1)
        query = request.args.get("q", "").strip()
        category_id = request.args.get("category", type=int)
        conditions = ["p.published = 1"]
        params = []

        if query:
            conditions.append("(p.title LIKE ? OR p.content LIKE ?)")
            like_query = f"%{query}%"
            params.extend([like_query, like_query])
        if category_id:
            conditions.append("p.category_id = ?")
            params.append(category_id)

        where_clause = " AND ".join(conditions)
        total = get_db().execute(
            f"SELECT COUNT(*) AS count FROM posts AS p WHERE {where_clause}",
            params,
        ).fetchone()["count"]
        pages = max(math.ceil(total / POSTS_PER_PAGE), 1)
        page = min(page, pages)
        offset = (page - 1) * POSTS_PER_PAGE

        posts = get_db().execute(
            f"""
            SELECT p.*, c.name AS category_name,
                   GROUP_CONCAT(t.name, ', ') AS tag_names
            FROM posts AS p
            LEFT JOIN categories AS c ON c.id = p.category_id
            LEFT JOIN post_tags AS pt ON pt.post_id = p.id
            LEFT JOIN tags AS t ON t.id = pt.tag_id
            WHERE {where_clause}
            GROUP BY p.id
            ORDER BY p.created_at DESC
            LIMIT ? OFFSET ?
            """,
            (*params, POSTS_PER_PAGE, offset),
        ).fetchall()
        selected_category = None
        breadcrumbs = []

        if category_id:
            selected_category = get_db().execute(
                "SELECT * FROM categories WHERE id = ?",
                (category_id,),
            ).fetchone()
            if selected_category is None:
                abort(404)
            breadcrumbs = get_category_breadcrumbs(category_id)

        return render_template(
            "index.html",
            posts=posts,
            page=page,
            pages=pages,
            query=query,
            category_id=category_id,
            selected_category=selected_category,
            breadcrumbs=breadcrumbs,
        )

    @app.route("/post/<int:post_id>-<slug>")
    def post_detail(post_id, slug):
        """Show a single published post."""
        post = get_post_or_404(post_id)
        tags = get_post_tags(post_id)
        breadcrumbs = (
            get_category_breadcrumbs(post["category_id"])
            if post["category_id"]
            else []
        )
        return render_template(
            "post_detail.html",
            post=post,
            tags=tags,
            breadcrumbs=breadcrumbs,
        )

    @app.route("/post/create", methods=("GET", "POST"))
    def create_post():
        """Create a new blog post."""
        categories = get_db().execute(
            "SELECT * FROM categories ORDER BY parent_id IS NOT NULL, name"
        ).fetchall()

        if request.method == "POST":
            errors, data = validate_post_form(request.form)
            if not errors:
                try:
                    cursor = get_db().execute(
                        """
                        INSERT INTO posts
                            (title, slug, content, category_id, published)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            data["title"],
                            data["slug"],
                            data["content"],
                            data["category_id"],
                            data["published"],
                        ),
                    )
                    sync_post_tags(cursor.lastrowid, data["tag_names"])
                    get_db().commit()
                    flash("Пост успешно создан.", "success")
                    return redirect(
                        url_for(
                            "post_detail",
                            post_id=cursor.lastrowid,
                            slug=data["slug"],
                        )
                    )
                except sqlite3.Error:
                    get_db().rollback()
                    flash("Не удалось сохранить пост. Попробуйте ещё раз.", "danger")
            for error in errors:
                flash(error, "danger")

        return render_template(
            "post_form.html",
            categories=categories,
            post=None,
            tag_string="",
            action="Создать",
        )

    @app.route("/post/<int:post_id>/edit", methods=("GET", "POST"))
    def edit_post(post_id):
        """Edit an existing post, including drafts."""
        post = get_post_or_404(post_id, include_drafts=True)
        categories = get_db().execute(
            "SELECT * FROM categories ORDER BY parent_id IS NOT NULL, name"
        ).fetchall()
        current_tags = get_post_tags(post_id)

        if request.method == "POST":
            errors, data = validate_post_form(request.form)
            if not errors:
                try:
                    get_db().execute(
                        """
                        UPDATE posts
                        SET title = ?, slug = ?, content = ?, category_id = ?,
                            published = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            data["title"],
                            data["slug"],
                            data["content"],
                            data["category_id"],
                            data["published"],
                            post_id,
                        ),
                    )
                    sync_post_tags(post_id, data["tag_names"])
                    get_db().commit()
                    flash("Пост обновлён.", "success")
                    if data["published"]:
                        return redirect(
                            url_for(
                                "post_detail",
                                post_id=post_id,
                                slug=data["slug"],
                            )
                        )
                    return redirect(url_for("drafts"))
                except sqlite3.Error:
                    get_db().rollback()
                    flash("Не удалось обновить пост.", "danger")
            for error in errors:
                flash(error, "danger")
            post = dict(post)
            post.update(data)
            current_tags = [{"name": name} for name in data["tag_names"]]

        return render_template(
            "post_form.html",
            categories=categories,
            post=post,
            tag_string=", ".join(tag["name"] for tag in current_tags),
            action="Сохранить",
        )

    @app.route("/post/<int:post_id>/delete", methods=("POST",))
    def delete_post(post_id):
        """Delete a post after form confirmation."""
        get_post_or_404(post_id, include_drafts=True)
        get_db().execute("DELETE FROM posts WHERE id = ?", (post_id,))
        get_db().commit()
        flash("Пост удалён.", "success")
        return redirect(url_for("index"))

    @app.route("/tag/<int:tag_id>")
    def posts_by_tag(tag_id):
        """Show published posts with a selected tag."""
        tag = get_db().execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
        if tag is None:
            abort(404)
        posts = get_db().execute(
            """
            SELECT p.*, c.name AS category_name
            FROM posts AS p
            JOIN post_tags AS pt ON pt.post_id = p.id
            LEFT JOIN categories AS c ON c.id = p.category_id
            WHERE pt.tag_id = ? AND p.published = 1
            ORDER BY p.created_at DESC
            """,
            (tag_id,),
        ).fetchall()
        return render_template("tag.html", tag=tag, posts=posts)

    @app.route("/categories", methods=("GET", "POST"))
    def categories():
        """Show categories and allow creating new categories."""
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            description = request.form.get("description", "").strip()
            parent_id = request.form.get("parent_id") or None
            if len(name) < 2:
                flash("Название категории должно содержать минимум 2 символа.", "danger")
            else:
                try:
                    get_db().execute(
                        """
                        INSERT INTO categories (name, description, parent_id)
                        VALUES (?, ?, ?)
                        """,
                        (name, description, parent_id),
                    )
                    get_db().commit()
                    flash("Категория добавлена.", "success")
                    return redirect(url_for("categories"))
                except sqlite3.IntegrityError:
                    flash("Категория с таким названием уже есть.", "danger")

        categories_list = get_db().execute(
            """
            SELECT c.*, parent.name AS parent_name,
                   COUNT(p.id) AS post_count
            FROM categories AS c
            LEFT JOIN categories AS parent ON parent.id = c.parent_id
            LEFT JOIN posts AS p ON p.category_id = c.id AND p.published = 1
            GROUP BY c.id
            ORDER BY c.parent_id IS NOT NULL, c.name
            """
        ).fetchall()
        return render_template("categories.html", categories=categories_list)

    @app.route("/drafts")
    def drafts():
        """Show unpublished posts."""
        posts = get_db().execute(
            """
            SELECT p.*, c.name AS category_name
            FROM posts AS p
            LEFT JOIN categories AS c ON c.id = p.category_id
            WHERE p.published = 0
            ORDER BY p.created_at DESC
            """
        ).fetchall()
        return render_template("drafts.html", posts=posts)

    @app.route("/stats")
    def stats():
        """Show basic blog statistics."""
        stats_data = {
            "posts": get_db()
            .execute("SELECT COUNT(*) AS count FROM posts WHERE published = 1")
            .fetchone()["count"],
            "drafts": get_db()
            .execute("SELECT COUNT(*) AS count FROM posts WHERE published = 0")
            .fetchone()["count"],
            "categories": get_db()
            .execute("SELECT COUNT(*) AS count FROM categories")
            .fetchone()["count"],
            "tags": get_db()
            .execute("SELECT COUNT(*) AS count FROM tags")
            .fetchone()["count"],
        }
        popular_tags = get_tag_cloud()
        return render_template("stats.html", stats=stats_data, popular_tags=popular_tags)

    @app.route("/export.csv")
    def export_csv():
        """Export all posts to a CSV file."""
        rows = get_db().execute(
            """
            SELECT p.id, p.title, p.slug, p.content, p.published,
                   p.created_at, c.name AS category_name,
                   GROUP_CONCAT(t.name, ', ') AS tag_names
            FROM posts AS p
            LEFT JOIN categories AS c ON c.id = p.category_id
            LEFT JOIN post_tags AS pt ON pt.post_id = p.id
            LEFT JOIN tags AS t ON t.id = pt.tag_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """
        ).fetchall()
        buffer = StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id",
                "title",
                "slug",
                "content",
                "published",
                "created_at",
                "category",
                "tags",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    row["id"],
                    row["title"],
                    row["slug"],
                    row["content"],
                    row["published"],
                    row["created_at"],
                    row["category_name"] or "",
                    row["tag_names"] or "",
                ]
            )
        data = BytesIO(buffer.getvalue().encode("utf-8-sig"))
        return send_file(
            data,
            mimetype="text/csv",
            as_attachment=True,
            download_name="blog_posts.csv",
        )

    @app.route("/rss")
    def rss():
        """Return latest published posts as RSS 2.0."""
        posts = get_db().execute(
            """
            SELECT *
            FROM posts
            WHERE published = 1
            ORDER BY created_at DESC
            LIMIT 10
            """
        ).fetchall()
        rss_root = Element("rss", version="2.0")
        channel = SubElement(rss_root, "channel")
        SubElement(channel, "title").text = "Учебный Flask-блог"
        SubElement(channel, "link").text = url_for("index", _external=True)
        SubElement(channel, "description").text = "Последние записи учебного блога"

        for post in posts:
            item = SubElement(channel, "item")
            SubElement(item, "title").text = post["title"]
            SubElement(item, "link").text = url_for(
                "post_detail",
                post_id=post["id"],
                slug=post["slug"],
                _external=True,
            )
            SubElement(item, "description").text = post["content"][:250]
            SubElement(item, "pubDate").text = post["created_at"]

        xml = tostring(rss_root, encoding="utf-8", xml_declaration=True)
        return Response(xml, mimetype="application/rss+xml")

    @app.route("/sitemap.xml")
    def sitemap():
        """Return a sitemap with main pages, posts, categories and tags."""
        urlset = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
        urls = [
            url_for("index", _external=True),
            url_for("categories", _external=True),
            url_for("stats", _external=True),
            url_for("rss", _external=True),
        ]

        posts = get_db().execute(
            "SELECT id, slug FROM posts WHERE published = 1 ORDER BY created_at DESC"
        ).fetchall()
        for post in posts:
            urls.append(
                url_for(
                    "post_detail",
                    post_id=post["id"],
                    slug=post["slug"],
                    _external=True,
                )
            )

        for category in get_categories_tree():
            urls.append(url_for("index", category=category["id"], _external=True))
        for tag in get_tag_cloud():
            urls.append(url_for("posts_by_tag", tag_id=tag["id"], _external=True))

        for location in urls:
            url = SubElement(urlset, "url")
            SubElement(url, "loc").text = location
        xml = tostring(urlset, encoding="utf-8", xml_declaration=True)
        return Response(xml, mimetype="application/xml")


def register_error_handlers(app):
    """Register friendly error pages."""

    @app.errorhandler(404)
    def not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def server_error(error):
        return render_template("500.html"), 500


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
