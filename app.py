import os
import json
import uuid
import threading
from flask import Flask, render_template, request, jsonify, send_from_directory, session
from flask_socketio import SocketIO

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "gem_ini_shared_feed_secret_2026")
app.config["PERMANENT_SESSION_LIFETIME"] = 2592000

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="gevent")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
DATA_FILE = os.path.join(BASE_DIR, "data.json")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
state_lock = threading.Lock()


def default_state():
    return {"users": {}, "videos": []}


def load_state():
    with state_lock:
        if not os.path.exists(DATA_FILE):
            save_state_unlocked(default_state())
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {
                "users": data.get("users", {}),
                "videos": data.get("videos", []),
            }
        except Exception:
            return default_state()


def save_state_unlocked(data):
    tmp_path = DATA_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, DATA_FILE)


def save_state(data):
    with state_lock:
        save_state_unlocked(data)


def format_video(v, state, current_user):
    author_data = state["users"].get(v["author"], {})
    comments_formatted = []
    for c in v.get("comments", []):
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
        "is_liked": current_user in v.get("likes", []) if current_user else False,
        "likes_count": len(v.get("likes", [])),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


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

    state["users"][username] = {
        "password": password,
        "avatar": "",
        "followers": [],
    }
    save_state(state)
    session.permanent = True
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

    session.permanent = True
    session["user"] = username
    return jsonify({"ok": True, "username": username})


@app.route("/api/me")
def get_me():
    username = session.get("user")
    state = load_state()
    if not username or username not in state["users"]:
        return jsonify({"logged_in": False})

    user = state["users"][username]
    my_videos = [format_video(v, state, username) for v in reversed(state["videos"]) if v["author"] == username]
    return jsonify({
        "logged_in": True,
        "username": username,
        "avatar": user.get("avatar", ""),
        "followers_count": len(user.get("followers", [])),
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
        "avatar": user.get("avatar", ""),
        "followers_count": len(user.get("followers", [])),
        "is_subscribed": current_user in user.get("followers", []) if current_user else False,
        "videos": user_videos,
    })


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
    state["users"][username]["avatar"] = avatar_url
    save_state(state)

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

    followers = state["users"][target].setdefault("followers", [])
    if username in followers:
        followers.remove(username)
        subscribed = False
    else:
        followers.append(username)
        subscribed = True

    save_state(state)
    followers_count = len(followers)
    socketio.emit("follow_updated", {
        "target": target,
        "subscribed": subscribed,
        "followers_count": followers_count,
    })
    return jsonify({"ok": True, "subscribed": subscribed, "followers_count": followers_count})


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
    }
    state["videos"].append(new_vid)
    save_state(state)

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
            likes = v.setdefault("likes", [])
            if username in likes:
                likes.remove(username)
                liked = False
            else:
                likes.append(username)
                liked = True
            save_state(state)
            likes_count = len(likes)
            socketio.emit("like_updated", {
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
            save_state(state)
            socketio.emit("video_renamed", {"vid_id": vid_id, "title": new_title})
            return jsonify({"ok": True, "title": new_title})
    return jsonify({"error": "Нет доступа"}), 403


@app.route("/api/video/<vid_id>/delete", methods=["POST"])
def delete_video(vid_id):
    username = session.get("user")
    state = load_state()
    for idx, v in enumerate(state["videos"]):
        if v["id"] == vid_id and v["author"] == username:
            filepath = os.path.join(UPLOAD_FOLDER, os.path.basename(v["url"]))
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            state["videos"].pop(idx)
            save_state(state)
            socketio.emit("video_deleted", {"vid_id": vid_id})
            return jsonify({"ok": True})
    return jsonify({"error": "Нет доступа"}), 403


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
            v.setdefault("comments", []).append({
                "id": uuid.uuid4().hex,
                "author": username,
                "text": text,
                "pinned": False,
            })
            save_state(state)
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
            v["comments"] = [c for c in v.get("comments", []) if c["id"] != cid]
            save_state(state)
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
            for c in v.get("comments", []):
                if c["id"] == cid:
                    c["pinned"] = not c.get("pinned", False)
                else:
                    c["pinned"] = False
            save_state(state)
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
