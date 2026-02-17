import http.server
import json
import os
import sqlite3
import hashlib
import secrets
import urllib.request
import urllib.parse
import math

os.chdir("/Users/gporcaro/GiulianaPorcaro")

# Home address coordinates (3358 Harpers Ferry Ct, Pleasanton, CA)
HOME_LAT = 37.6621
HOME_LON = -121.8745

# Database setup
def init_db():
    conn = sqlite3.connect("sunshine.db")
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        display_name TEXT NOT NULL,
        stars INTEGER NOT NULL,
        review_text TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client_name TEXT NOT NULL,
        phone TEXT NOT NULL,
        address TEXT NOT NULL,
        booking_date TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        num_kids INTEGER NOT NULL,
        kids_ages TEXT,
        notes TEXT,
        sitter TEXT DEFAULT 'Both',
        status TEXT DEFAULT 'confirmed',
        drive_minutes REAL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.commit()
    conn.close()

init_db()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def get_db():
    return sqlite3.connect("sunshine.db")

def get_user_from_token(token):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT u.id, u.username, u.display_name, u.is_admin FROM users u JOIN sessions s ON u.id = s.user_id WHERE s.token = ?", (token,))
    user = c.fetchone()
    conn.close()
    if user:
        return {"id": user[0], "username": user[1], "display_name": user[2], "is_admin": user[3]}
    return None

def geocode_address(address):
    """Get lat/lon from address using OpenStreetMap Nominatim"""
    try:
        query = urllib.parse.urlencode({"q": address, "format": "json", "limit": 1})
        url = "https://nominatim.openstreetmap.org/search?" + query
        req = urllib.request.Request(url, headers={"User-Agent": "SunshineSitters/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
            if data:
                return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    return None, None

def get_drive_time(lat1, lon1, lat2, lon2):
    """Get driving time in minutes using OSRM"""
    try:
        url = f"http://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=false"
        req = urllib.request.Request(url, headers={"User-Agent": "SunshineSitters/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
            if data.get("routes"):
                return data["routes"][0]["duration"] / 60.0  # seconds to minutes
    except Exception:
        pass
    return None

class MyHandler(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            data = {}

        if self.path == "/api/register":
            self.handle_register(data)
        elif self.path == "/api/login":
            self.handle_login(data)
        elif self.path == "/api/reviews":
            self.handle_post_review(data)
        elif self.path == "/api/reviews/delete":
            self.handle_delete_review(data)
        elif self.path == "/api/users/delete":
            self.handle_delete_user(data)
        elif self.path == "/api/bookings":
            self.handle_create_booking(data)
        elif self.path == "/api/bookings/update":
            self.handle_update_booking(data)
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path == "/api/reviews":
            self.handle_get_reviews()
        elif self.path.startswith("/api/me"):
            self.handle_me()
        elif self.path.startswith("/api/bookings"):
            self.handle_get_bookings()
        else:
            super().do_GET()

    def send_json(self, status, obj):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def handle_register(self, data):
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()
        display_name = data.get("display_name", "").strip()

        if not username or not password or not display_name:
            self.send_json(400, {"error": "All fields are required"})
            return

        if len(password) < 4:
            self.send_json(400, {"error": "Password must be at least 4 characters"})
            return

        conn = get_db()
        c = conn.cursor()
        try:
            c.execute("INSERT INTO users (username, password_hash, display_name) VALUES (?, ?, ?)",
                      (username.lower(), hash_password(password), display_name))
            conn.commit()
            user_id = c.lastrowid
            token = secrets.token_hex(32)
            c.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))
            conn.commit()
            self.send_json(200, {"token": token, "display_name": display_name, "is_admin": 0})
        except sqlite3.IntegrityError:
            self.send_json(400, {"error": "That username is already taken"})
        finally:
            conn.close()

    def handle_login(self, data):
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()

        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id, display_name, is_admin FROM users WHERE username = ? AND password_hash = ?",
                  (username.lower(), hash_password(password)))
        user = c.fetchone()

        if user:
            token = secrets.token_hex(32)
            c.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user[0]))
            conn.commit()
            self.send_json(200, {"token": token, "display_name": user[1], "is_admin": user[2]})
        else:
            self.send_json(401, {"error": "Wrong username or password"})
        conn.close()

    def handle_me(self):
        token = self.headers.get("Authorization", "").replace("Bearer ", "")
        user = get_user_from_token(token)
        if user:
            self.send_json(200, {"display_name": user["display_name"], "is_admin": user["is_admin"]})
        else:
            self.send_json(401, {"error": "Not signed in"})

    def handle_post_review(self, data):
        token = data.get("token", "")
        stars = data.get("stars", 0)
        review_text = data.get("review_text", "").strip()

        if not token or not stars or not review_text:
            self.send_json(400, {"error": "Please fill in all fields"})
            return

        if stars < 1 or stars > 5:
            self.send_json(400, {"error": "Stars must be between 1 and 5"})
            return

        user = get_user_from_token(token)
        if not user:
            self.send_json(401, {"error": "Please sign in first"})
            return

        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO reviews (user_id, display_name, stars, review_text) VALUES (?, ?, ?, ?)",
                  (user["id"], user["display_name"], stars, review_text))
        conn.commit()
        conn.close()
        self.send_json(200, {"success": True})

    def handle_delete_review(self, data):
        token = data.get("token", "")
        review_id = data.get("review_id", 0)

        user = get_user_from_token(token)
        if not user or not user["is_admin"]:
            self.send_json(403, {"error": "Only admins can delete reviews"})
            return

        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
        conn.commit()
        conn.close()
        self.send_json(200, {"success": True})

    def handle_delete_user(self, data):
        token = data.get("token", "")
        user_id = data.get("user_id", 0)

        user = get_user_from_token(token)
        if not user or not user["is_admin"]:
            self.send_json(403, {"error": "Only admins can remove users"})
            return

        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        c.execute("DELETE FROM reviews WHERE user_id = ?", (user_id,))
        c.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        self.send_json(200, {"success": True})

    def handle_get_reviews(self):
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id, user_id, display_name, stars, review_text, created_at FROM reviews ORDER BY created_at DESC")
        rows = c.fetchall()
        conn.close()
        reviews = [{"id": r[0], "user_id": r[1], "name": r[2], "stars": r[3], "text": r[4], "date": r[5]} for r in rows]
        self.send_json(200, reviews)

    def handle_create_booking(self, data):
        client_name = data.get("client_name", "").strip()
        phone = data.get("phone", "").strip()
        address = data.get("address", "").strip()
        booking_date = data.get("booking_date", "").strip()
        start_time = data.get("start_time", "").strip()
        end_time = data.get("end_time", "").strip()
        num_kids = data.get("num_kids", 0)
        kids_ages = data.get("kids_ages", "").strip()
        sitter = data.get("sitter", "Both").strip()
        notes = data.get("notes", "").strip()

        if not client_name or not phone or not address or not booking_date or not start_time or not end_time or not num_kids:
            self.send_json(400, {"error": "Please fill in all required fields"})
            return

        # Check drive time
        lat, lon = geocode_address(address)
        drive_minutes = None
        status = "confirmed"

        if lat and lon:
            drive_minutes = get_drive_time(HOME_LAT, HOME_LON, lat, lon)
            if drive_minutes is not None:
                if drive_minutes > 30:
                    self.send_json(400, {"error": "Sorry, that address is too far from our service area (more than 30 minutes away). We can only serve locations within 30 minutes of Pleasanton.", "too_far": True})
                    return
                elif drive_minutes > 15:
                    status = "pending"

        conn = get_db()
        c = conn.cursor()
        c.execute("""INSERT INTO bookings (client_name, phone, address, booking_date, start_time, end_time, num_kids, kids_ages, sitter, notes, status, drive_minutes)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (client_name, phone, address, booking_date, start_time, end_time, num_kids, kids_ages, sitter, notes, status, drive_minutes))
        conn.commit()
        booking_id = c.lastrowid
        conn.close()

        msg = "Your booking is confirmed! We'll see you there!" if status == "confirmed" else "Your booking is pending confirmation because you're a bit further away. We'll get back to you soon!"
        self.send_json(200, {"success": True, "status": status, "message": msg, "booking_id": booking_id})

    def handle_get_bookings(self):
        # Only admins can see all bookings
        token = self.headers.get("Authorization", "").replace("Bearer ", "")
        user = get_user_from_token(token)
        if not user or not user["is_admin"]:
            self.send_json(403, {"error": "Admin only"})
            return

        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id, client_name, phone, address, booking_date, start_time, end_time, num_kids, kids_ages, sitter, notes, status, drive_minutes, created_at FROM bookings ORDER BY booking_date ASC")
        rows = c.fetchall()
        conn.close()
        bookings = [{"id": r[0], "name": r[1], "phone": r[2], "address": r[3], "date": r[4], "start": r[5], "end": r[6], "num_kids": r[7], "ages": r[8], "sitter": r[9], "notes": r[10], "status": r[11], "drive_min": r[12], "created": r[13]} for r in rows]
        self.send_json(200, bookings)

    def handle_update_booking(self, data):
        token = data.get("token", "")
        booking_id = data.get("booking_id", 0)
        new_status = data.get("status", "")

        user = get_user_from_token(token)
        if not user or not user["is_admin"]:
            self.send_json(403, {"error": "Admin only"})
            return

        if new_status not in ("confirmed", "cancelled"):
            self.send_json(400, {"error": "Invalid status"})
            return

        conn = get_db()
        c = conn.cursor()
        c.execute("UPDATE bookings SET status = ? WHERE id = ?", (new_status, booking_id))
        conn.commit()
        conn.close()
        self.send_json(200, {"success": True})

httpd = http.server.HTTPServer(("", 8060), MyHandler)
print("Serving Sunshine Sitters on port 8060")
httpd.serve_forever()
