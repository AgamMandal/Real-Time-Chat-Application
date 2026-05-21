import sqlite3
from flask import Flask, render_template, request, redirect, session, url_for
from flask_socketio import SocketIO, join_room, leave_room, send, emit
import random
import string

app = Flask(__name__)
app.config["SECRET_KEY"] = "secret123"

# ✅ FIX: use threading instead of eventlet
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# ================= DATABASE =================
def init_db():
    conn = sqlite3.connect("chat.db")
    c = conn.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        room TEXT,
        sender TEXT,
        message TEXT
    )
    """)

    conn.commit()
    conn.close()

init_db()

# ================= ROOM STORAGE =================
rooms = {}
user_sid_map = {}  # username → socket id

def generate_code(length=6):
    return ''.join(random.choice(string.ascii_uppercase) for _ in range(length))

# ================= ROUTES =================

@app.route("/", methods=["GET", "POST"])
def home():
    if "username" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        code = request.form.get("code")
        join = request.form.get("join")
        create = request.form.get("create")

        if create:
            code = generate_code()
            rooms[code] = {"members": 0}
            session["room"] = code
            return redirect(url_for("room"))

        if join:
            if code not in rooms:
                return render_template("home.html", error="Room does not exist", code=code)

            session["room"] = code
            return redirect(url_for("room"))

    return render_template("home.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        conn = sqlite3.connect("chat.db")
        c = conn.cursor()

        c.execute("SELECT * FROM users WHERE username=? AND password=?", (username, password))
        user = c.fetchone()
        conn.close()

        if user:
            session["username"] = username
            return redirect(url_for("home"))
        else:
            return render_template("login.html", error="Invalid credentials")

    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        conn = sqlite3.connect("chat.db")
        c = conn.cursor()

        try:
            c.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password))
            conn.commit()
        except:
            return render_template("signup.html", error="Username already exists")

        conn.close()
        return redirect(url_for("login"))

    return render_template("signup.html")


@app.route("/room")
def room():
    if "username" not in session or "room" not in session:
        return redirect(url_for("home"))

    room = session["room"]

    conn = sqlite3.connect("chat.db")
    c = conn.cursor()
    c.execute("SELECT sender, message FROM messages WHERE room=?", (room,))
    messages = [{"name": row[0], "message": row[1]} for row in c.fetchall()]
    conn.close()

    return render_template("room.html", code=room, messages=messages)


# ================= SOCKET EVENTS =================

@socketio.on("connect")
def connect(auth):
    if "username" not in session:
        return False

    room = session.get("room")
    name = session.get("username")

    if not room:
        return

    join_room(room)

    user_sid_map[name] = request.sid

    if room not in rooms:
        rooms[room] = {"members": 0}

    rooms[room]["members"] += 1

    send({"name": name, "message": "joined the room"}, to=room)

    emit("user_list", list(user_sid_map.keys()), to=room)


@socketio.on("disconnect")
def disconnect():
    name = session.get("username")
    room = session.get("room")

    if name in user_sid_map:
        del user_sid_map[name]

    leave_room(room)

    send({"name": name, "message": "left the room"}, to=room)

    emit("user_list", list(user_sid_map.keys()), to=room)


# 💬 GROUP MESSAGE
@socketio.on("message")
def message(data):
    room = session.get("room")
    name = session.get("username")

    msg = data["data"]

    conn = sqlite3.connect("chat.db")
    c = conn.cursor()
    c.execute("INSERT INTO messages (room, sender, message) VALUES (?, ?, ?)",
              (room, name, msg))
    conn.commit()
    conn.close()

    send({"name": name, "message": msg}, to=room)


# 🔐 PRIVATE MESSAGE
@socketio.on("private_message")
def private_message(data):
    sender = session.get("username")
    receiver = data["to"]
    msg = data["message"]

    if receiver in user_sid_map:
        emit("private_message", {
            "sender": sender,
            "message": msg
        }, to=user_sid_map[receiver])


# 🎤 VOICE MESSAGE
@socketio.on("voice")
def voice(data):
    room = session.get("room")
    name = session.get("username")

    emit("voice", {
        "name": name,
        "audio": data["audio"]
    }, to=room)


# ✍️ TYPING
@socketio.on("typing")
def typing():
    room = session.get("room")
    name = session.get("username")

    emit("typing", {"name": name}, to=room, include_self=False)


# ================= RUN =================
if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)