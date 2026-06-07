import os
import tempfile
import unittest


db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()

os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name
os.environ["SECRET_KEY"] = "test-secret"
os.environ["FAST2SMS_API_KEY"] = ""

from app import app, db, send_sms
from models import Booking, SMSLog, User, Warehouse


class BackendFlowTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()
        with app.app_context():
            db.drop_all()
            db.create_all()
            self.warehouse = Warehouse(
                name="Test Cold Storage",
                location="Chennai, Tamil Nadu",
                capacity_kg=1000,
                available_kg=1000,
                price_per_kg=1.5,
                temperature=20,
                humidity=55,
            )
            db.session.add(self.warehouse)
            db.session.commit()
            self.warehouse_id = self.warehouse.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def register_farmer(self, phone="+919876543210", password="secret123"):
        return self.client.post(
            "/register",
            data={
                "name": "Test Farmer",
                "phone": phone,
                "email": "farmer@example.com",
                "password": password,
            },
            follow_redirects=True,
        )

    def login_as(self, user):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user.id
            sess["role"] = user.role
            sess["name"] = user.name

    def test_register_and_login(self):
        response = self.register_farmer()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Dashboard", response.data)

        self.client.get("/logout")
        response = self.client.post(
            "/login",
            data={"phone": "+919876543210", "password": "secret123"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Dashboard", response.data)

    def test_warehouse_listing(self):
        self.register_farmer()
        response = self.client.get("/warehouses")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Test Cold Storage", response.data)

    def test_booking_flow(self):
        self.register_farmer()
        response = self.client.post(
            f"/book/{self.warehouse_id}",
            data={
                "crop_name": "Rice",
                "quantity_kg": "100",
                "days": "5",
                "observed_available_kg": "1000",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with app.app_context():
            booking = Booking.query.first()
            warehouse = db.session.get(Warehouse, self.warehouse_id)
            self.assertIsNotNone(booking)
            self.assertEqual(booking.status, "confirmed")
            self.assertEqual(warehouse.available_kg, 900)

    def test_cancel_booking(self):
        self.register_farmer()
        self.client.post(
            f"/book/{self.warehouse_id}",
            data={
                "crop_name": "Rice",
                "quantity_kg": "100",
                "days": "5",
                "observed_available_kg": "1000",
            },
            follow_redirects=True,
        )
        with app.app_context():
            booking_id = Booking.query.first().id

        response = self.client.post(f"/cancel_booking/{booking_id}", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Booking cancelled and capacity restored", response.data)

        second_response = self.client.post(f"/cancel_booking/{booking_id}", follow_redirects=True)
        self.assertIn(b"Only confirmed bookings can be cancelled", second_response.data)

        with app.app_context():
            booking = db.session.get(Booking, booking_id)
            warehouse = db.session.get(Warehouse, self.warehouse_id)
            self.assertEqual(booking.status, "cancelled")
            self.assertEqual(warehouse.available_kg, 1000)

    def test_admin_access(self):
        self.register_farmer()
        farmer_response = self.client.get("/admin", follow_redirects=True)
        self.assertIn(b"Admin access only", farmer_response.data)

        with app.app_context():
            admin = User(
                name="Admin",
                phone="+919876543211",
                password_hash="unused",
                role="super_admin",
            )
            db.session.add(admin)
            db.session.commit()
            admin_id = admin.id

        with app.app_context():
            self.login_as(db.session.get(User, admin_id))
        admin_response = self.client.get("/admin")
        self.assertEqual(admin_response.status_code, 200)
        self.assertIn(b"Admin Dashboard", admin_response.data)

    def test_sms_log_creation(self):
        with app.app_context():
            user = User(
                name="SMS User",
                phone="+919876543212",
                password_hash="unused",
                role="farmer",
            )
            db.session.add(user)
            db.session.commit()
            result = send_sms(user.phone, "Test SMS log message", user_id=user.id)
            self.assertTrue(result)
            log = SMSLog.query.filter_by(user_id=user.id).first()
            self.assertIsNotNone(log)
            self.assertEqual(log.message, "Test SMS log message")

    def test_price_api_response(self):
        self.register_farmer()
        response = self.client.get("/api/price_data?crop=Rice")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("hist_data", data)
        self.assertIn("fore_data", data)
        self.assertIn("recommendation", data)
        self.assertIn("forecast_type", data)

    def test_iot_api_response(self):
        self.register_farmer()
        response = self.client.get("/api/iot_data")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertGreaterEqual(len(data), 1)
        self.assertIn("temperature", data[0])
        self.assertIn("humidity", data[0])
        self.assertIn("spoilage_risk", data[0])
        self.assertIn("sms_status", data[0])


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        try:
            os.unlink(db_file.name)
        except OSError:
            pass
