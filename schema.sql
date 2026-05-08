DROP TABLE IF EXISTS post_tags;
DROP TABLE IF EXISTS posts;
DROP TABLE IF EXISTS tags;
DROP TABLE IF EXISTS categories;

CREATE TABLE categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    parent_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (parent_id) REFERENCES categories (id) ON DELETE SET NULL
);

CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    slug TEXT NOT NULL,
    content TEXT NOT NULL,
    category_id INTEGER,
    published INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE SET NULL
);

CREATE TABLE post_tags (
    post_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (post_id, tag_id),
    FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags (id) ON DELETE CASCADE
);

INSERT INTO categories (name, description, parent_id) VALUES
    ('Python', 'Заметки о Python, Flask и инструментах разработки.', NULL),
    ('Frontend', 'Интерфейсы, Bootstrap и пользовательский опыт.', NULL),
    ('Flask', 'Маршруты, шаблоны, формы и базы данных во Flask.', 1),
    ('Проекты', 'Практические заметки по учебным и личным проектам.', NULL);

INSERT INTO tags (name) VALUES
    ('flask'),
    ('sqlite'),
    ('jinja2'),
    ('bootstrap'),
    ('учеба');

INSERT INTO posts (title, slug, content, category_id, published) VALUES
    (
        'Первый пост в блоге',
        'pervyi-post-v-bloge',
        'Это демонстрационная запись. В ней показано, как блог хранит текст, категорию и теги в SQLite.',
        3,
        1
    ),
    (
        'Как устроены теги',
        'kak-ustroeny-tegi',
        'Теги связаны с постами отношением многие-ко-многим через таблицу post_tags. Это позволяет одному посту иметь несколько тем.',
        1,
        1
    ),
    (
        'Черновик будущей статьи',
        'chernovik-budushchei-stati',
        'Эта запись сохранена как черновик и не отображается на главной странице.',
        4,
        0
    );

INSERT INTO post_tags (post_id, tag_id) VALUES
    (1, 1),
    (1, 2),
    (1, 3),
    (2, 2),
    (2, 5);
