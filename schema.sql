CREATE TABLE IF NOT EXISTS authors(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS books(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, isbn TEXT UNIQUE, year INTEGER, publisher TEXT,
  author_id INTEGER REFERENCES authors(id), category_id INTEGER REFERENCES categories(id));
CREATE TABLE IF NOT EXISTS copies(
  id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
  shelf TEXT, status TEXT NOT NULL DEFAULT 'available' CHECK(status IN('available','loaned','lost')));
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE, phone TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'member' CHECK(role IN('member','admin')),
  joined TEXT NOT NULL DEFAULT CURRENT_DATE);
CREATE TABLE IF NOT EXISTS loans(
  id INTEGER PRIMARY KEY, copy_id INTEGER NOT NULL REFERENCES copies(id), member_id INTEGER NOT NULL REFERENCES users(id),
  loan_date TEXT NOT NULL, due_date TEXT NOT NULL, return_date TEXT, fine INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_books_title ON books(title);
CREATE INDEX IF NOT EXISTS idx_loans_member ON loans(member_id);
CREATE INDEX IF NOT EXISTS idx_loans_open ON loans(return_date);
