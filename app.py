import os
import json
import uuid
from flask import Flask, render_template, request, jsonify, send_from_directory, session

app = Flask(__name__)
app.secret_key = 'gem_ini_super_secret_key_2026'

UPLOAD_FOLDER = 'uploads'
DATA_FILE = 'data.json'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def load_data():
    if not os.path.exists(DATA_FILE):
        return {"users": {}, "videos": []}
    with open(DATA_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_data(data):
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def format_video(v, data, current_user):
    author_data = data['users'].get(v['author'], {})
    comments_formatted = []
    for c in v['comments']:
        c_user = data['users'].get(c['author'], {})
        comments_formatted.append({
            **c,
            "author_avatar": c_user.get('avatar', '')
        })
    comments_formatted.sort(key=lambda c: not c.get('pinned', False))
    
    return {
        **v,
        "comments": comments_formatted,
        "author_avatar": author_data.get('avatar', ''),
        "author_followers": len(author_data.get('followers', [])),
        "is_subscribed": current_user in author_data.get('followers', []) if current_user else False,
        "is_liked": current_user in v['likes'] if current_user else False,
        "likes_count": len(v['likes'])
    }

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

# --- АВТОРИЗАЦИЯ ---
@app.route('/api/register', methods=['POST'])
def register():
    req = request.json
    username = req.get('username', '').strip()
    password = req.get('password', '').strip()
    if not username or not password:
        return jsonify({"error": "Заполни все поля!"}), 400
    
    data = load_data()
    if username in data['users']:
        return jsonify({"error": "Такой аккаунт уже существует!"}), 400
    
    data['users'][username] = {
        "password": password,
        "avatar": "",
        "followers": [],
        "following": []
    }
    save_data(data)
    session['user'] = username
    return jsonify({"ok": True, "username": username})

@app.route('/api/login', methods=['POST'])
def login():
    req = request.json
    username = req.get('username', '').strip()
    password = req.get('password', '').strip()
    data = load_data()
    
    user = data['users'].get(username)
    if not user or user['password'] != password:
        return jsonify({"error": "Неверное название аккаунта или пароль!"}), 400
    
    session['user'] = username
    return jsonify({"ok": True, "username": username})

@app.route('/api/me')
def get_me():
    username = session.get('user')
    if not username:
        return jsonify({"logged_in": False})
    data = load_data()
    if username not in data['users']:
        session.pop('user', None)
        return jsonify({"logged_in": False})
    
    user = data['users'][username]
    my_videos = [format_video(v, data, username) for v in reversed(data['videos']) if v['author'] == username]
    return jsonify({
        "logged_in": True,
        "username": username,
        "avatar": user['avatar'],
        "followers_count": len(user['followers']),
        "videos": my_videos
    })

# --- ПРОФИЛЬ ДРУГОГО ПОЛЬЗОВАТЕЛЯ ---
@app.route('/api/user/<target>')
def get_user_profile(target):
    current_user = session.get('user')
    data = load_data()
    if target not in data['users']:
        return jsonify({"error": "Пользователь не найден"}), 404
    
    user = data['users'][target]
    user_videos = [format_video(v, data, current_user) for v in reversed(data['videos']) if v['author'] == target]
    return jsonify({
        "username": target,
        "avatar": user['avatar'],
        "followers_count": len(user['followers']),
        "is_subscribed": current_user in user['followers'] if current_user else False,
        "videos": user_videos
    })

# --- АВАТАРКА И ПОДПИСКИ ---
@app.route('/api/avatar', methods=['POST'])
def upload_avatar():
    username = session.get('user')
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    if 'avatar' not in request.files:
        return jsonify({"error": "Файл не выбран"}), 400
    
    file = request.files['avatar']
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ['.png', '.jpg', '.jpeg', '.webp', '.gif']:
        return jsonify({"error": "Нужна картинка!"}), 400
    
    filename = f"ava_{uuid.uuid4().hex}{ext}"
    file.save(os.path.join(UPLOAD_FOLDER, filename))
    
    data = load_data()
    data['users'][username]['avatar'] = f"/uploads/{filename}"
    save_data(data)
    return jsonify({"ok": True, "avatar": f"/uploads/{filename}"})

@app.route('/api/subscribe', methods=['POST'])
def subscribe():
    username = session.get('user')
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    target = request.json.get('target')
    data = load_data()
    
    if target not in data['users'] or target == username:
        return jsonify({"error": "Ошибка подписки"}), 400
    
    target_user = data['users'][target]
    me_user = data['users'][username]
    
    if username in target_user['followers']:
        target_user['followers'].remove(username)
        if target in me_user['following']:
            me_user['following'].remove(target)
        subscribed = False
    else:
        target_user['followers'].append(username)
        me_user['following'].append(target)
        subscribed = True
        
    save_data(data)
    return jsonify({
        "ok": True,
        "subscribed": subscribed,
        "followers_count": len(target_user['followers'])
    })

# --- ВИДЕО ---
@app.route('/api/videos')
def get_videos():
    username = session.get('user')
    data = load_data()
    result = [format_video(v, data, username) for v in reversed(data['videos'])]
    return jsonify(result)

@app.route('/api/upload_video', methods=['POST'])
def upload_video():
    username = session.get('user')
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    
    if 'video' not in request.files:
        return jsonify({"error": "Выбери видео!"}), 400
    
    file = request.files['video']
    title = request.form.get('title', 'Без названия').strip() or 'Без названия'
    
    if not file.filename.lower().endswith('.mp4'):
        return jsonify({"error": "Разрешены только MP4 видео!"}), 400
    
    filename = f"vid_{uuid.uuid4().hex}.mp4"
    file.save(os.path.join(UPLOAD_FOLDER, filename))
    
    data = load_data()
    new_vid = {
        "id": uuid.uuid4().hex,
        "author": username,
        "title": title,
        "url": f"/uploads/{filename}",
        "likes": [],
        "comments": []
    }
    data['videos'].append(new_vid)
    save_data(data)
    return jsonify({"ok": True})

@app.route('/api/video/<vid_id>/like', methods=['POST'])
def like_video(vid_id):
    username = session.get('user')
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    data = load_data()
    for v in data['videos']:
        if v['id'] == vid_id:
            if username in v['likes']:
                v['likes'].remove(username)
                liked = False
            else:
                v['likes'].append(username)
                liked = True
            save_data(data)
            return jsonify({"ok": True, "liked": liked, "likes_count": len(v['likes'])})
    return jsonify({"error": "Видео не найдено"}), 404

@app.route('/api/video/<vid_id>/rename', methods=['POST'])
def rename_video(vid_id):
    username = session.get('user')
    new_title = request.json.get('title', '').strip()
    if not new_title:
        return jsonify({"error": "Название не может быть пустым"}), 400
    data = load_data()
    for v in data['videos']:
        if v['id'] == vid_id and v['author'] == username:
            v['title'] = new_title
            save_data(data)
            return jsonify({"ok": True, "title": new_title})
    return jsonify({"error": "Нет доступа"}), 403

@app.route('/api/video/<vid_id>/delete', methods=['POST'])
def delete_video(vid_id):
    username = session.get('user')
    data = load_data()
    for i, v in enumerate(data['videos']):
        if v['id'] == vid_id and v['author'] == username:
            filepath = v['url'].lstrip('/')
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            data['videos'].pop(i)
            save_data(data)
            return jsonify({"ok": True})
    return jsonify({"error": "Нет доступа"}), 403

# --- КОММЕНТАРИИ ---
@app.route('/api/video/<vid_id>/comment', methods=['POST'])
def add_comment(vid_id):
    username = session.get('user')
    if not username:
        return jsonify({"error": "Не авторизован"}), 401
    text = request.json.get('text', '').strip()
    if not text:
        return jsonify({"error": "Пустой комментарий"}), 400
    data = load_data()
    for v in data['videos']:
        if v['id'] == vid_id:
            v['comments'].append({
                "id": uuid.uuid4().hex,
                "author": username,
                "text": text,
                "pinned": False
            })
            save_data(data)
            return jsonify({"ok": True})
    return jsonify({"error": "Видео не найдено"}), 404

@app.route('/api/video/<vid_id>/comment/<cid>/delete', methods=['POST'])
def delete_comment(vid_id, cid):
    username = session.get('user')
    data = load_data()
    for v in data['videos']:
        if v['id'] == vid_id and v['author'] == username:
            v['comments'] = [c for c in v['comments'] if c['id'] != cid]
            save_data(data)
            return jsonify({"ok": True})
    return jsonify({"error": "Только автор видео может удалять комменты"}), 403

@app.route('/api/video/<vid_id>/comment/<cid>/pin', methods=['POST'])
def pin_comment(vid_id, cid):
    username = session.get('user')
    data = load_data()
    for v in data['videos']:
        if v['id'] == vid_id and v['author'] == username:
            for c in v['comments']:
                if c['id'] == cid:
                    c['pinned'] = not c.get('pinned', False)
                else:
                    c['pinned'] = False
            save_data(data)
            return jsonify({"ok": True})
    return jsonify({"error": "Только автор видео может закреплять комменты"}), 403

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
