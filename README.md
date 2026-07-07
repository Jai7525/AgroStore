# AgroStore

AgroStore is a Flask-based smart agricultural storage platform for farmers and warehouse teams. It combines warehouse booking, role-based admin management, Supabase PostgreSQL storage, SMS alert logging, IoT-style warehouse monitoring, and crop price forecasting using trained machine learning models.

## Features

- Farmer registration and login
- Role-based access for farmers, warehouse admins, and super admins
- Warehouse listing and storage booking
- Booking receipt generation
- Booking cancellation with capacity restoration safety
- Admin dashboard with warehouse, booking, farmer, and revenue insights
- Warehouse admin access limited to assigned warehouse data
- CSV export for bookings
- Optional Fast2SMS alerts with database logging
- IoT-style monitoring for temperature, humidity, cooling, and ventilation
- Spoilage risk calculator
- 15-day crop price forecast using trained crop-wise ML models
- Supabase PostgreSQL schema and seed data included
- Backend test suite included

## Tech Stack

- Backend: Flask, Flask-SQLAlchemy, Werkzeug
- Database: Supabase PostgreSQL, SQLite fallback for local/testing
- Machine Learning: scikit-learn, pandas, joblib
- Frontend: Jinja templates, HTML, CSS, Bootstrap Icons, Chart.js
- SMS: Fast2SMS API through requests
- Deployment: Render, gunicorn

## Project Structure

```text
Agrostore/
+-- app.py                 # Main Flask app, routes, APIs, validation, auth, SMS, AI, IoT
+-- models.py              # SQLAlchemy database models
+-- requirements.txt       # Python dependencies
+-- Procfile               # Render start command
+-- .python-version        # Python version for deployment
+-- .env.example           # Example environment variables, safe to commit
+-- supabase_schema.sql    # Supabase table creation, indexes, and seed data
+-- seed_demo_data.py      # Python script to seed demo accounts and data
+-- update_supabase.py     # Helper script for Supabase schema updates
+-- test_backend.py        # Backend unit tests
+-- templates/             # Jinja HTML templates
+-- static/                # CSS and static assets
+-- ml_models/             # Historical price CSV and trained ML model files
```

## Environment Variables

Create a `.env` file locally using `.env.example` as a reference.

```env
SECRET_KEY=your_long_secret_key
DATABASE_URL=your_supabase_postgres_url
FAST2SMS_API_KEY=your_fast2sms_key_optional
SMS_ALERT_COOLDOWN_MINUTES=30
```

Do not commit `.env`. It contains private credentials.

## Local Setup

1. Create and activate a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
```

2. Install dependencies.

```powershell
pip install -r requirements.txt
```

3. Add your environment variables in `.env`.

4. Run the Flask app.

```powershell
python app.py
```

5. Open the app.

```text
http://127.0.0.1:5000
```

## Supabase Setup

1. Create a Supabase project.
2. Copy the PostgreSQL connection string into `DATABASE_URL`.
3. Open Supabase SQL Editor.
4. Run `supabase_schema.sql`.
5. Optionally run the Python seed script:

```powershell
python seed_demo_data.py
```

## Demo Accounts

The seed data creates these accounts:

```text
Super Admin
Phone: +917777777777
Password: superadmin123

Farmer
Phone: +919000000001
Password: farmer123

Warehouse Admin
Phone: +919000000002
Password: warehouse123
```

## User Roles

### Farmer

Farmers can:

- View dashboard
- Explore warehouses
- Book storage
- View and cancel bookings
- Print receipts
- View alerts
- Use AI price forecast
- Use IoT monitoring and spoilage calculator

### Warehouse Admin

Warehouse admins can:

- View only assigned warehouse data
- Update assigned warehouse capacity and sensor values
- View assigned warehouse bookings
- Send SMS alerts for assigned warehouse users
- Export assigned booking data

### Super Admin

Super admins can:

- View all warehouses
- View all bookings
- Add warehouses
- Create admins
- Assign warehouse admins
- Export all bookings
- Send broadcast SMS alerts

## Machine Learning Feature

The AI price forecast uses trained crop-wise `RandomForestRegressor` models saved in `ml_models/`.

Available model files:

```text
model_Wheat.pkl
model_Rice.pkl
model_Maize.pkl
model_Onion.pkl
model_Tomato.pkl
model_Soybean.pkl
```

The model uses these features:

```text
DayOfYear
Month
Lag_1
Lag_2
```

The API endpoint `/api/price_data` returns:

- Historical price data
- 15-day forecast data
- Current price
- Forecast type
- Sell/store recommendation
- Percentage change

If a model file or CSV is missing, the app uses a deterministic fallback forecast.

## IoT Monitoring

The IoT module simulates warehouse monitoring using database values:

- Temperature
- Humidity
- Cooling status
- Ventilation status
- Spoilage risk
- SMS alert status

The `/api/iot_data` endpoint updates warehouse conditions and returns live monitoring data. Critical risk conditions can trigger SMS logging with cooldown protection.

## SMS Alerts

SMS support is optional.

- If `FAST2SMS_API_KEY` is set, the app attempts to send SMS through Fast2SMS.
- If the key is missing, SMS messages are still saved in `sms_logs` for demo mode.
- IoT critical alerts use `SMS_ALERT_COOLDOWN_MINUTES` to avoid duplicate alerts too frequently.

## Running Tests

Run the backend test suite:

```powershell
python test_backend.py
```

The tests cover:

- Register and login
- Warehouse listing
- Booking flow
- Cancel booking
- Admin access
- SMS log creation
- Price API response
- IoT API response

## Render Deployment

This project is ready for Render deployment.

Render build command:

```text
pip install -r requirements.txt
```

Render start command:

```text
gunicorn app:app
```

Required Render environment variables:

```env
SECRET_KEY=your_long_secret_key
DATABASE_URL=your_supabase_postgres_url
FAST2SMS_API_KEY=your_fast2sms_key_optional
SMS_ALERT_COOLDOWN_MINUTES=30
```

## Security Notes

- `.env` is ignored by `.gitignore`.
- `.env.example` contains placeholders only.
- Passwords are hashed using Werkzeug.
- Admin routes are protected by role checks.
- Warehouse admin data is filtered by assigned `warehouse_id`.
- Supabase credentials should only be stored in `.env` or Render environment variables.

## Future Improvements

- Add CSRF protection for forms
- Clean remaining encoding artifacts in older templates
- Convert remaining inline template styles into reusable CSS classes
- Add more ML model training documentation
- Add pagination for large booking and SMS log tables
- Add production logging and monitoring
- Add email notifications or push notifications

## Project Summary

AgroStore is a complete smart storage management project built with Flask, Supabase, IoT-style monitoring, SMS logging, and machine learning price forecasting. It is suitable for a placement project because it demonstrates backend development, database design, role-based access control, API development, frontend templates, deployment preparation, and practical AI integration.


## Contributors

- Jai7525
- Viknesh K
- Jagan
- Dino
