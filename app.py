import os
import json
import uuid
import sqlite3
from flask import Flask, render_template, request, jsonify, send_from_directory, session
from flask_socketio import SocketIO

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "gem_ini_super_secret_key_2026")

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="gevent")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))
SQLITE_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "gem_ini.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg2
    from psycopg2.extras import RealDictCursor


def get_conn():
    if USE_POSTGRES:
        return psycopg2.connect(DATABASE_URL)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL,
                avatar TEXT DEFAULT '',
                followers TEXT DEFAULT '[]',
                following TEXT DEFAULT '[]'
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                author TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                likes TEXT DEFAULT '[]',
                comments TEXT DEFAULT '[]',
                created_at INTEGER DEFAULT 0
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL,
                avatar TEXT DEFAULT '',
                followers TEXT DEFAULT '[]',
                following TEXT DEFAULT '[]'
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                author TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                likes TEXT DEFAULT '[]',
                comments TEXT DEFAULT '[]',
                created_at INTEGER DEFAULT 0
            )
        """)
    conn.commit()
    cur.close()
    conn.close()


init_db()


def load_state():
    conn = get_conn()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=RealDictCursor)
    else:
        cur = conn.cursor()

    users = {}
    cur.execute("SELECT * FROM users")
    for row in cur.fetchall():
        users[row["username"]] = {
            "password": row["password"],
            "avatar": row["avatar"] or "",
            "followers": json.loads(row["followers"] or "[]"),
            "following": json.loads(row["following"] or "[]"),
        }

    videos = []
    cur.execute("SELECT * FROM videos ORDER BY created_at ASC")
    for row in cur.fetchall():
        videos.append({
            "id": row["id"],
            "author": row["author"],
            "title": row["title"],
            "url": row["url"],
            "likes": json.loads(row["likes"] or "[]"),
            "comments": json.loads(row["comments"] or "[]"),
            "created_at": row["created_at"],
        })

    cur.close()
    conn.close()
    return {"users": users, "videos": videos}


def upsert_user(username, user_obj):
    conn = get_conn()
    cur = conn.cursor()
    followers_json = json.dumps(user_obj.get("followers", []), ensure_ascii=False)
    following_json = json.dumps(user_obj.get("following", []), ensure_ascii=False)
    avatar_val = user_obj.get("avatar", "")
    password_val = user_obj["password"]

    if USE_POSTGRES:
        cur.execute("""
            INSERT INTO users (username, password, avatar, followers, following)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT(username) DO UPDATE SET
                password = EXCLUDED.password,
                avatar = EXCLUDED.avatar,
                followers = EXCLUDED.followers,
                following = EXCLUDED.following
        """, (username, password_val, avatar_val, followers_json, following_json))
    else:
        cur.execute("""
            INSERT INTO users (username, password, avatar, followers, following)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                password = excluded.password,
                avatar = excluded.avatar,
                followers = excluded.followers,
                following = excluded.following
        """, (username, password_val, avatar_val, followers_json, following_json))

    conn.commit()
    cur.close()
    conn.close()


def upsert_video(vid_obj):
    conn = get_conn()
    cur = conn.cursor()
    likes_json = json.dumps(vid_obj.get("likes", []), ensure_ascii=False)
    comments_json = json.dumps(vid_obj.get("comments", []), ensure_ascii=False)
    created_at_val = vid_obj.get("created_at", 0)

    if USE_POSTGRES:
        cur.execute("""
            INSERT INTO videos (id, author, title, url, likes, comments, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(id) DO UPDATE SET
                author = EXCLUDED.author,
                title = EXCLUDED.title,
                url = EXCLUDED.url,
                likes = EXCLUDED.likes,
                comments = EXCLUDED.comments,
                created_at = EXCLUDED.created_at
        """, (
            vid_obj["id"],
            vid_obj["author"],
            vid_obj["title"],
            vid_obj["url"],
            likes_json,
            comments_json,
            created_at_val,
        ))
    else:
        cur.execute("""
            INSERT INTO videos (id, author, title, url, likes, comments, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                author = excluded.author,
                title = excluded.title,
                url = excluded.url,
                likes = excluded.likes,
                comments = excluded.comments,
                created_at = excluded.created_at
        """, (
            vid_obj["id"],
            vid_obj["author"],
            vid_obj["title"],
            vid_obj["url"],
            likes_json,
            comments_json,
            created_at_val,
        ))

    conn.commit()
    cur.close()
    conn.close()


def remove_video_row(vid_id):
    conn = get_conn()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute("DELETE FROM videos WHERE id = %s", (vid_id,))
    else:
        cur.execute("DELETE FROM videos WHERE id = ?", (vid_id,))
    conn.commit()
    cur.close()
    conn.close()


def format_video(v, state, current_user):
    author_data = state["users"].get(v["author"], {})
    comments_formatted = []
    for c in v["comments"]:
        c_user = state["users"].get(c["author"], {})
        comments_formatted.append({
            **c,
            "author_avatar": c_user.get("avatar", ""),
        })
    comments_formatted.sort(key=lambda c: not c.get("pinned", False))

    return {
        **v,
        "comments": comments_formatted,
        "author_avatar": author_data.get("avatar", ""),
        "author_followers": len(author_data.get("followers", [])),
        "is_subscribed": current_user in author_data.get("followers", []) if current_user else False,
        "is_liked": current_user in v["likes"] if current_user else False,
        "likes_count": len(v["likes"]),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


# --- АВТОРИЗАЦИЯ ---
@app.route("/api/register", methods=["POST"])
def register():
    req = request.json or {}
    username = req.get("username", "").strip()
    password = req.get("password", "").strip()
    if not username or not password:
        return jsonify({"error": "Заполни все поля!"}), 400

    state = load_state()
    if username in state["users"]:
        return jsonify({"error": "Такой аккаунт уже существует!"}), 400

    user_obj = {
        "password": password,
        "avatar": "",
        "followers": [],
        "following": [],
    }
    upsert_user(username, user_obj)
    session["user"] = username
    return jsonify({"ok": True, "username": username})


@app.route("/api/login", methods=["POST"])
def login():
    req = request.json or {}
    username = req.get("username", "").strip()
    password = req.get("password", "").strip()
    state = load_state()

    user = state["users"].get(username)
    if not user or user["password"] != password:
        return jsonify({"error": "Неверное название аккаунта или пароль!"}), 400

    session["user"] = username
    return jsonify({"ok": True, "username": username})


@app.route("/api/me")
def get_me():
    username = session.get("user")
    if not username:
        return jsonify({"logged_in": False})
    state = load_state()
    if username not in state["users"]:
        session.pop("user", None)
        return jsonify({"logged_in": False})

    user = state["users"][username]
    my_videos = [format_video(v, state, username) for v in reversed(state["videos"]) if v["author"] == username]
    return jsonify({
        "logged_in": True,
        "username": username,
        "avatar": user["avatar"],
        "followers_count": len(user["followers"]),
        "videos": my_videos,
    })


@app.route("/api/user/<target>")
def get_user_profile(target):
    current_user = session.get("user")
    state = load_state()
    if target not in state["users"]:
        return jsonify({"error": "Пользователь не найден"}), 404

    user = state["users"][target]
    user_videos = [format_video(v, state, current_user) for v in reversed(state["videos"]) if v["author"] == target]
    return jsonify({
        "username": target,
        "avatar": user["avatar"],
        "followers_count": len(user["followers"]),
        "is_subscribed": current_user in user["followers"] if current_user else False,
        "videos": user_videos,
    })


# --- АВАТАРКА И ПОДПИСКИ ---
@app.route("/api/avatar", methods=["POST"])
def upload_avatar():
    username = session.get("user")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    if "avatar" not in request.files:
        return jsonify({"error": "Файл не выбран"}), 400

    file = request.files["avatar"]
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in [".png", ".jpg", ".jpeg", ".webp", ".gif"]:
        return jsonify({"error": "Нужна картинка!"}), 400

    filename = f"ava_{uuid.uuid4().hex}{ext}"
    file.save(os.path.join(UPLOAD_FOLDER, filename))
    avatar_url = f"/uploads/{filename}"

    state = load_state()
    user_obj = state["users"][username]
    user_obj["avatar"] = avatar_url
    upsert_user(username, user_obj)

    socketio.emit("avatar_updated", {"username": username, "avatar": avatar_url})
    return jsonify({"ok": True, "avatar": avatar_url})


@app.route("/api/subscribe", methods=["POST"])
def subscribe():
    username = session.get("user")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    target = (request.json or {}).get("target")
    state = load_state()

    if target not in state["users"] or target == username:
        return jsonify({"error": "Ошибка подписки"}), 400

    target_user = state["users"][target]
    me_user = state["users"][username]

    if username in target_user["followers"]:
        target_user["followers"].remove(username)
        if target in me_user["following"]:
            me_user["following"].remove(target)
        subscribed = False
    else:
        target_user["followers"].append(username)
        if target not in me_user["following"]:
            me_user["following"].append(target)
        subscribed = True

    upsert_user(target, target_user)
    upsert_user(username, me_user)

    followers_count = len(target_user["followers"])
    socketio.emit("follow_updated", {
        "actor": username,
        "target": target,
        "subscribed": subscribed,
        "followers_count": followers_count,
    })
    return jsonify({
        "ok": True,
        "subscribed": subscribed,
        "followers_count": followers_count,
    })


# --- ВИДЕО ---
@app.route("/api/videos")
def get_videos():
    username = session.get("user")
    state = load_state()
    result = [format_video(v, state, username) for v in reversed(state["videos"])]
    return jsonify(result)


@app.route("/api/upload_video", methods=["POST"])
def upload_video():
    username = session.get("user")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401

    if "video" not in request.files:
        return jsonify({"error": "Выбери видео!"}), 400

    file = request.files["video"]
    title = request.form.get("title", "Без названия").strip() or "Без названия"

    if not file.filename.lower().endswith(".mp4"):
        return jsonify({"error": "Разрешены только MP4 видео!"}), 400

    filename = f"vid_{uuid.uuid4().hex}.mp4"
    file.save(os.path.join(UPLOAD_FOLDER, filename))

    state = load_state()
    new_vid = {
        "id": uuid.uuid4().hex,
        "author": username,
        "title": title,
        "url": f"/uploads/{filename}",
        "likes": [],
        "comments": [],
        "created_at": len(state["videos"]) + 1,
    }
    upsert_video(new_vid)
    state["videos"].append(new_vid)

    socketio.emit("video_added", {"video": format_video(new_vid, state, None)})
    return jsonify({"ok": True})


@app.route("/api/video/<vid_id>/like", methods=["POST"])
def like_video(vid_id):
    username = session.get("user")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id:
            if username in v["likes"]:
                v["likes"].remove(username)
                liked = False
            else:
                v["likes"].append(username)
                liked = True
            upsert_video(v)
            likes_count = len(v["likes"])
            socketio.emit("like_updated", {
                "actor": username,
                "vid_id": vid_id,
                "liked": liked,
                "likes_count": likes_count,
            })
            return jsonify({"ok": True, "liked": liked, "likes_count": likes_count})
    return jsonify({"error": "Видео не найдено"}), 404


@app.route("/api/video/<vid_id>/rename", methods=["POST"])
def rename_video(vid_id):
    username = session.get("user")
    new_title = (request.json or {}).get("title", "").strip()
    if not new_title:
        return jsonify({"error": "Название не может быть пустым"}), 400
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id and v["author"] == username:
            v["title"] = new_title
            upsert_video(v)
            socketio.emit("video_renamed", {"vid_id": vid_id, "title": new_title})
            return jsonify({"ok": True, "title": new_title})
    return jsonify({"error": "Нет доступа"}), 403


@app.route("/api/video/<vid_id>/delete", methods=["POST"])
def delete_video(vid_id):
    username = session.get("user")
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id and v["author"] == username:
            filepath = os.path.join(UPLOAD_FOLDER, os.path.basename(v["url"]))
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            remove_video_row(vid_id)
            socketio.emit("video_deleted", {"vid_id": vid_id})
            return jsonify({"ok": True})
    return jsonify({"error": "Нет доступа"}), 403


# --- КОММЕНТАРИИ ---
@app.route("/api/video/<vid_id>/comment", methods=["POST"])
def add_comment(vid_id):
    username = session.get("user")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    text = (request.json or {}).get("text", "").strip()
    if not text:
        return jsonify({"error": "Пустой комментарий"}), 400
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id:
            v["comments"].append({
                "id": uuid.uuid4().hex,
                "author": username,
                "text": text,
                "pinned": False,
            })
            upsert_video(v)
            formatted = format_video(v, state, None)
            socketio.emit("comments_updated", {
                "vid_id": vid_id,
                "comments": formatted["comments"],
                "comments_count": len(formatted["comments"]),
            })
            return jsonify({"ok": True})
    return jsonify({"error": "Видео не найдено"}), 404


@app.route("/api/video/<vid_id>/comment/<cid>/delete", methods=["POST"])
def delete_comment(vid_id, cid):
    username = session.get("user")
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id and v["author"] == username:
            v["comments"] = [c for c in v["comments"] if c["id"] != cid]
            upsert_video(v)
            formatted = format_video(v, state, None)
            socketio.emit("comments_updated", {
                "vid_id": vid_id,
                "comments": formatted["comments"],
                "comments_count": len(formatted["comments"]),
            })
            return jsonify({"ok": True})
    return jsonify({"error": "Только автор видео может удалять комменты"}), 403


@app.route("/api/video/<vid_id>/comment/<cid>/pin", methods=["POST"])
def pin_comment(vid_id, cid):
    username = session.get("user")
    state = load_state()
    for v in state["videos"]:
        if v["id"] == vid_id and v["author"] == username:
            for c in v["comments"]:
                if c["id"] == cid:
                    c["pinned"] = not c.get("pinned", False)
                else:
                    c["pinned"] = False
            upsert_video(v)
            formatted = format_video(v, state, None)
            socketio.emit("comments_updated", {
                "vid_id": vid_id,
                "comments": formatted["comments"],
                "comments_count": len(formatted["comments"]),
            })
            return jsonify({"ok": True})
    return jsonify({"error": "Только автор видео может закреплять комменты"}), 403


if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
