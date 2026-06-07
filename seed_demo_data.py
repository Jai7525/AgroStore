from datetime import datetime

from werkzeug.security import generate_password_hash

from app import app, db
from models import Booking, PriceAlert, User, Warehouse


DEMO_ACCOUNTS = {
    "super_admin": {
        "name": "Demo Super Admin",
        "phone": "+917777777777",
        "email": "demo.superadmin@agrostore.in",
        "password": "superadmin123",
        "role": "super_admin",
    },
    "farmer": {
        "name": "Demo Farmer",
        "phone": "+919000000001",
        "email": "demo.farmer@agrostore.in",
        "password": "farmer123",
        "role": "farmer",
    },
    "warehouse_admin": {
        "name": "Demo Warehouse Admin",
        "phone": "+919000000002",
        "email": "demo.warehouseadmin@agrostore.in",
        "password": "warehouse123",
        "role": "warehouse_admin",
    },
}


DEMO_WAREHOUSES = [
    {
        "name": "Nilgiris Alpine Cold Storage",
        "location": "Coimbatore, Tamil Nadu",
        "capacity_kg": 100000,
        "available_kg": 85000,
        "price_per_kg": 1.2,
        "temperature": 2.0,
        "humidity": 70.0,
        "ventilation_status": False,
        "cooling_status": True,
    },
    {
        "name": "Madurai Spice Hub",
        "location": "Madurai, Tamil Nadu",
        "capacity_kg": 150000,
        "available_kg": 120000,
        "price_per_kg": 0.75,
        "temperature": 24.0,
        "humidity": 60.0,
        "ventilation_status": False,
        "cooling_status": False,
    },
    {
        "name": "Cauvery Delta Granary",
        "location": "Thanjavur, Tamil Nadu",
        "capacity_kg": 200000,
        "available_kg": 180000,
        "price_per_kg": 0.55,
        "temperature": 26.0,
        "humidity": 50.0,
        "ventilation_status": True,
        "cooling_status": False,
    },
]


DEMO_ALERTS = [
    ("Turmeric", "Turmeric prices in Erode are up by 12% - good time to sell.", "price"),
    ("Tea", "Nilgiris tea auction prices are stable. Hold stock for now.", "price"),
    ("Rice", "Cauvery Delta Granary telemetry is normal.", "environment"),
]


def upsert_user(account, warehouse_id=None):
    user = User.query.filter_by(phone=account["phone"]).first()
    if not user:
        user = User(phone=account["phone"])
        db.session.add(user)

    user.name = account["name"]
    user.email = account["email"]
    user.password_hash = generate_password_hash(account["password"])
    user.role = account["role"]
    user.warehouse_id = warehouse_id
    return user


def upsert_warehouse(data):
    warehouse = Warehouse.query.filter_by(name=data["name"]).first()
    if not warehouse:
        warehouse = Warehouse(name=data["name"])
        db.session.add(warehouse)

    for key, value in data.items():
        setattr(warehouse, key, value)
    return warehouse


def seed_demo_data():
    with app.app_context():
        db.create_all()

        warehouses = [upsert_warehouse(data) for data in DEMO_WAREHOUSES]
        db.session.flush()

        super_admin = upsert_user(DEMO_ACCOUNTS["super_admin"])
        farmer = upsert_user(DEMO_ACCOUNTS["farmer"])
        warehouse_admin = upsert_user(DEMO_ACCOUNTS["warehouse_admin"], warehouse_id=warehouses[0].id)
        db.session.flush()

        sample_booking = Booking.query.filter_by(
            user_id=farmer.id,
            warehouse_id=warehouses[0].id,
            crop_name="Turmeric",
            status="confirmed",
        ).first()
        if not sample_booking:
            sample_booking = Booking(
                user_id=farmer.id,
                warehouse_id=warehouses[0].id,
                crop_name="Turmeric",
                quantity_kg=500,
                days=30,
                total_cost=500 * warehouses[0].price_per_kg * 30,
                status="confirmed",
                created_at=datetime.utcnow(),
            )
            warehouses[0].available_kg = max(0, warehouses[0].available_kg - sample_booking.quantity_kg)
            db.session.add(sample_booking)

        for crop_name, message, alert_type in DEMO_ALERTS:
            exists = PriceAlert.query.filter_by(crop_name=crop_name, message=message, alert_type=alert_type).first()
            if not exists:
                db.session.add(PriceAlert(crop_name=crop_name, message=message, alert_type=alert_type))

        db.session.commit()

        print("Demo seed data ready.")
        print("")
        print("Super Admin     : +917777777777 / superadmin123")
        print("Farmer          : +919000000001 / farmer123")
        print("Warehouse Admin : +919000000002 / warehouse123")
        print(f"Warehouse Admin assigned to: {warehouse_admin.assigned_warehouse.name}")


if __name__ == "__main__":
    seed_demo_data()
