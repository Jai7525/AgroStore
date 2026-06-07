import os

import psycopg2
from dotenv import load_dotenv


load_dotenv()

db_url = os.getenv("DATABASE_URL")

if not db_url:
    raise SystemExit("DATABASE_URL is not set. Add it to .env before running this script.")

try:
    conn = psycopg2.connect(db_url)
    cursor = conn.cursor()
    cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS warehouse_id INTEGER REFERENCES warehouses(id)")
    cursor.execute("ALTER TABLE users ALTER COLUMN role TYPE VARCHAR(20)")
    conn.commit()
    print("Successfully updated Supabase PostgreSQL schema with RBAC columns.")
except Exception as e:
    print(f"Error updating Supabase: {e}")
finally:
    try:
        cursor.close()
        conn.close()
    except NameError:
        pass
