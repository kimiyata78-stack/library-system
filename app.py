import os, re, sqlite3
from datetime import date, timedelta
from functools import wraps
from flask import Flask, g, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "library.db")
LOAN_DAYS, FINE_PER_DAY, MAX_LOANS = 14, 5000, 5
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me")

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

def get_or_create(table, name):
    name = name.strip()
    if not name: return None
    r = db().execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchone()
    return r["id"] if r else db().execute(f"INSERT INTO {table}(name) VALUES(?)", (name,)).lastrowid

def init_db():
    new = not os.path.exists(DB)
    c = sqlite3.connect(DB)
    c.executescript(open(os.path.join(BASE, "schema.sql"), encoding="utf-8").read())
    if new:
        from seed_books import DATA
        i = 0
        for ci, (cat, text) in enumerate(DATA.items()):
            cid = c.execute("INSERT INTO categories(name) VALUES(?)", (cat,)).lastrowid
            for line in text.strip().splitlines():
                t, au = line.split("|")
                c.execute("INSERT OR IGNORE INTO authors(name) VALUES(?)", (au,))
                aid = c.execute("SELECT id FROM authors WHERE name=?", (au,)).fetchone()[0]
                bid = c.execute("INSERT INTO books(title,author_id,category_id) VALUES(?,?,?)", (t, aid, cid)).lastrowid
                i += 1
                c.executemany("INSERT INTO copies(book_id,shelf) VALUES(?,?)", [(bid, f"{chr(65 + ci)}-{i % 9 + 1}")] * (i % 3 + 1))
        c.execute("INSERT INTO users(username,password_hash,email,phone,role) VALUES('admin',?,'admin@example.com','09120000000','admin')",
                  (generate_password_hash(os.environ.get("ADMIN_PASSWORD", "admin1234")),))
    c.commit(); c.close()

# ---------- ورود و دسترسی ----------
PUBLIC = {"welcome", "guest", "login", "signup", "static"}

@app.before_request
def load_user():
    g.user = None
    if session.get("uid"):
        g.user = db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
        if not g.user: session.clear()
    if request.endpoint not in PUBLIC and not g.user and not session.get("guest"):
        return redirect(url_for("welcome"))

@app.context_processor
def inject():
    return dict(user=g.get("user"), is_guest=bool(session.get("guest")))

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.user:
            flash("برای این کار باید وارد حساب کاربری شوید. مهمان‌ها نمی‌توانند کتاب امانت بگیرند.")
            return redirect(url_for("login"))
        return f(*a, **k)
    return w

def admin_required(f):
    @wraps(f)
    @login_required
    def w(*a, **k):
        if g.user["role"] != "admin":
            flash("این بخش فقط برای کتابدار است.")
            return redirect(url_for("index"))
        return f(*a, **k)
    return w

@app.route("/welcome")
def welcome():
    return render_template("welcome.html")

@app.route("/guest", methods=["POST"])
def guest():
    session.clear(); session["guest"] = True
    return redirect(url_for("index"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE username=?", (request.form["username"].strip(),)).fetchone()
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear(); session["uid"] = u["id"]
            return redirect(url_for("index"))
        flash("نام کاربری یا رمز عبور اشتباه است.")
    return render_template("login.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip() for k in ("username", "password", "phone", "email")}
        err = None
        if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", f["username"]): err = "نام کاربری باید ۳ تا ۲۰ حرف انگلیسی، عدد یا _ باشد."
        elif len(f["password"]) < 6: err = "رمز عبور باید حداقل ۶ کاراکتر باشد."
        elif not re.fullmatch(r"09\d{9}", f["phone"]): err = "شماره همراه را به‌صورت ۰۹۱۲۳۴۵۶۷۸۹ وارد کنید."
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", f["email"]): err = "ایمیل معتبر نیست."
        if not err:
            try:
                cur = db().execute("INSERT INTO users(username,password_hash,email,phone) VALUES(?,?,?,?)",
                                   (f["username"], generate_password_hash(f["password"]), f["email"].lower(), f["phone"]))
                db().commit()
                session.clear(); session["uid"] = cur.lastrowid
                flash("ثبت‌نام انجام شد. خوش آمدید!")
                return redirect(url_for("index"))
            except sqlite3.IntegrityError:
                err = "این نام کاربری یا ایمیل قبلاً ثبت شده است."
        flash(err)
    return render_template("signup.html")

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("welcome"))

# ---------- کتاب‌ها ----------
PER = 24

@app.route("/")
def index():
    q = request.args.get("q", "").strip(); like = f"%{q}%"
    cat = request.args.get("cat", type=int); free = request.args.get("free") == "1"
    page = max(1, request.args.get("page", 1, type=int))
    where, args = "(b.title LIKE ? OR a.name LIKE ? OR b.isbn LIKE ?)", [like] * 3
    if cat: where += " AND b.category_id=?"; args.append(cat)
    if free: where += " AND EXISTS(SELECT 1 FROM copies WHERE book_id=b.id AND status='available')"
    base = f"FROM books b LEFT JOIN authors a ON a.id=b.author_id LEFT JOIN categories c ON c.id=b.category_id WHERE {where}"
    total = db().execute("SELECT COUNT(*) " + base, args).fetchone()[0]
    books = db().execute("""SELECT b.*, a.name AS author, c.name AS category,
        (SELECT COUNT(*) FROM copies WHERE book_id=b.id AND status='available') AS free """ + base +
        " ORDER BY b.title LIMIT ? OFFSET ?", args + [PER, (page - 1) * PER]).fetchall()
    cats = db().execute("SELECT c.id, c.name, COUNT(b.id) AS n FROM categories c LEFT JOIN books b ON b.category_id=c.id GROUP BY c.id ORDER BY c.id").fetchall()
    return render_template("index.html", books=books, q=q, cat=cat, free=free, page=page,
                           pages=(total + PER - 1) // PER, total=total, cats=cats)

@app.route("/books/add", methods=["GET", "POST"])
@admin_required
def add_book():
    if request.method == "POST":
        f = request.form
        try:
            cur = db().execute(
                "INSERT INTO books(title,isbn,year,publisher,author_id,category_id) VALUES(?,?,?,?,?,?)",
                (f["title"].strip(), f["isbn"].strip() or None, f["year"] or None, f["publisher"].strip(),
                 get_or_create("authors", f["author"]), get_or_create("categories", f["category"])))
            n = max(1, int(f.get("copies") or 1))
            db().executemany("INSERT INTO copies(book_id,shelf) VALUES(?,?)", [(cur.lastrowid, f["shelf"])] * n)
            db().commit(); flash("کتاب اضافه شد.")
            return redirect(url_for("index"))
        except sqlite3.IntegrityError:
            flash("این شابک (ISBN) قبلاً ثبت شده است.")
    return render_template("add_book.html")

@app.route("/users")
@admin_required
def users():
    rows = db().execute("""SELECT u.*, (SELECT COUNT(*) FROM loans WHERE member_id=u.id AND return_date IS NULL) AS open_loans
                           FROM users u ORDER BY u.username""").fetchall()
    return render_template("users.html", users=rows)

# ---------- امانت ----------
@app.route("/loans", methods=["GET", "POST"])
@login_required
def loans():
    if request.method == "POST":
        n = db().execute("SELECT COUNT(*) FROM loans WHERE member_id=? AND return_date IS NULL", (g.user["id"],)).fetchone()[0]
        copy = db().execute("SELECT id FROM copies WHERE book_id=? AND status='available' LIMIT 1", (request.form["book_id"],)).fetchone()
        if n >= MAX_LOANS: flash(f"حداکثر {MAX_LOANS} کتاب را هم‌زمان می‌توانید امانت بگیرید.")
        elif not copy: flash("نسخه‌ی آزادی از این کتاب نیست.")
        else:
            today = date.today()
            db().execute("INSERT INTO loans(copy_id,member_id,loan_date,due_date) VALUES(?,?,?,?)",
                         (copy["id"], g.user["id"], today.isoformat(), (today + timedelta(days=LOAN_DAYS)).isoformat()))
            db().execute("UPDATE copies SET status='loaned' WHERE id=?", (copy["id"],))
            db().commit(); flash(f"امانت ثبت شد. مهلت بازگشت: {LOAN_DAYS} روز.")
        return redirect(url_for("loans"))
    admin = g.user["role"] == "admin"
    rows = db().execute(f"""SELECT l.*, b.title, u.username AS member FROM loans l
        JOIN copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id JOIN users u ON u.id=l.member_id
        {'' if admin else 'WHERE l.member_id=?'} ORDER BY l.return_date IS NOT NULL, l.due_date""",
        () if admin else (g.user["id"],)).fetchall()
    return render_template("loans.html", loans=rows, today=date.today().isoformat(), admin=admin)

@app.route("/loans/<int:loan_id>/return", methods=["POST"])
@login_required
def return_loan(loan_id):
    l = db().execute("SELECT * FROM loans WHERE id=? AND return_date IS NULL", (loan_id,)).fetchone()
    if l and (g.user["role"] == "admin" or l["member_id"] == g.user["id"]):
        late = max(0, (date.today() - date.fromisoformat(l["due_date"])).days)
        db().execute("UPDATE loans SET return_date=?, fine=? WHERE id=?", (date.today().isoformat(), late * FINE_PER_DAY, loan_id))
        db().execute("UPDATE copies SET status='available' WHERE id=?", (l["copy_id"],))
        db().commit()
        flash("کتاب بازگردانده شد." + (f" جریمه‌ی {late * FINE_PER_DAY:,} تومان." if late else ""))
    return redirect(url_for("loans"))

init_db()
if __name__ == "__main__":
    app.run(debug=True)
