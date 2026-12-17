
import os
import sqlite3
import secrets
from math import radians, sin, cos, sqrt, atan2, isfinite
from functools import wraps
from uuid import uuid4

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


app = Flask(__name__)

# Կարգավորումներ
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-secret-key-before-deployment"
)

app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
print("PROJECT:", BASE_DIR)
print("TEMPLATES:", os.listdir(
    os.path.join(BASE_DIR, "templates")
))
DATABASE = os.path.join(BASE_DIR, "stations.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD_HASH = generate_password_hash(
    os.environ.get("ADMIN_PASSWORD", "ChangeMe123!")
)


# Սկզբնական կայաններ
INITIAL_STATIONS = [
    {
        "id": 1,
        "name": "Երևան Մոլի լիցքավորման կայան",
        "address": "Արշակունյաց պողոտա 34/3",
        "lat": 40.1585,
        "lon": 44.5076,
        "power": 50,
        "price": 110,
        "connector": "CCS2",
        "available": 1,
        "network": "DemoCharge"
    },
    {
        "id": 2,
        "name": "Կասկադի լիցքավորման կայան",
        "address": "Թամանյան փողոց, Կասկադի հարակից տարածք",
        "lat": 40.1912,
        "lon": 44.5155,
        "power": 22,
        "price": 95,
        "connector": "Type 2",
        "available": 1,
        "network": "CityPlug"
    },
    {
        "id": 3,
        "name": "Դալմա Գարդեն Մոլ",
        "address": "Ծիծեռնակաբերդի խճուղի 3",
        "lat": 40.1572,
        "lon": 44.4900,
        "power": 60,
        "price": 125,
        "connector": "CCS2",
        "available": 0,
        "network": "DemoCharge"
    },
    {
        "id": 4,
        "name": "Հանրապետության հրապարակի կայան",
        "address": "Ամիրյան փողոցի հարակից տարածք",
        "lat": 40.1774,
        "lon": 44.5126,
        "power": 11,
        "price": 85,
        "connector": "Type 2",
        "available": 1,
        "network": "CityPlug"
    },
    {
        "id": 5,
        "name": "Աջափնյակի լիցքավորման կայան",
        "address": "Մազմանյան փողոց",
        "lat": 40.2050,
        "lon": 44.4750,
        "power": 40,
        "price": 105,
        "connector": "CCS2",
        "available": 1,
        "network": "VoltWay"
    }
]


# Տվյալների բազայի միացում
def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


# Տվյալների բազայի ստեղծում
def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS stations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                address TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                power REAL NOT NULL,
                price REAL NOT NULL,
                connector TEXT NOT NULL,
                available INTEGER DEFAULT 1,
                network TEXT DEFAULT 'User submitted',
                status TEXT DEFAULT 'pending',
                image TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        count = db.execute(
            "SELECT COUNT(*) FROM stations"
        ).fetchone()[0]

        # Հին կայանները ներմուծում ենք միայն մեկ անգամ
        if count == 0:
            for station in INITIAL_STATIONS:
                db.execute("""
                    INSERT INTO stations (
                        id, name, address, lat, lon,
                        power, price, connector,
                        available, network, status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    station["id"],
                    station["name"],
                    station["address"],
                    station["lat"],
                    station["lon"],
                    station["power"],
                    station["price"],
                    station["connector"],
                    station["available"],
                    station["network"],
                    "approved"
                ))


# CSRF պաշտպանություն՝ ձևերի համար
def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


def validate_csrf():
    submitted = request.form.get("csrf_token", "")
    saved = session.get("csrf_token", "")

    if not saved or not secrets.compare_digest(submitted, saved):
        return False

    return True


# Ադմինի մուտքի ստուգում
def admin_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        return function(*args, **kwargs)
    return wrapper


# Նկարի ֆայլի ստուգում
def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# Հեռավորության հաշվարկ
def distance_km(lat1, lon1, lat2, lon2):
    r = 6371

    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)

    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1))
        * cos(radians(lat2))
        * sin(dlon / 2) ** 2
    )

    return 2 * r * atan2(sqrt(a), sqrt(1 - a))


# Կայանների բազմաչափ գնահատում
def score_stations(stations, weights):
    if not stations:
        return []

    max_power = max(s["power"] for s in stations) or 1
    max_price = max(s["price"] for s in stations) or 1
    max_distance = max(s.get("distance", 0) for s in stations) or 1

    total = sum(weights.values()) or 1

    for s in stations:
        d_score = 1 - (s.get("distance", 0) / max_distance)
        p_score = 1 - (s["price"] / max_price)
        power_score = s["power"] / max_power
        availability_score = 1 if s["available"] else 0

        s["score"] = round(100 * (
            weights["distance"] * d_score
            + weights["price"] * p_score
            + weights["power"] * power_score
            + weights["availability"] * availability_score
        ) / total)

    return sorted(
        stations,
        key=lambda x: (x["score"], x["available"]),
        reverse=True
    )


# Գլխավոր էջ
@app.route("/", methods=["GET", "POST"])
def index():

    values = {
        "lat": request.values.get("lat", "40.1792"),
        "lon": request.values.get("lon", "44.4991"),
        "connector": request.values.get("connector", "Բոլորը"),
        "available_only": request.values.get("available_only") == "on",
        "max_price": request.values.get("max_price", "150"),
        "min_power": request.values.get("min_power", "0"),
        "w_distance": request.values.get("w_distance", "35"),
        "w_price": request.values.get("w_price", "25"),
        "w_power": request.values.get("w_power", "25"),
        "w_availability": request.values.get("w_availability", "15"),
    }

    try:
        user_lat = float(values["lat"])
        user_lon = float(values["lon"])

        if not (
            isfinite(user_lat)
            and isfinite(user_lon)
            and -90 <= user_lat <= 90
            and -180 <= user_lon <= 180
        ):
            raise ValueError()

    except ValueError:
        user_lat, user_lon = 40.1792, 44.4991
        values["lat"] = "40.1792"
        values["lon"] = "44.4991"

    try:
        max_price = float(values["max_price"])
        min_power = float(values["min_power"])

        if not isfinite(max_price) or not isfinite(min_power):
            raise ValueError()

        weights = {
            "distance": max(0, float(values["w_distance"])),
            "price": max(0, float(values["w_price"])),
            "power": max(0, float(values["w_power"])),
            "availability": max(0, float(values["w_availability"])),
        }

        if not all(isfinite(v) for v in weights.values()):
            raise ValueError()

    except ValueError:
        max_price, min_power = 150, 0
        weights = {
            "distance": 35,
            "price": 25,
            "power": 25,
            "availability": 15
        }

    with get_db() as db:
        rows = db.execute("""
            SELECT * FROM stations
            WHERE status = 'approved'
        """).fetchall()

    results = []

    for row in rows:
        s = dict(row)
        s["available"] = bool(s["available"])

        s["distance"] = round(
            distance_km(
                user_lat, user_lon,
                s["lat"], s["lon"]
            ),
            2
        )

        if s["price"] > max_price or s["power"] < min_power:
            continue

        if (
            values["connector"] != "Բոլորը"
            and s["connector"] != values["connector"]
        ):
            continue

        if values["available_only"] and not s["available"]:
            continue

        results.append(s)

    ranked = score_stations(results, weights)

    return render_template(
        "index.html",
        stations=ranked,
        values=values,
        count=len(ranked),
        user_lat=user_lat,
        user_lon=user_lon
    )


# Կայանի առաջարկման էջ
@app.route("/submit", methods=["GET", "POST"])
def submit_station():

    if request.method == "POST":

        if not validate_csrf():
            flash("Ձևի անվտանգության ստուգումը ձախողվեց։ Կրկին փորձիր։")
            return redirect(url_for("submit_station"))

        try:
            name = request.form.get("name", "").strip()
            address = request.form.get("address", "").strip()
            lat = float(request.form.get("lat", ""))
            lon = float(request.form.get("lon", ""))
            power = float(request.form.get("power", ""))
            price = float(request.form.get("price", ""))
            connector = request.form.get("connector", "").strip()
            available = 1 if request.form.get("available") == "on" else 0

            if not all([name, address, connector]):
                raise ValueError()

            if not all(isfinite(v) for v in [lat, lon, power, price]):
                raise ValueError()

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError()

            if power <= 0 or price < 0:
                raise ValueError()

        except (ValueError, TypeError):
            flash("Ստուգիր լրացված տվյալները։")
            return redirect(url_for("submit_station"))

        image = request.files.get("image")
        image_filename = None

        if image and image.filename:
            if not allowed_file(image.filename):
                flash("Թույլատրվում են միայն JPG, JPEG, PNG և WEBP նկարներ։")
                return redirect(url_for("submit_station"))

            extension = secure_filename(image.filename).rsplit(".", 1)[1].lower()
            image_filename = f"{uuid4().hex}.{extension}"

            image.save(
                os.path.join(app.config["UPLOAD_FOLDER"], image_filename)
            )

        with get_db() as db:
            db.execute("""
                INSERT INTO stations (
                    name, address, lat, lon, power,
                    price, connector, available,
                    network, status, image
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                name,
                address,
                lat,
                lon,
                power,
                price,
                connector,
                available,
                "User submitted",
                "pending",
                image_filename
            ))

        flash("Կայանի առաջարկն ուղարկվել է ադմինիստրատորին՝ հաստատման։")
        return redirect(url_for("submit_station"))

    return render_template("submit_station.html")


# Ադմինի մուտք
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if request.method == "POST":

        if not validate_csrf():
            flash("Անվտանգության ստուգումը ձախողվեց։")
            return redirect(url_for("admin_login"))

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if (
            username == ADMIN_USERNAME
            and check_password_hash(ADMIN_PASSWORD_HASH, password)
        ):
            session.clear()
            session["admin_logged_in"] = True
            flash("Մուտքը հաջողվեց։")
            return redirect(url_for("admin_dashboard"))

        flash("Սխալ օգտանուն կամ գաղտնաբառ։")

    return render_template("admin_login.html")


# Ադմինի վահանակ
@app.route("/admin")
@admin_required
def admin_dashboard():

    with get_db() as db:
        pending = db.execute("""
            SELECT * FROM stations
            WHERE status = 'pending'
            ORDER BY created_at DESC
        """).fetchall()

        approved = db.execute("""
            SELECT * FROM stations
            WHERE status = 'approved'
            ORDER BY created_at DESC
        """).fetchall()

        rejected = db.execute("""
            SELECT * FROM stations
            WHERE status = 'rejected'
            ORDER BY created_at DESC
        """).fetchall()

    return render_template(
        "admin_dashboard.html",
        pending=pending,
        approved=approved,
        rejected=rejected
    )


# Կայանի հաստատում
@app.route("/admin/approve/<int:station_id>", methods=["POST"])
@admin_required
def approve_station(station_id):

    if not validate_csrf():
        flash("Անվտանգության ստուգումը ձախողվեց։")
        return redirect(url_for("admin_dashboard"))

    with get_db() as db:
        db.execute("""
            UPDATE stations
            SET status = 'approved'
            WHERE id = ? AND status = 'pending'
        """, (station_id,))

    flash("Կայանը հաստատվեց և կհայտնվի հիմնական էջում։")
    return redirect(url_for("admin_dashboard"))


# Կայանի մերժում
@app.route("/admin/reject/<int:station_id>", methods=["POST"])
@admin_required
def reject_station(station_id):

    if not validate_csrf():
        flash("Անվտանգության ստուգումը ձախողվեց։")
        return redirect(url_for("admin_dashboard"))

    with get_db() as db:
        db.execute("""
            UPDATE stations
            SET status = 'rejected'
            WHERE id = ? AND status = 'pending'
        """, (station_id,))

    flash("Կայանի առաջարկը մերժվեց։")
    return redirect(url_for("admin_dashboard"))


# Ադմինիստրատորի ելք
@app.route("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("index"))


# Ստեղծում ենք տվյալների բազան
init_db()


if __name__ == "__main__":
    app.run(debug=True)
