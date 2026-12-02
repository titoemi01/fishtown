import os
import sqlite3
from pathlib import Path
from functools import wraps
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "fishtown.db"
UPLOAD_DIR = BASE_DIR / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

app = Flask(__name__)
app.secret_key = os.environ.get("FISHTOWN_SECRET_KEY", "change-this-development-secret")
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024
ADMIN_PASSWORD = os.environ.get("FISHTOWN_ADMIN_PASSWORD", "ChangeMe123!")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS dishes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                name_ar TEXT NOT NULL,
                name_en TEXT NOT NULL DEFAULT '',
                description_ar TEXT NOT NULL DEFAULT '',
                description_en TEXT NOT NULL DEFAULT '',
                price REAL,
                price_note_ar TEXT NOT NULL DEFAULT '',
                price_note_en TEXT NOT NULL DEFAULT '',
                image TEXT NOT NULL DEFAULT '',
                available INTEGER NOT NULL DEFAULT 1,
                is_sample INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        count = db.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
        if count == 0:
            samples = [
                ("fresh-fish", "سمك قاروص", "Sea Bass", "صورة ووصف تجريبيان — استبدلهما ببيانات المطعم.", "Sample description — replace with restaurant details.", None, "السعر حسب الوزن – يُؤكد لاحقاً", "Price by weight – confirm later", "", 1, 1, 1),
                ("grilled", "سمك مشوي", "Grilled Fish", "مثال مؤقت لقسم الأسماك المشوية.", "Temporary example for the grilled fish category.", None, "يُضاف السعر لاحقاً", "Price to be added later", "", 1, 1, 2),
                ("seafood", "جمبري بالثوم", "Garlic Shrimp", "مثال مؤقت للمأكولات البحرية.", "Temporary seafood example.", None, "يُضاف السعر لاحقاً", "Price to be added later", "", 1, 1, 3),
                ("libyan", "حرايمي", "Libyan Haraymi", "مثال مؤقت — يرجى تأكيد توفر الطبق لدى المطعم.", "Temporary example — confirm this dish is served.", None, "يُضاف السعر لاحقاً", "Price to be added later", "", 1, 1, 4),
            ]
            db.executemany("""
                INSERT INTO dishes
                (category,name_ar,name_en,description_ar,description_en,price,price_note_ar,price_note_en,image,available,is_sample,sort_order)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, samples)

SETTING_TEXT_KEYS = [
    "phone", "phone2", "address_ar", "address_en", "hours_ar", "hours_en",
    "maps_url", "instagram", "facebook", "whatsapp", "public_url",
    "video_title_ar", "video_title_en", "video_credit", "video_credit_url",
    "about_ar", "about_en", "notes_ar", "notes_en", "offers_ar", "offers_en",
]
SETTING_IMAGE_KEYS = ["hero_image", "about_image", "offers_image", "gallery_1", "gallery_2", "gallery_3", "gallery_4"]
SETTING_VIDEO_KEYS = ["video_file"]
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "webm", "mov"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
SETTING_DEFAULTS = {
    "phone": "091 038 1111",
    "phone2": "092 038 1111",
    "facebook": "https://www.facebook.com/profile.php?id=100095512503625",
    "video_file": "/static/assets/fishtown-visit.mp4",
    "video_title_ar": "زيارة مميزة لمطعم مدينة الأسماك",
    "video_title_en": "A visit to Fish Town",
    "video_credit": "رحليستا",
}

def init_settings():
    with get_db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')")
        for key in SETTING_TEXT_KEYS + SETTING_IMAGE_KEYS + SETTING_VIDEO_KEYS:
            db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, SETTING_DEFAULTS.get(key, "")))
        # One-time: fill in opening hours (daily 12 PM to 12 AM) if they were never set.
        done = db.execute("SELECT 1 FROM settings WHERE key='_hours_default_applied'").fetchone()
        if not done:
            db.execute("UPDATE settings SET value=? WHERE key='hours_ar' AND value=''", ("يومياً من 12 ظهراً حتى 12 ليلاً",))
            db.execute("UPDATE settings SET value=? WHERE key='hours_en' AND value=''", ("Daily, 12 PM to 12 AM",))
            db.execute("INSERT INTO settings (key, value) VALUES ('_hours_default_applied', '1')")

def get_settings():
    with get_db() as db:
        rows = db.execute("SELECT key, value FROM settings").fetchall()
    data = {key: "" for key in SETTING_TEXT_KEYS + SETTING_IMAGE_KEYS + SETTING_VIDEO_KEYS}
    data.update({row["key"]: row["value"] for row in rows})
    return data

def save_image(file):
    """Save an uploaded image and return its URL path, or None if the file is not allowed."""
    if not file or not file.filename or not allowed_file(file.filename):
        return None
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > MAX_IMAGE_BYTES:
        return None
    stem, ext = os.path.splitext(secure_filename(file.filename))
    filename = f"{stem[:40]}_{os.urandom(4).hex()}{ext.lower()}"
    file.save(UPLOAD_DIR / filename)
    return f"/static/uploads/{filename}"

def save_video(file):
    """Save an uploaded video (mp4/webm/mov) and return its URL path, or None if not allowed."""
    if not file or not file.filename or "." not in file.filename:
        return None
    if file.filename.rsplit(".", 1)[1].lower() not in ALLOWED_VIDEO_EXTENSIONS:
        return None
    stem, ext = os.path.splitext(secure_filename(file.filename))
    filename = f"{(stem or 'video')[:40]}_{os.urandom(4).hex()}{ext.lower()}"
    file.save(UPLOAD_DIR / filename)
    return f"/static/uploads/{filename}"

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapper

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@app.context_processor
def asset_version():
    # changes whenever the stylesheet changes, so browsers never show an old copy
    try:
        return {"asset_v": int(os.path.getmtime(os.path.join(app.static_folder, "css", "public.css")))}
    except OSError:
        return {"asset_v": 0}

@app.get("/")
def menu():
    return render_template("menu.html", page="home")

@app.get("/info")
def info():
    return render_template("menu.html", page="info")

@app.get("/book")
def menu_book():
    return render_template("menu_flipbook.html")

@app.get("/api/settings")
def api_settings():
    return jsonify(get_settings())

@app.get("/api/dishes")
def api_dishes():
    with get_db() as db:
        rows = db.execute("SELECT * FROM dishes WHERE available=1 ORDER BY sort_order,id").fetchall()
    return jsonify([dict(row) for row in rows])

@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")
        if password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            flash("تم تسجيل الدخول بنجاح.", "success")
            return redirect(url_for("admin"))
        flash("كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")

@app.get("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/admin/qr")
@admin_required
def admin_qr():
    return render_template("qr.html", settings=get_settings(), host_url=request.host_url.rstrip("/"))

@app.get("/admin")
@admin_required
def admin():
    with get_db() as db:
        dishes = db.execute("SELECT * FROM dishes ORDER BY sort_order,id").fetchall()
    return render_template("admin.html", dishes=dishes, settings=get_settings())

@app.post("/admin/dishes/save")
@admin_required
def save_dish():
    dish_id = request.form.get("dish_id", "").strip()
    category = request.form.get("category", "seafood").strip()
    name_ar = request.form.get("name_ar", "").strip()
    name_en = request.form.get("name_en", "").strip()
    if not name_ar:
        flash("يرجى إدخال اسم الطبق بالعربية.", "error")
        return redirect(url_for("admin"))
    if not name_en:
        name_en = name_ar
    try:
        price_text = request.form.get("price", "").strip()
        price = float(price_text) if price_text else None
        if price is not None and price < 0:
            raise ValueError
    except ValueError:
        flash("يرجى إدخال سعر صحيح أو ترك خانة السعر فارغة.", "error")
        return redirect(url_for("admin"))

    image = request.form.get("existing_image", "").strip()
    file = request.files.get("image_file")
    if file and file.filename:
        file.stream.seek(0, os.SEEK_END)
        too_big = file.stream.tell() > MAX_IMAGE_BYTES
        file.stream.seek(0)
        if not allowed_file(file.filename) or too_big:
            flash("الصورة غير مدعومة أو أكبر من 5 ميغابايت. استخدم PNG أو JPG أو WEBP.", "error")
            return redirect(url_for("admin"))
        filename = secure_filename(file.filename)
        stem, ext = os.path.splitext(filename)
        filename = f"{stem[:40]}_{os.urandom(4).hex()}{ext.lower()}"
        file.save(UPLOAD_DIR / filename)
        image = f"/static/uploads/{filename}"

    values = (
        category, name_ar, name_en,
        request.form.get("description_ar", "").strip(),
        request.form.get("description_en", "").strip(),
        price,
        request.form.get("price_note_ar", "").strip(),
        request.form.get("price_note_en", "").strip(),
        image,
        1 if request.form.get("available") == "on" else 0,
        0,
        int(request.form.get("sort_order", "0") or 0)
    )
    with get_db() as db:
        if dish_id:
            db.execute("""
                UPDATE dishes SET category=?,name_ar=?,name_en=?,description_ar=?,description_en=?,
                price=?,price_note_ar=?,price_note_en=?,image=?,available=?,is_sample=?,sort_order=?
                WHERE id=?
            """, values + (int(dish_id),))
        else:
            db.execute("""
                INSERT INTO dishes
                (category,name_ar,name_en,description_ar,description_en,price,price_note_ar,price_note_en,image,available,is_sample,sort_order)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, values)
    flash("تم حفظ الطبق.", "success")
    return redirect(url_for("admin"))

@app.post("/admin/dishes/<int:dish_id>/delete")
@admin_required
def delete_dish(dish_id):
    with get_db() as db:
        db.execute("DELETE FROM dishes WHERE id=?", (dish_id,))
    flash("تم حذف الطبق.", "success")
    return redirect(url_for("admin"))

@app.post("/admin/dishes/<int:dish_id>/toggle")
@admin_required
def toggle_dish(dish_id):
    with get_db() as db:
        db.execute("UPDATE dishes SET available=CASE WHEN available=1 THEN 0 ELSE 1 END WHERE id=?", (dish_id,))
    return redirect(url_for("admin"))

@app.post("/admin/settings/save")
@admin_required
def save_settings():
    current = get_settings()
    updates = {key: request.form.get(key, "").strip() for key in SETTING_TEXT_KEYS}
    for key in SETTING_IMAGE_KEYS:
        if request.form.get(f"remove_{key}") == "on":
            updates[key] = ""
            continue
        file = request.files.get(key)
        if file and file.filename:
            url = save_image(file)
            if url is None:
                flash("الصورة غير مدعومة أو أكبر من 5 ميغابايت. استخدم PNG أو JPG أو WEBP.", "error")
                return redirect(url_for("admin"))
            updates[key] = url
        else:
            updates[key] = current.get(key, "")
    if request.form.get("remove_video_file") == "on":
        updates["video_file"] = ""
    else:
        vfile = request.files.get("video_file")
        if vfile and vfile.filename:
            vurl = save_video(vfile)
            if vurl is None:
                flash("صيغة الفيديو غير مدعومة. استخدم MP4 أو WEBM أو MOV.", "error")
                return redirect(url_for("admin"))
            updates["video_file"] = vurl
        else:
            updates["video_file"] = current.get("video_file", "")
    with get_db() as db:
        for key, value in updates.items():
            db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    flash("تم حفظ معلومات المطعم.", "success")
    return redirect(url_for("admin"))

@app.errorhandler(413)
def too_large(_error):
    flash("حجم الملف كبير جداً (الصور حتى 5 ميغابايت، والفيديو حتى 80 ميغابايت).", "error")
    return redirect(url_for("admin"))

init_db()
init_settings()

def lan_ip():
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return None

if __name__ == "__main__":
    PORT = int(os.environ.get("FISHTOWN_PORT", "5004"))
    HOST = os.environ.get("FISHTOWN_HOST", "127.0.0.1")
    PHONE_MODE = HOST == "0.0.0.0"
    print(f"Fish Town is running at http://127.0.0.1:{PORT}")
    print(f"Admin login: http://127.0.0.1:{PORT}/admin")
    if PHONE_MODE:
        ip = lan_ip()
        if ip:
            print(f"ON YOUR PHONE (same Wi-Fi): http://{ip}:{PORT}")
        else:
            print("Phone mode is on, but no Wi-Fi/network address was found.")
    if os.environ.get("FISHTOWN_ADMIN_PASSWORD"):
        print(f"Admin password: loaded from FISHTOWN_ADMIN_PASSWORD ({len(ADMIN_PASSWORD)} characters)")
    else:
        print("Admin password: DEFAULT ChangeMe123! (set FISHTOWN_ADMIN_PASSWORD before going online)")
    # The debugger is only enabled when the server is reachable from this computer alone.
    app.run(host=HOST, port=PORT, debug=not PHONE_MODE)
