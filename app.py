import csv
import io
import math
import os
import random
import re
from datetime import datetime, timedelta

import requests
from dotenv import load_dotenv
from flask import Flask, Response, flash, has_request_context, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import BadRequestKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from models import Booking, PriceAlert, SMSLog, User, Warehouse, db


load_dotenv(override=False)

FAST2SMS_KEY = os.getenv("FAST2SMS_API_KEY")
SMS_ALERT_COOLDOWN_MINUTES = int(os.getenv("SMS_ALERT_COOLDOWN_MINUTES", "30"))


def send_sms(to_number, message, user_id=None):
    """Record every app SMS attempt, then send through Fast2SMS when configured."""
    print(f"[SMS LOG] To: {to_number} | Msg: {message}")

    log_user_id = user_id
    if log_user_id is None and has_request_context():
        log_user_id = session.get("user_id")

    if log_user_id:
        try:
            new_log = SMSLog(user_id=log_user_id, to_phone=to_number, message=message)
            db.session.add(new_log)
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            print(f"[DB LOG ERROR] {exc}")
    else:
        print("[SMS LOG] Skipped DB log because no user_id was available.")

    if not FAST2SMS_KEY:
        print("[SMS] FAST2SMS_API_KEY is not set. Demo fallback: logged SMS without external delivery.")
        return True

    try:
        response = requests.post(
            "https://www.fast2sms.com/dev/bulkV2",
            data={
                "message": message,
                "language": "english",
                "route": "q",
                "numbers": to_number,
            },
            headers={
                "authorization": FAST2SMS_KEY,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=15,
        )
        res_data = response.json()
        if res_data.get("return"):
            print(f"[FAST2SMS] SMS sent successfully to {to_number}")
            return True

        print(f"[FAST2SMS ERROR] {res_data.get('message')}")
        return False
    except Exception as exc:
        print(f"[FAST2SMS EXCEPTION] {exc}")
        return False


def should_send_iot_sms(user_id, warehouse_name):
    cutoff = datetime.utcnow() - timedelta(minutes=SMS_ALERT_COOLDOWN_MINUTES)
    alert_prefix = f"CRITICAL ALERT: {warehouse_name}"
    recent_alert = (
        SMSLog.query.filter(
            SMSLog.user_id == user_id,
            SMSLog.message.like(f"{alert_prefix}%"),
            SMSLog.created_at >= cutoff,
        )
        .order_by(SMSLog.created_at.desc())
        .first()
    )
    return recent_alert is None


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "agrostore-secret-2025")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

if DATABASE_URL:
    app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": 5,
        "max_overflow": 10,
    }
    print("[DB] Connected to Supabase PostgreSQL")
else:
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "agrostore.db")
    print("[DB] Using local SQLite database (set DATABASE_URL for Supabase)")

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db.init_app(app)

try:
    with app.app_context():
        db.session.execute(text("SELECT 1"))
    print("[DB] Connection check passed.")
except SQLAlchemyError as exc:
    print("[DB ERROR] Could not verify database connection. Check DATABASE_URL and Supabase network access.")
    print(f"[DB ERROR DETAIL] {exc}")

ADMIN_ROLES = {"admin", "super_admin", "warehouse_admin"}
SUPER_ADMIN_ROLES = {"admin", "super_admin"}


def wants_json_response():
    return request.path.startswith("/api/") or request.is_json


@app.errorhandler(SQLAlchemyError)
def handle_database_error(exc):
    db.session.rollback()
    print(f"[DB ERROR] {exc}")
    message = "Database is temporarily unavailable. Please check the connection and try again."
    if wants_json_response():
        return jsonify({"success": False, "error": message}), 503
    flash(message, "danger")
    return redirect(url_for("index"))


@app.errorhandler(BadRequestKeyError)
def handle_missing_form_field(exc):
    message = "A required form field was missing. Please check the form and submit again."
    if wants_json_response():
        return jsonify({"success": False, "error": message}), 400
    flash(message, "danger")
    return redirect(request.referrer or url_for("index"))


def login_required(f):
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def farmer_required(f):
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "farmer":
            flash("Farmer access only.", "danger")
            return redirect(url_for("admin_panel") if session.get("role") in ADMIN_ROLES else url_for("index"))
        return f(*args, **kwargs)

    return decorated


def admin_required(f):
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session or session.get("role") not in ADMIN_ROLES:
            flash("Admin access only.", "danger")
            return redirect(url_for("index"))
        return f(*args, **kwargs)

    return decorated


def super_admin_required(f):
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session or session.get("role") not in SUPER_ADMIN_ROLES:
            flash("Super Admin access required for this action.", "danger")
            return redirect(url_for("admin_panel"))
        return f(*args, **kwargs)

    return decorated


def current_user():
    if "user_id" in session:
        return User.query.get(session["user_id"])
    return None


def is_valid_phone(phone):
    return bool(re.fullmatch(r"\+?[0-9]{10,15}", phone or ""))


def form_float(field, label, minimum=None, maximum=None):
    raw_value = request.form.get(field, "").strip()
    try:
        value = float(raw_value)
    except ValueError:
        raise ValueError(f"{label} must be a valid number.")

    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"{label} must be at most {maximum}.")
    return value


def form_int(field, label, minimum=None, maximum=None):
    raw_value = request.form.get(field, "").strip()
    try:
        value = int(raw_value)
    except ValueError:
        raise ValueError(f"{label} must be a valid whole number.")

    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"{label} must be at most {maximum}.")
    return value


def stable_price_delta(crop, date, amplitude):
    seed = sum(ord(char) for char in crop) + date.toordinal()
    wave = math.sin(seed * 0.17) + math.cos(seed * 0.07)
    return round(wave * amplitude, 2)


# Public routes
@app.route("/")
def index():
    warehouses = Warehouse.query.limit(3).all()
    return render_template("index.html", warehouses=warehouses, user=current_user())


# Authentication routes
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        phone = request.form["phone"].strip()
        email = request.form.get("email", "").strip() or None
        password = request.form["password"]

        if not is_valid_phone(phone):
            flash("Enter a valid phone number with 10 to 15 digits.", "danger")
            return redirect(url_for("register"))
        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return redirect(url_for("register"))
        if User.query.filter_by(phone=phone).first():
            flash("Phone number already registered.", "danger")
            return redirect(url_for("register"))

        user = User(name=name, phone=phone, email=email, password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.commit()

        session["user_id"] = user.id
        session["role"] = user.role
        session["name"] = user.name

        db.session.add(
            PriceAlert(
                user_id=user.id,
                crop_name="General",
                message=f"Welcome to AgroStore, {name}! Your account is active.",
                alert_type="booking",
            )
        )
        db.session.commit()

        flash("Registration successful! Welcome to AgroStore.", "success")
        return redirect(url_for("dashboard"))

    return render_template("auth/register.html", user=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = request.form["phone"].strip()
        password = request.form["password"]
        user = User.query.filter_by(phone=phone).first()

        if user and check_password_hash(user.password_hash, password):
            session["user_id"] = user.id
            session["role"] = user.role
            session["name"] = user.name
            flash(f"Welcome back, {user.name}!", "success")
            if user.role in ["admin", "super_admin", "warehouse_admin"]:
                return redirect(url_for("admin_panel"))
            return redirect(url_for("dashboard"))

        flash("Invalid phone or password.", "danger")

    return render_template("auth/login.html", user=None)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# Farmer routes
@app.route("/dashboard")
@farmer_required
def dashboard():
    user = current_user()
    bookings = Booking.query.filter_by(user_id=user.id).order_by(Booking.created_at.desc()).all()
    alerts = (
        PriceAlert.query.filter((PriceAlert.user_id == user.id) | (PriceAlert.user_id == None))
        .order_by(PriceAlert.sent_at.desc())
        .limit(5)
        .all()
    )
    total_kg = sum(b.quantity_kg for b in bookings if b.status == "confirmed")
    total_cost = sum(b.total_cost for b in bookings if b.status == "confirmed")
    active_warehouses = [b.warehouse for b in bookings if b.status == "confirmed"]
    avg_temp = sum(w.temperature for w in active_warehouses) / len(active_warehouses) if active_warehouses else 0
    avg_hum = sum(w.humidity for w in active_warehouses) / len(active_warehouses) if active_warehouses else 0
    max_risk = max([w.spoilage_risk for w in active_warehouses]) if active_warehouses else 0

    return render_template(
        "farmer/dashboard.html",
        user=user,
        bookings=bookings,
        alerts=alerts,
        total_kg=total_kg,
        total_cost=total_cost,
        avg_temp=avg_temp,
        avg_hum=avg_hum,
        max_risk=max_risk,
    )


@app.route("/warehouses")
@farmer_required
def warehouses():
    q = request.args.get("q", "").strip()
    query = Warehouse.query
    if q:
        query = query.filter(Warehouse.location.ilike(f"%{q}%") | Warehouse.name.ilike(f"%{q}%"))
    return render_template("farmer/warehouses.html", warehouses=query.all(), user=current_user(), q=q)


@app.route("/book/<int:wid>", methods=["GET", "POST"])
@farmer_required
def book(wid):
    warehouse = Warehouse.query.get_or_404(wid)
    user = current_user()

    if request.method == "POST":
        crop = request.form["crop_name"].strip()
        try:
            qty = form_float("quantity_kg", "Quantity", minimum=0.01)
            days = form_int("days", "Storage days", minimum=1)
            observed_available_kg = form_float("observed_available_kg", "Observed capacity", minimum=0)
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("book", wid=wid))

        if not crop:
            flash("Crop name is required.", "danger")
            return redirect(url_for("book", wid=wid))

        locked_warehouse = Warehouse.query.filter_by(id=wid).with_for_update().first()
        if not locked_warehouse:
            flash("Warehouse no longer exists.", "danger")
            return redirect(url_for("warehouses"))

        if abs(locked_warehouse.available_kg - observed_available_kg) > 0.001:
            db.session.rollback()
            flash("Warehouse capacity changed while you were booking. Please review the latest availability and try again.", "warning")
            return redirect(url_for("book", wid=wid))

        if qty > locked_warehouse.available_kg:
            db.session.rollback()
            flash(f"Only {locked_warehouse.available_kg} kg available in this warehouse.", "danger")
            return redirect(url_for("book", wid=wid))

        cost = round(qty * locked_warehouse.price_per_kg * days, 2)
        booking = Booking(
            user_id=user.id,
            warehouse_id=locked_warehouse.id,
            crop_name=crop,
            quantity_kg=qty,
            days=days,
            total_cost=cost,
        )
        locked_warehouse.available_kg -= qty
        db.session.add(booking)
        db.session.add(
            PriceAlert(
                user_id=user.id,
                crop_name=crop,
                message=f"Booking confirmed: {qty}kg of {crop} at {locked_warehouse.name} for {days} days. Cost: Rs {cost}",
                alert_type="booking",
            )
        )
        db.session.commit()
        flash("Booking confirmed!", "success")
        return redirect(url_for("my_bookings"))

    return render_template("farmer/book.html", warehouse=warehouse, user=user)


@app.route("/bookings")
@farmer_required
def my_bookings():
    user = current_user()
    bookings = Booking.query.filter_by(user_id=user.id).order_by(Booking.created_at.desc()).all()
    return render_template("farmer/bookings.html", bookings=bookings, user=user)


@app.route("/profile", methods=["GET", "POST"])
@farmer_required
def profile():
    user = current_user()
    if request.method == "POST":
        user.name = request.form["name"].strip()
        user.email = request.form.get("email", "").strip() or None
        db.session.commit()
        flash("Profile updated successfully!", "success")
        return redirect(url_for("profile"))

    stats = {
        "total_bookings": Booking.query.filter_by(user_id=user.id).count(),
        "active_bookings": Booking.query.filter_by(user_id=user.id, status="confirmed").count(),
        "total_spent": sum(b.total_cost for b in Booking.query.filter_by(user_id=user.id, status="confirmed").all()),
    }
    return render_template("farmer/profile.html", user=user, stats=stats)


@app.route("/booking/receipt/<int:bid>")
@login_required
def booking_receipt(bid):
    user = current_user()
    booking = Booking.query.get_or_404(bid)
    allowed = booking.user_id == user.id or user.role in SUPER_ADMIN_ROLES
    if user.role == "warehouse_admin":
        allowed = booking.warehouse_id == user.warehouse_id
    if not allowed:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("admin_panel") if user.role in ADMIN_ROLES else url_for("my_bookings"))
    return render_template("farmer/receipt.html", booking=booking, user=user)


@app.route("/cancel_booking/<int:bid>", methods=["POST"])
@farmer_required
def cancel_booking(bid):
    booking = Booking.query.filter_by(id=bid).with_for_update().first_or_404()
    user = current_user()
    if booking.user_id != user.id:
        flash("Unauthorized.", "danger")
        return redirect(url_for("my_bookings"))

    if booking.status != "confirmed":
        flash("Only confirmed bookings can be cancelled.", "warning")
        return redirect(url_for("my_bookings"))

    warehouse = Warehouse.query.filter_by(id=booking.warehouse_id).with_for_update().first()
    if not warehouse:
        flash("Cannot cancel because the warehouse no longer exists.", "danger")
        return redirect(url_for("my_bookings"))

    booking.status = "cancelled"
    warehouse.available_kg = min(warehouse.capacity_kg, warehouse.available_kg + booking.quantity_kg)
    db.session.add(
        PriceAlert(
            user_id=user.id,
            crop_name=booking.crop_name,
            message=f"Booking cancelled: {booking.quantity_kg}kg of {booking.crop_name} at {warehouse.name}.",
            alert_type="booking",
        )
    )
    db.session.commit()
    flash("Booking cancelled and capacity restored.", "info")

    return redirect(url_for("my_bookings"))


# Admin routes
@app.route("/admin")
@admin_required
def admin_panel():
    user = current_user()
    if user.role in SUPER_ADMIN_ROLES:
        warehouse_list = Warehouse.query.all()
        bookings = Booking.query.order_by(Booking.created_at.desc()).all()
        total_users = User.query.filter_by(role="farmer").count()
    else:
        warehouse_list = Warehouse.query.filter_by(id=user.warehouse_id).all()
        bookings = Booking.query.filter_by(warehouse_id=user.warehouse_id).order_by(Booking.created_at.desc()).all()
        total_users = (
            db.session.query(User.id)
            .join(Booking, Booking.user_id == User.id)
            .filter(User.role == "farmer", Booking.warehouse_id == user.warehouse_id)
            .distinct()
            .count()
        )

    return render_template("admin/panel.html", user=user, warehouses=warehouse_list, bookings=bookings, total_users=total_users)


@app.route("/admin/warehouse/add", methods=["GET", "POST"])
@admin_required
def add_warehouse():
    user = current_user()
    if user.role == "warehouse_admin":
        flash("Only super admins can add warehouses.", "danger")
        return redirect(url_for("admin_panel"))

    if request.method == "POST":
        try:
            capacity = form_float("capacity_kg", "Warehouse capacity", minimum=1)
            price_per_kg = form_float("price_per_kg", "Service rate", minimum=0.01)
            temperature = form_float("temperature", "Temperature", minimum=-10, maximum=60)
            humidity = form_float("humidity", "Humidity", minimum=0, maximum=100)
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("add_warehouse"))

        name = request.form["name"].strip()
        location = request.form["location"].strip()
        if not name or not location:
            flash("Warehouse name and location are required.", "danger")
            return redirect(url_for("add_warehouse"))

        warehouse = Warehouse(
            name=name,
            location=location,
            capacity_kg=capacity,
            available_kg=capacity,
            price_per_kg=price_per_kg,
            temperature=temperature,
            humidity=humidity,
        )
        db.session.add(warehouse)
        db.session.commit()
        flash("Warehouse added successfully!", "success")
        return redirect(url_for("admin_panel"))

    return render_template("admin/add_warehouse.html", user=user)


@app.route("/admin/warehouse/update/<int:wid>", methods=["POST"])
@admin_required
def update_warehouse(wid):
    user = current_user()
    warehouse = Warehouse.query.get_or_404(wid)
    if user.role == "warehouse_admin" and user.warehouse_id != warehouse.id:
        flash("You can only update your assigned warehouse.", "danger")
        return redirect(url_for("admin_panel"))

    try:
        available_kg = form_float("available_kg", "Available capacity", minimum=0, maximum=warehouse.capacity_kg)
        temperature = form_float("temperature", "Temperature", minimum=-10, maximum=60)
        humidity = form_float("humidity", "Humidity", minimum=0, maximum=100)
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("admin_panel"))

    warehouse.available_kg = available_kg
    warehouse.temperature = temperature
    warehouse.humidity = humidity
    db.session.commit()
    flash("Warehouse updated.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/api/admin_analytics")
@admin_required
def admin_analytics():
    user = current_user()
    today = datetime.now()
    labels = [(today - timedelta(days=i)).strftime("%d %b") for i in range(6, -1, -1)]
    revenue_data = []

    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day.replace(hour=23, minute=59, second=59, microsecond=999999)
        query = db.session.query(db.func.sum(Booking.total_cost)).filter(
            Booking.created_at >= day_start,
            Booking.created_at <= day_end,
            Booking.status == "confirmed",
        )
        if user.role == "warehouse_admin":
            query = query.filter(Booking.warehouse_id == user.warehouse_id)
        revenue_data.append(float(query.scalar() or 0))

    crop_query = db.session.query(Booking.crop_name, db.func.count(Booking.id)).filter(Booking.status == "confirmed")
    if user.role == "warehouse_admin":
        crop_query = crop_query.filter(Booking.warehouse_id == user.warehouse_id)
    crops = crop_query.group_by(Booking.crop_name).all()

    if user.role == "warehouse_admin":
        warehouse_list = Warehouse.query.filter_by(id=user.warehouse_id).all()
    else:
        warehouse_list = Warehouse.query.all()

    return jsonify(
        {
            "revenue_labels": labels,
            "revenue_data": revenue_data,
            "crop_labels": [crop[0] for crop in crops],
            "crop_data": [crop[1] for crop in crops],
            "warehouse_labels": [warehouse.name for warehouse in warehouse_list],
            "warehouse_data": [warehouse.utilization for warehouse in warehouse_list],
        }
    )


@app.route("/admin/manage_admins", methods=["GET", "POST"])
@super_admin_required
def manage_admins():
    if request.method == "POST":
        name = request.form["name"].strip()
        phone = request.form["phone"].strip()
        password = request.form["password"]
        warehouse_id = request.form.get("warehouse_id")

        if not is_valid_phone(phone):
            flash("Enter a valid phone number with 10 to 15 digits.", "danger")
            return redirect(url_for("manage_admins"))
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return redirect(url_for("manage_admins"))
        elif not name:
            flash("Admin name is required.", "danger")
            return redirect(url_for("manage_admins"))
        elif User.query.filter_by(phone=phone).first():
            flash("Admin with this phone already exists.", "danger")
            return redirect(url_for("manage_admins"))
        else:
            role = "warehouse_admin" if warehouse_id else "super_admin"
            db.session.add(
                User(
                    name=name,
                    phone=phone,
                    password_hash=generate_password_hash(password),
                    role=role,
                    warehouse_id=warehouse_id if warehouse_id else None,
                )
            )
            db.session.commit()
            flash(f"{role.replace('_', ' ').title()} {name} created successfully.", "success")

    admins = User.query.filter(User.role.in_(["admin", "warehouse_admin", "super_admin"])).all()
    warehouse_list = Warehouse.query.all()
    return render_template("admin/manage_admins.html", user=current_user(), admins=admins, warehouses=warehouse_list)


@app.route("/admin/export/bookings")
@admin_required
def export_bookings():
    user = current_user()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Farmer", "Warehouse", "Crop", "Quantity (kg)", "Days", "Total Cost", "Status", "Date"])

    query = Booking.query
    if user.role == "warehouse_admin":
        query = query.filter_by(warehouse_id=user.warehouse_id)

    for booking in query.all():
        writer.writerow(
            [
                booking.id,
                booking.farmer.name,
                booking.warehouse.name,
                booking.crop_name,
                booking.quantity_kg,
                booking.days,
                booking.total_cost,
                booking.status,
                booking.created_at.strftime("%Y-%m-%d %H:%M"),
            ]
        )

    output.seek(0)
    return Response(
        output.read(),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=agrostore_bookings_export.csv"},
    )


@app.route("/admin/broadcast/status", methods=["POST"])
@admin_required
def broadcast_status():
    now_str = datetime.now().strftime("%d %b, %H:%M")
    custom_msg = request.json.get("message") if request.is_json and request.json else None
    active_query = Booking.query.filter_by(status="confirmed")
    user = current_user()
    if user.role == "warehouse_admin":
        active_query = active_query.filter_by(warehouse_id=user.warehouse_id)
    active_bookings = active_query.all()
    processed_users = set()
    sent_count = 0
    failed_count = 0

    for booking in active_bookings:
        if booking.user_id in processed_users:
            continue

        if custom_msg:
            msg = f"AgroStore Alert: {custom_msg}"
        else:
            msg = (
                f"AgroStore Status ({now_str}): Your storage at {booking.warehouse.name} "
                f"is {booking.warehouse.temperature} C with {booking.warehouse.humidity}% Humidity. "
                "All systems normal."
            )

        if send_sms(booking.farmer.phone, msg, user_id=booking.user_id):
            sent_count += 1
        else:
            failed_count += 1
        processed_users.add(booking.user_id)

    return jsonify(
        {
            "success": failed_count == 0,
            "sent_to": sent_count,
            "failed": failed_count,
            "message": "SMS alert completed." if failed_count == 0 else "Some SMS messages could not be delivered. Check Fast2SMS settings.",
        }
    )


# AI routes
@app.route("/ai/market")
@login_required
def market_compare():
    return render_template("ai/market.html", user=current_user())


@app.route("/api/market_data")
@login_required
def market_data():
    crops = ["Rice", "Turmeric", "Tea", "Banana", "Cotton", "Coconut", "Groundnut"]
    base_prices = {"Rice": 45, "Turmeric": 110, "Tea": 250, "Banana": 35, "Cotton": 85, "Coconut": 40, "Groundnut": 75}
    data = []

    for crop in crops:
        avg = base_prices.get(crop, 50)
        current = random.uniform(avg * 0.8, avg * 1.3)
        data.append({"crop": crop, "current": round(current, 2), "average": avg, "status": "Above" if current > avg else "Below"})

    return jsonify({"market": data, "recommendation": max(data, key=lambda item: item["current"] - item["average"])})


@app.route("/ai/price")
@login_required
def ai_price():
    return render_template("ai/price_prediction.html", user=current_user())


@app.route("/api/price_data")
@login_required
def price_data():
    import joblib
    import pandas as pd

    crop = request.args.get("crop", "Wheat")
    today = datetime.now()
    model_path = os.path.join(BASE_DIR, f"ml_models/model_{crop}.pkl")
    csv_path = os.path.join(BASE_DIR, "ml_models/historical_prices.csv")
    hist_labels, hist_data, fore_labels, fore_data = [], [], [], []
    recommendation = "HOLD & STORE"
    change_pct = 0.0

    if os.path.exists(model_path) and os.path.exists(csv_path):
        try:
            model = joblib.load(model_path)
            df = pd.read_csv(csv_path)
            df["Date"] = pd.to_datetime(df["Date"])
            crop_df = df[df["Crop"] == crop].sort_values("Date").tail(30).copy()

            for _, row in crop_df.iterrows():
                hist_labels.append(row["Date"].strftime("%d %b"))
                hist_data.append(round(row["Price"], 2))

            if hist_data:
                last_csv_date = crop_df.iloc[-1]["Date"]
                days_to_bridge = (today - last_csv_date).days
                current_bridge_price = hist_data[-1]
                for i in range(1, max(0, days_to_bridge) + 1):
                    bridge_date = last_csv_date + timedelta(days=i)
                    hist_labels.append(bridge_date.strftime("%d %b"))
                    current_bridge_price = max(800, current_bridge_price + stable_price_delta(crop, bridge_date, 12))
                    hist_data.append(round(current_bridge_price, 2))

                lag_1 = hist_data[-1]
                lag_2 = hist_data[-2] if len(hist_data) > 1 else lag_1
                for i in range(1, 16):
                    next_date = today + timedelta(days=i)
                    fore_labels.append(next_date.strftime("%d %b"))
                    features = pd.DataFrame(
                        [{"DayOfYear": next_date.timetuple().tm_yday, "Month": next_date.month, "Lag_1": lag_1, "Lag_2": lag_2}]
                    )
                    pred_price = max(800, model.predict(features)[0])
                    fore_data.append(round(pred_price, 2))
                    lag_2 = lag_1
                    lag_1 = pred_price

                recommendation = "SELL NOW" if fore_data[-1] < hist_data[-1] else "HOLD & STORE"
                change_pct = round(((fore_data[-1] - hist_data[-1]) / hist_data[-1]) * 100, 1)
                return jsonify(
                    {
                        "hist_labels": hist_labels,
                        "hist_data": hist_data,
                        "fore_labels": fore_labels,
                        "fore_data": fore_data,
                        "recommendation": recommendation,
                        "change_pct": change_pct,
                        "current_price": hist_data[-1],
                        "forecast_type": "model_based_demo",
                        "forecast_label": "Model-based demo forecast",
                    }
                )
        except Exception as exc:
            print(f"[ML Prediction Error]: {exc}")
    else:
        print(f"[ML Prediction] Missing model or data for {crop}; using deterministic demo fallback.")

    base = {"Rice": 4500, "Turmeric": 11000, "Tea": 25000, "Banana": 3500, "Cotton": 8500, "Coconut": 4000, "Groundnut": 7500}.get(crop, 5000)
    for i in range(30, 0, -1):
        date = today - timedelta(days=i)
        hist_labels.append(date.strftime("%d %b"))
        base = max(800, base + stable_price_delta(crop, date, 65))
        hist_data.append(round(base, 2))

    forecast_price = hist_data[-1]
    trend = 1 if stable_price_delta(crop, today, 1) >= 0 else -1
    for i in range(1, 16):
        date = today + timedelta(days=i)
        fore_labels.append(date.strftime("%d %b"))
        forecast_price = max(800, forecast_price + trend * 45 + stable_price_delta(crop, date, 35))
        fore_data.append(round(forecast_price, 2))

    recommendation = "SELL NOW" if fore_data[-1] < fore_data[0] else "HOLD & STORE"
    change_pct = round(((fore_data[-1] - hist_data[-1]) / hist_data[-1]) * 100, 1) if hist_data else 0
    return jsonify(
        {
            "hist_labels": hist_labels,
            "hist_data": hist_data,
            "fore_labels": fore_labels,
            "fore_data": fore_data,
            "recommendation": recommendation,
            "change_pct": change_pct,
            "current_price": hist_data[-1] if hist_data else 0,
            "forecast_type": "deterministic_demo_fallback",
            "forecast_label": "Deterministic demo fallback",
            "fallback_reason": "Model file or historical data was unavailable, so a stable demo forecast was used.",
        }
    )


# IoT routes
@app.route("/iot/calculator", methods=["GET", "POST"])
@login_required
def spoilage_calc():
    result = None
    if request.method == "POST":
        crop = request.form.get("crop", "").strip()
        try:
            temp = form_float("temp", "Temperature", minimum=-10, maximum=60)
            hum = form_float("hum", "Humidity", minimum=0, maximum=100)
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("spoilage_calc"))

        if not crop:
            flash("Crop selection is required.", "danger")
            return redirect(url_for("spoilage_calc"))

        base_days = 365 if crop == "Turmeric" else (180 if crop in ["Rice", "Wheat"] else (120 if crop == "Coconut" else 30))
        sensitivity = 1.0
        if crop in ["Banana", "Tomatoes"]:
            sensitivity = 2.5
        elif crop in ["Tea", "Onions"]:
            sensitivity = 1.5

        temp_penalty = max(0, (temp - 15) * 5 * sensitivity)
        hum_penalty = max(0, (hum - 55) * 2 * sensitivity)
        estimated_days = max(1, base_days - temp_penalty - hum_penalty)
        risk = "Low" if estimated_days > 45 else ("Medium" if estimated_days > 15 else "High")
        result = {"crop": crop, "days": int(estimated_days), "risk": risk}

    return render_template("iot/calculator.html", user=current_user(), result=result)


@app.route("/iot/monitor")
@login_required
def iot_monitor():
    return render_template("iot/monitoring.html", user=current_user())


@app.route("/api/iot_data")
@login_required
def iot_data():
    user = current_user()
    warehouse_query = Warehouse.query
    if user.role == "warehouse_admin":
        warehouse_query = warehouse_query.filter_by(id=user.warehouse_id)

    data = []
    for warehouse in warehouse_query.all():
        if warehouse.cooling_status:
            warehouse.temperature = round(max(2.0, warehouse.temperature - 0.2), 2)
        else:
            warehouse.temperature = round(min(35.0, warehouse.temperature + 0.05), 2)

        if warehouse.ventilation_status:
            warehouse.humidity = round(max(40.0, warehouse.humidity - 0.5), 2)
        else:
            warehouse.humidity = round(min(90.0, warehouse.humidity + 0.1), 2)

        db.session.commit()
        temp = round(warehouse.temperature, 2)
        hum = round(warehouse.humidity, 2)
        risk = min(100, max(0, int((max(0, temp - 4) / 30) * 60 + (max(0, hum - 60) / 40) * 40)))
        sms_status = "not_required"

        if risk > 85:
            if should_send_iot_sms(user.id, warehouse.name):
                delivered_or_logged = send_sms(
                    user.phone,
                    f"CRITICAL ALERT: {warehouse.name} temperature is {temp} C with {risk}% spoilage risk.",
                    user_id=user.id,
                )
                sms_status = "sent_or_logged" if delivered_or_logged else "failed"
            else:
                sms_status = "cooldown_skipped"

        data.append(
            {
                "id": warehouse.id,
                "name": warehouse.name,
                "location": warehouse.location,
                "temperature": temp,
                "humidity": hum,
                "spoilage_risk": risk,
                "cooling": warehouse.cooling_status,
                "ventilation": warehouse.ventilation_status,
                "sms_status": sms_status,
            }
        )

    return jsonify(data)


@app.route("/api/iot/toggle", methods=["POST"])
@login_required
def iot_toggle():
    data = request.json or {}
    user = current_user()
    warehouse = Warehouse.query.get(data.get("warehouse_id"))
    if not warehouse:
        return jsonify({"error": "Warehouse not found"}), 404
    if user.role == "warehouse_admin" and warehouse.id != user.warehouse_id:
        return jsonify({"error": "You can only control your assigned warehouse"}), 403

    device = data.get("device")
    if device == "cooling":
        warehouse.cooling_status = not warehouse.cooling_status
    elif device == "ventilation":
        warehouse.ventilation_status = not warehouse.ventilation_status

    db.session.commit()
    return jsonify({"success": True, "cooling": warehouse.cooling_status, "ventilation": warehouse.ventilation_status})


# SMS and alert routes
@app.route("/sms_log")
@login_required
def sms_log():
    logs = SMSLog.query.filter_by(user_id=session["user_id"]).order_by(SMSLog.created_at.desc()).all()
    return render_template("farmer/sms_log.html", logs=logs, user=current_user())


@app.route("/alerts")
@login_required
def alerts():
    user = current_user()
    logs = (
        PriceAlert.query.filter((PriceAlert.user_id == user.id) | (PriceAlert.user_id == None))
        .order_by(PriceAlert.sent_at.desc())
        .all()
    )
    return render_template("farmer/alerts.html", alerts=logs, user=user)


if __name__ == "__main__":
    app.run(debug=True)
