import os
import sqlite3
import datetime
import hashlib
import secrets
import jwt
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="MyDoctorG Custom Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SECRET_KEY = os.getenv("JWT_SECRET", "mydoctorg_super_secret_key_2026")
DB_PATH = os.getenv("DB_PATH", "mydoctorg.db")

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

db = get_db()
db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    phone TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    blood_group TEXT DEFAULT '',
    allergies TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS saved_doctors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    doctor_name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    hospital TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
""")
try:
    db.execute("ALTER TABLE users ADD COLUMN phone TEXT DEFAULT ''")
except sqlite3.OperationalError:
    pass
db.commit()

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"

def verify_password(password: str, stored_hash: str) -> bool:
    salt, original_dk = stored_hash.split("$")
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return secrets.compare_digest(dk.hex(), original_dk)

class SignupRequest(BaseModel):
    name: str
    email: str
    phone: str = ""
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

class DoctorRequest(BaseModel):
    doctor_name: str
    specialty: str
    hospital: str

def get_current_user_id(authorization: str = Header(None)) -> int:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")
    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return payload["user_id"]
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")

@app.get("/")
def health_check():
    return {"status": "online", "service": "MyDoctorG Custom DB API"}

@app.post("/signup")
def signup(data: SignupRequest):
    email_clean = data.email.strip().lower()
    phone_clean = data.phone.strip()
    if len(data.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    pw_hash = hash_password(data.password)
    try:
        cursor = db.execute(
            "INSERT INTO users (name, email, phone, password_hash) VALUES (?, ?, ?, ?)",
            (data.name.strip(), email_clean, phone_clean, pw_hash)
        )
        db.commit()
        user_id = cursor.lastrowid
        token = jwt.encode(
            {"user_id": user_id, "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)},
            SECRET_KEY,
            algorithm="HS256"
        )
        return {"token": token, "user": {"id": user_id, "name": data.name.strip(), "email": email_clean, "phone": phone_clean}}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Email already registered")

@app.post("/login")
def login(data: LoginRequest):
    email_clean = data.email.strip().lower()
    row = db.execute("SELECT * FROM users WHERE email = ?", (email_clean,)).fetchone()
    if not row or not verify_password(data.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = jwt.encode(
        {"user_id": row["id"], "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)},
        SECRET_KEY,
        algorithm="HS256"
    )
    return {"token": token, "user": {"id": row["id"], "name": row["name"], "email": row["email"], "phone": row["phone"] or ""}}

@app.get("/doctors")
def list_doctors(authorization: str = Header(None)):
    user_id = get_current_user_id(authorization)
    rows = db.execute("SELECT id, doctor_name, specialty, hospital FROM saved_doctors WHERE user_id = ?", (user_id,)).fetchall()
    return {"doctors": [dict(r) for r in rows]}

@app.post("/doctors")
def add_doctor(doc: DoctorRequest, authorization: str = Header(None)):
    user_id = get_current_user_id(authorization)
    db.execute(
        "INSERT INTO saved_doctors (user_id, doctor_name, specialty, hospital) VALUES (?, ?, ?, ?)",
        (user_id, doc.doctor_name, doc.specialty, doc.hospital)
    )
    db.commit()
    return {"status": "saved"}