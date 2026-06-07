from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(15), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default='farmer')  # 'farmer', 'warehouse_admin', 'super_admin'
    
    # Association for Warehouse Admins
    warehouse_id = db.Column(db.Integer, db.ForeignKey('warehouses.id'), nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    bookings = db.relationship('Booking', backref='farmer', lazy=True)
    
    # Relationship to assigned warehouse
    assigned_warehouse = db.relationship('Warehouse', foreign_keys=[warehouse_id], backref='admins')

class Warehouse(db.Model):
    __tablename__ = 'warehouses'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    location = db.Column(db.String(200), nullable=False)
    capacity_kg = db.Column(db.Float, nullable=False)
    available_kg = db.Column(db.Float, nullable=False)
    price_per_kg = db.Column(db.Float, nullable=False)
    temperature = db.Column(db.Float, default=20.0)   # °C
    humidity = db.Column(db.Float, default=55.0)      # %
    ventilation_status = db.Column(db.Boolean, default=False)
    cooling_status = db.Column(db.Boolean, default=False)
    bookings = db.relationship('Booking', backref='warehouse', lazy=True)

    @property
    def utilization(self):
        used = self.capacity_kg - self.available_kg
        return round((used / self.capacity_kg) * 100, 1) if self.capacity_kg > 0 else 0

    @property
    def spoilage_risk(self):
        """Calculates a normalized risk score between 0 and 1 based on environmental stress."""
        # Simple heuristic: Ideal is 20°C and 55% Humidity
        t_stress = max(0, (self.temperature - 20) / 15)  # Stress starts above 20, maxed at 35
        h_stress = max(0, (self.humidity - 55) / 35)      # Stress starts above 55, maxed at 90
        risk = (t_stress * 0.6) + (h_stress * 0.4)       # Weighted average
        return min(1.0, risk)

class Booking(db.Model):
    __tablename__ = 'bookings'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey('warehouses.id'), nullable=False)
    crop_name = db.Column(db.String(100), nullable=False)
    quantity_kg = db.Column(db.Float, nullable=False)
    days = db.Column(db.Integer, nullable=False)
    total_cost = db.Column(db.Float, nullable=False)
    start_date = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='confirmed')  # confirmed / expired / cancelled
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class PriceAlert(db.Model):
    __tablename__ = 'price_alerts'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    crop_name = db.Column(db.String(100), nullable=False)
    message = db.Column(db.String(300), nullable=False)
    alert_type = db.Column(db.String(30), default='price')   # price / booking / expiry / environment
    sent_at = db.Column(db.DateTime, default=datetime.utcnow)

class SMSLog(db.Model):
    __tablename__ = 'sms_logs'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    to_phone = db.Column(db.String(20), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationship to user
    user = db.relationship('User', backref=db.backref('sms_logs', lazy=True))
