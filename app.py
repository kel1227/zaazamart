import os
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
BASE_DIR = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE_DIR, "zaaza.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def column_exists(db, table, column):
    cur = db.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in cur)

def init_db():
    db = get_db()
    db.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seller_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            price REAL NOT NULL CHECK(price >= 0),
            stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
            image_url TEXT,
            image_filename TEXT,
            category TEXT DEFAULT 'Uncategorized',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (seller_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS addresses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            address_line TEXT NOT NULL,
            city TEXT NOT NULL,
            postal_code TEXT NOT NULL,
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            buyer_id INTEGER NOT NULL,
            total REAL NOT NULL,
            shipping REAL NOT NULL DEFAULT 0,
            address_id INTEGER,
            shipping_name TEXT,
            shipping_phone TEXT,
            shipping_address_line TEXT,
            shipping_city TEXT,
            shipping_postal_code TEXT,
            status TEXT NOT NULL DEFAULT 'PAID',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (buyer_id) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY (address_id) REFERENCES addresses(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            price REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
        );
        """
    )
    db.commit()
    # --- Added by migration: media + user profile ---
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS product_media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                media_type TEXT NOT NULL CHECK (media_type IN ('image','video')),
                file_path TEXT NOT NULL,
                sort_order INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
            );
        """)
    except Exception:
        pass
    if not column_exists(db, "users", "full_name"):
        try:
            db.execute("ALTER TABLE users ADD COLUMN full_name TEXT;")
        except Exception:
            pass
    if not column_exists(db, "users", "avatar_filename"):
        try:
            db.execute("ALTER TABLE users ADD COLUMN avatar_filename TEXT;")
        except Exception:
            pass

    if not column_exists(db, "products", "image_filename"):
        try:
            db.execute("ALTER TABLE products ADD COLUMN image_filename TEXT;")
        except Exception:
            pass
    if not column_exists(db, "products", "category"):
        try:
            db.execute("ALTER TABLE products ADD COLUMN category TEXT DEFAULT 'Uncategorized';")
        except Exception:
            pass
    if not column_exists(db, "orders", "shipping"):
        try:
            db.execute("ALTER TABLE orders ADD COLUMN shipping REAL DEFAULT 0;")
        except Exception:
            pass

    if not column_exists(db, "orders", "address_id"):
        try:
            db.execute("ALTER TABLE orders ADD COLUMN address_id INTEGER;")
            db.execute("ALTER TABLE orders ADD COLUMN shipping_name TEXT;")
            db.execute("ALTER TABLE orders ADD COLUMN shipping_phone TEXT;")
            db.execute("ALTER TABLE orders ADD COLUMN shipping_address_line TEXT;")
            db.execute("ALTER TABLE orders ADD COLUMN shipping_city TEXT;")
            db.execute("ALTER TABLE orders ADD COLUMN shipping_postal_code TEXT;")
        except Exception:
            pass
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS addresses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            address_line TEXT NOT NULL,
            city TEXT NOT NULL,
            postal_code TEXT NOT NULL,
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );""")
    except Exception:
        pass
    db.commit()

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

def cart_items():
    db = get_db()
    cart = session.get("cart", {})
    items = []
    total = 0.0
    for pid, qty in cart.items():
        product = db.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
        if product:
            subtotal = product["price"] * qty
            total += subtotal
            items.append({"product": product, "qty": qty, "subtotal": subtotal})
    return items, total

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT

@app.before_request
def before():
    if not os.path.exists(DB_PATH):
        init_db()
    else:
        db = get_db()
        init_db()

@app.context_processor
def inject_globals():
    count = sum(session.get("cart", {}).values())
    return {"cart_count": count, "brand": "ZAAZA MART"}

@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

@app.route("/")
def home():
    db = get_db()
    q = request.args.get("q", "").strip()
    cat = request.args.get("category", "").strip()
    page = int(request.args.get("page", 1))
    per_page = 12
    params = []
    where_clauses = []
    if q:
        where_clauses.append("(p.name LIKE ? OR p.description LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%"])
    if cat:
        where_clauses.append("p.category = ?")
        params.append(cat)
    where_sql = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
    total_count = db.execute(f"SELECT COUNT(*) as c FROM products p {where_sql}", params).fetchone()["c"]
    offset = (page - 1) * per_page
    products = db.execute(
        f"SELECT p.*, u.username as seller_name FROM products p JOIN users u ON p.seller_id = u.id {where_sql} ORDER BY p.created_at DESC LIMIT ? OFFSET ?",
        params + [per_page, offset],
    ).fetchall()
    # Tambahkan thumbnail_url ke setiap produk
    products = [
        dict(p) | {
            "thumbnail_url": get_product_thumbnail(p["id"], p["image_filename"], p["image_url"])
        }
        for p in products
    ]
    categories = [r["category"] for r in db.execute("SELECT DISTINCT category FROM products").fetchall() if r["category"]]
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    return render_template("home.html", products=products, user=current_user(), q=q, categories=categories, selected_cat=cat, page=page, total_pages=total_pages)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not username or not email or not password:
            flash("Semua field wajib diisi.", "error")
            return redirect(url_for("register"))
        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, generate_password_hash(password)),
            )
            db.commit()
            flash("Registrasi berhasil. Silakan login.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Username atau email sudah terdaftar.", "error")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email_or_user = request.form["email"].strip().lower()
        password = request.form["password"]
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE email = ? OR username = ?",
            (email_or_user, email_or_user)
        ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            flash("Berhasil login. Selamat datang kembali!", "success")
            return redirect(url_for("home"))
        flash("Kredensial salah.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Anda telah logout.", "success")
    return redirect(url_for("home"))

@app.route("/product/<int:pid>")
def product_detail(pid):
    db = get_db()
    product = db.execute(
        "SELECT p.*, u.username as seller_name FROM products p JOIN users u ON p.seller_id = u.id WHERE p.id = ?",
        (pid,)
    ).fetchone()
    if not product:
        flash("Produk tidak ditemukan.", "error")
        return redirect(url_for("home"))
    media = get_db().execute("SELECT * FROM product_media WHERE product_id = ? ORDER BY sort_order, id", (pid,)).fetchall()
    return render_template("product_detail.html", product=product, user=current_user(), media=media)

@app.route("/cart")
def cart():
    items, total = cart_items()
    return render_template("cart.html", items=items, total=total)

@app.route("/cart/add/<int:pid>", methods=["POST"])
def add_to_cart(pid):
    qty = int(request.form.get("qty", 1))
    cart = session.get("cart", {})
    cart[str(pid)] = cart.get(str(pid), 0) + qty
    session["cart"] = cart
    flash("Produk ditambahkan ke keranjang.", "success")
    return redirect(request.referrer or url_for("home"))

@app.route("/cart/update/<int:pid>", methods=["POST"])
def update_cart(pid):
    qty = int(request.form.get("qty", 1))
    cart = session.get("cart", {})
    if qty <= 0:
        cart.pop(str(pid), None)
    else:
        cart[str(pid)] = qty
    session["cart"] = cart
    flash("Keranjang diperbarui.", "success")
    return redirect(url_for("cart"))

@app.route("/dashboard/addresses")
def addresses():
    if not current_user():
        flash("Harus login untuk mengakses halaman ini.", "error")
        return redirect(url_for("login"))
    db = get_db()
    addrs = db.execute("SELECT * FROM addresses WHERE user_id = ? ORDER BY is_default DESC, created_at DESC", (current_user()["id"],)).fetchall()
    return render_template("dashboard/addresses.html", user=current_user(), addrs=addrs)

@app.route("/dashboard/addresses/add", methods=["GET", "POST"])
def add_address():
    if not current_user():
        flash("Harus login untuk mengakses halaman ini.", "error")
        return redirect(url_for("login"))
    db = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        address_line = request.form.get("address_line", "").strip()
        city = request.form.get("city", "").strip()
        postal_code = request.form.get("postal_code", "").strip()
        is_default = 1 if request.form.get("is_default") == "on" else 0
        if not full_name or not phone or not address_line or not city or not postal_code:
            flash("Semua field alamat wajib diisi.", "error")
            return redirect(url_for("add_address"))
        if is_default:
            db.execute("UPDATE addresses SET is_default = 0 WHERE user_id = ?", (current_user()["id"],))
        db.execute("INSERT INTO addresses (user_id, full_name, phone, address_line, city, postal_code, is_default) VALUES (?, ?, ?, ?, ?, ?, ?)", (current_user()["id"], full_name, phone, address_line, city, postal_code, is_default))
        db.commit()
        flash("Alamat tersimpan.", "success")
        return redirect(url_for("addresses"))
    return render_template("dashboard/address_form.html", user=current_user(), address=None)

@app.route("/dashboard/addresses/<int:aid>/edit", methods=["GET", "POST"])
def edit_address(aid):
    if not current_user():
        flash("Harus login untuk mengakses halaman ini.", "error")
        return redirect(url_for("login"))
    db = get_db()
    addr = db.execute("SELECT * FROM addresses WHERE id = ? AND user_id = ?", (aid, current_user()["id"])).fetchone()
    if not addr:
        flash("Alamat tidak ditemukan.", "error")
        return redirect(url_for("addresses"))
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        address_line = request.form.get("address_line", "").strip()
        city = request.form.get("city", "").strip()
        postal_code = request.form.get("postal_code", "").strip()
        is_default = 1 if request.form.get("is_default") == "on" else 0
        if not full_name or not phone or not address_line or not city or not postal_code:
            flash("Semua field alamat wajib diisi.", "error")
            return redirect(url_for("edit_address", aid=aid))
        if is_default:
            db.execute("UPDATE addresses SET is_default = 0 WHERE user_id = ?", (current_user()["id"],))
        db.execute("UPDATE addresses SET full_name=?, phone=?, address_line=?, city=?, postal_code=?, is_default=? WHERE id=? AND user_id=?", (full_name, phone, address_line, city, postal_code, is_default, aid, current_user()["id"]))
        db.commit()
        flash("Alamat diperbarui.", "success")
        return redirect(url_for("addresses"))
    return render_template("dashboard/address_form.html", user=current_user(), address=addr)

@app.route("/dashboard/addresses/<int:aid>/delete", methods=["POST"])
def delete_address(aid):
    if not current_user():
        flash("Harus login untuk mengakses halaman ini.", "error")
        return redirect(url_for("login"))
    db = get_db()
    db.execute("DELETE FROM addresses WHERE id = ? AND user_id = ?", (aid, current_user()["id"]))
    db.commit()
    flash("Alamat dihapus.", "success")
    return redirect(url_for("addresses"))

@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    user = current_user()
    if not user:
        flash("Silakan login untuk checkout.", "error")
        return redirect(url_for("login"))
    items, subtotal = cart_items()
    if not items:
        flash("Keranjang kosong.", "error")
        return redirect(url_for("home"))
    db = get_db()
    addrs = db.execute("SELECT * FROM addresses WHERE user_id = ? ORDER BY is_default DESC, created_at DESC", (user["id"],)).fetchall()
    if not addrs:
        flash("Silakan tambahkan alamat pengiriman terlebih dahulu.", "error")
        return redirect(url_for("add_address"))
    
    shipping_options = [
        {"id": "instant", "label": "Kirim Kilat (2 hari) - Rp 25.000", "cost": 25000},
        {"id": "reg", "label": "Reguler (4-6 hari) - Rp 12.000", "cost": 12000},
        {"id": "pickup", "label": "Ambil di toko - Rp 0", "cost": 0},
    ]
    if request.method == "POST":
        chosen = request.form.get("shipping", "reg")
        addr_id = int(request.form.get("address", 0))
        addr = db.execute("SELECT * FROM addresses WHERE id = ? AND user_id = ?", (addr_id, user["id"])).fetchone()
        if not addr:
            flash("Alamat tidak valid. Pilih alamat yang tersimpan.", "error")
            return redirect(url_for("checkout"))
        ship = next((o for o in shipping_options if o["id"] == chosen), shipping_options[1])
        shipping_cost = ship["cost"]
        total = subtotal + shipping_cost
        cur = db.execute(
            "INSERT INTO orders (buyer_id, total, shipping, address_id, shipping_name, shipping_phone, shipping_address_line, shipping_city, shipping_postal_code, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user["id"], total, shipping_cost, addr["id"], addr["full_name"], addr["phone"], addr["address_line"], addr["city"], addr["postal_code"], "PAID", datetime.utcnow().isoformat()),
        )
        order_id = cur.lastrowid
 
        for it in items:
            p = it["product"]
            qty = it["qty"]
            if qty > p["stock"]:
                flash(f"Stok {p['name']} tidak mencukupi.", "error")
                db.execute("DELETE FROM orders WHERE id = ?", (order_id,))
                db.commit()
                return redirect(url_for("cart"))
            db.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, price) VALUES (?, ?, ?, ?)",
                (order_id, p["id"], qty, p["price"]),
            )
            db.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?",
                (qty, p["id"]),
            )
        db.commit()
        session["cart"] = {}
        flash("Checkout berhasil! Terima kasih telah berbelanja.", "success")
        return redirect(url_for("order_success", oid=order_id))
    return render_template("checkout.html", items=items, subtotal=subtotal, user=user, shipping_options=shipping_options, addrs=addrs)

@app.route("/order/<int:oid>/success")
def order_success(oid):
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    if not order:
        flash("Order tidak ditemukan.", "error")
        return redirect(url_for("home"))
    items = db.execute(
        "SELECT oi.*, p.name FROM order_items oi JOIN products p ON oi.product_id = p.id WHERE oi.order_id = ?",
        (oid,)
    ).fetchall()
 
    address = {
        "full_name": order["shipping_name"],
        "phone": order["shipping_phone"],
        "address_line": order["shipping_address_line"],
        "city": order["shipping_city"],
        "postal_code": order["shipping_postal_code"],
    }
    return render_template("order_success.html", order=order, items=items, address=address)


def login_required():
    if not current_user():
        flash("Harus login untuk mengakses halaman ini.", "error")
        return False
    return True

@app.route("/dashboard")
def dashboard():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    db = get_db()
 
    sales = db.execute(
        """
        SELECT SUM(oi.quantity * oi.price) as revenue, COUNT(DISTINCT o.id) as orders
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        JOIN products p ON oi.product_id = p.id
        WHERE p.seller_id = ?
        """,
        (user["id"],)
    ).fetchone()
    revenue = sales["revenue"] or 0
    orders = sales["orders"] or 0
    my_products = db.execute(
        "SELECT COUNT(*) as c FROM products WHERE seller_id = ?", (user["id"],)
    ).fetchone()["c"]
    return render_template("dashboard/index.html", user=user, revenue=revenue, orders=orders, my_products=my_products)

@app.route("/dashboard/add-product", methods=["GET", "POST"])
def add_product():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    if request.method == "POST":
        name = request.form["name"].strip()
        price = float(request.form["price"] or 0)
        stock = int(request.form["stock"] or 0)
        image_url = request.form.get("image_url", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "Uncategorized").strip() or "Uncategorized"

        file = request.files.get("image_file")
        filename = None
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(f"{int(datetime.utcnow().timestamp())}_{file.filename}")
            file.save(os.path.join(UPLOAD_FOLDER, filename))
        if not name or price < 0 or stock < 0:
            flash("Nama, harga, dan stok wajib diisi dengan benar.", "error")
            return redirect(url_for("add_product"))
        db = get_db()
        db.execute(
            "INSERT INTO products (seller_id, name, description, price, stock, image_url, image_filename, category) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user["id"], name, description, price, stock, image_url or None, filename, category),
        )
        db.commit()
        # Save media (multiple images + single video)
        pid = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        image_files = request.files.getlist('images')
        for f in image_files:
            if f and f.filename and allowed_file(f.filename):
                fname = secure_filename(f"{int(datetime.utcnow().timestamp())}_{f.filename}")
                f.save(os.path.join(UPLOAD_FOLDER, fname))
                db.execute("INSERT INTO product_media (product_id, media_type, file_path) VALUES (?, 'image', ?)", (pid, fname))
        vid = request.files.get('video')
        if vid and vid.filename:
            vname = secure_filename(f"{int(datetime.utcnow().timestamp())}_{vid.filename}")
            vid.save(os.path.join(UPLOAD_FOLDER, vname))
            db.execute("INSERT INTO product_media (product_id, media_type, file_path) VALUES (?, 'video', ?)", (pid, vname))
        db.commit()

        flash("Produk berhasil ditambahkan.", "success")
        return redirect(url_for("my_products"))
    return render_template("dashboard/add_product.html", user=user)

@app.route("/dashboard/my-products")
def my_products():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    db = get_db()
    products = db.execute(
        "SELECT * FROM products WHERE seller_id = ? ORDER BY created_at DESC",
        (user["id"],)
    ).fetchall()
    # Tambahkan thumbnail_url ke setiap produk
    products = [
        dict(p) | {
            "thumbnail_url": get_product_thumbnail(p["id"], p["image_filename"], p["image_url"])
        }
        for p in products
    ]
    return render_template("dashboard/my_products.html", user=user, products=products)

@app.route("/dashboard/product/<int:pid>/edit", methods=["GET", "POST"])
def edit_product(pid):
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    db = get_db()
    product = db.execute("SELECT * FROM products WHERE id = ? AND seller_id = ?", (pid, user["id"])).fetchone()
    if not product:
        flash("Produk tidak ditemukan atau bukan milik Anda.", "error")
        return redirect(url_for("my_products"))
    if request.method == "POST":
        name = request.form["name"].strip()
        price = float(request.form["price"] or 0)
        stock = int(request.form["stock"] or 0)
        image_url = request.form.get("image_url", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", product["category"] or "Uncategorized").strip() or "Uncategorized"
        file = request.files.get("image_file")
        filename = product["image_filename"]
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(f"{int(datetime.utcnow().timestamp())}_{file.filename}")
            file.save(os.path.join(UPLOAD_FOLDER, filename))
        db.execute(
            "UPDATE products SET name=?, description=?, price=?, stock=?, image_url=?, image_filename=?, category=? WHERE id=?",
            (name, description, price, stock, image_url or None, filename, category, pid),
        )
        db.commit()
        flash("Produk diperbarui.", "success")
        return redirect(url_for("my_products"))
    return render_template("dashboard/edit_product.html", product=product, user=user)

@app.route("/dashboard/product/<int:pid>/delete", methods=["POST"])
def delete_product(pid):
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    db = get_db()

    prod = db.execute("SELECT image_filename FROM products WHERE id = ? AND seller_id = ?", (pid, user["id"])).fetchone()
    if prod and prod["image_filename"]:
        try:
            os.remove(os.path.join(UPLOAD_FOLDER, prod["image_filename"]))
        except Exception:
            pass
    db.execute("DELETE FROM products WHERE id = ? AND seller_id = ?", (pid, user["id"]))
    db.commit()
    flash("Produk dihapus.", "success")
    return redirect(url_for("my_products"))

@app.route("/dashboard/sales")
def sales_history():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    db = get_db()
    rows = db.execute(
        """
        SELECT o.id as order_id, o.created_at, oi.quantity, oi.price, p.name as product_name,
               o.shipping, o.shipping_name, o.shipping_phone, o.shipping_address_line, o.shipping_city, o.shipping_postal_code
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        JOIN products p ON oi.product_id = p.id
        WHERE p.seller_id = ?
        ORDER BY o.created_at DESC
        """,
        (user["id"],)
    ).fetchall()
    return render_template("dashboard/sales.html", user=user, rows=rows)



@app.route("/profile")
def profile():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    user = dict(user)  # convert Row -> dict

    if user.get("avatar_filename"):
        user["avatar_url"] = url_for('uploaded_file', filename=user["avatar_filename"])
    else:
        user["avatar_url"] = None

    return render_template("profile.html", user=user)


@app.route("/profile/edit", methods=["GET", "POST"])
def profile_edit():
    if not login_required():
        return redirect(url_for("login"))
    user = current_user()
    user = dict(current_user())

    if request.method == "POST":
        full_name = request.form.get("full_name","").strip() or None
        email = request.form.get("email","").strip()
        password = request.form.get("password","").strip()
        avatar = request.files.get("avatar")

        db = get_db()
        if email and email != user["email"]:
            exists = db.execute("SELECT 1 FROM users WHERE email=? AND id <> ?", (email, user["id"])).fetchone()
            if exists:
                flash("Email sudah dipakai pengguna lain.", "error")
                return redirect(url_for("profile_edit"))
            db.execute("UPDATE users SET email=? WHERE id=?", (email, user["id"]))

        db.execute("UPDATE users SET full_name=? WHERE id=?", (full_name, user["id"]))

        if password:
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user["id"]))

        if avatar and avatar.filename and allowed_file(avatar.filename):
            fname = secure_filename(f"{int(datetime.utcnow().timestamp())}_{avatar.filename}")
            avatar.save(os.path.join(UPLOAD_FOLDER, fname))
            db.execute("UPDATE users SET avatar_filename=? WHERE id=?", (fname, user["id"]))
        db.commit()
        flash("Profil berhasil diperbarui.", "success")
        return redirect(url_for("profile"))
    return render_template("profile_edit.html", user=user)
@app.route("/initdb")
def initdb_route():
    init_db()
    flash("Database initialized / migrated.", "success")
    return redirect(url_for("home"))

def get_product_thumbnail(product_id, image_filename, image_url):
    db = get_db()
    media = db.execute(
        "SELECT * FROM product_media WHERE product_id = ? AND media_type = 'image' ORDER BY sort_order, id LIMIT 1",
        (product_id,)
    ).fetchone()
    if media:
        return url_for('uploaded_file', filename=media['file_path'])
    elif image_filename:
        return url_for('uploaded_file', filename=image_filename)
    elif image_url:
        return image_url
    else:
        return url_for('static', filename='uploads/default_avatar.png')

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)