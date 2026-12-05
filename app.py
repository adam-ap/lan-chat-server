import re
import time
from collections import deque
from threading import Lock

from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room

MAX_MESSAGE_LENGTH = 500
RATE_LIMIT = 5        # messages allowed...
RATE_WINDOW = 5       # ...in this many seconds
NICKNAME_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,20}")
ROOM = "chat"         # only users with a nickname are in this room

app = Flask(__name__)

# Reject oversized packets before they reach the handlers
socketio = SocketIO(app, max_http_buffer_size=4096)

# The server keeps track of who is who, so clients cannot choose a name per message
users = {}            # connection id -> {"name": str, "sent": deque of timestamps}
lock = Lock()         # events can be handled by several threads at once


@app.route('/')
def home():
    return render_template('index.html', max_length=MAX_MESSAGE_LENGTH)


@socketio.on('join')
def handle_join(name=None):
    if not isinstance(name, str) or not NICKNAME_PATTERN.fullmatch(name):
        return {"error": "Use 1-20 letters, numbers, _ or -"}

    with lock:
        if request.sid in users:
            return {"error": "You have already joined"}
        taken = {user["name"].lower() for user in users.values()}
        if name.lower() == "system" or name.lower() in taken:
            return {"error": "That nickname is not available"}
        users[request.sid] = {"name": name, "sent": deque()}

    join_room(ROOM)
    print(f"{name} joined")
    emit('system', f"{name} joined", to=ROOM)
    return {"name": name}


@socketio.on('chat')
def handle_chat(text=None):
    if not isinstance(text, str):
        return {"error": "Invalid message"}

    # Drop control characters such as newlines, which could fake lines in the log
    text = "".join(ch for ch in text if ch.isprintable()).strip()

    if not text:
        return {"error": "Message is empty"}
    if len(text) > MAX_MESSAGE_LENGTH:
        return {"error": f"Message is longer than {MAX_MESSAGE_LENGTH} characters"}

    with lock:
        user = users.get(request.sid)
        if user is None:
            return {"error": "Join the chat first"}

        now = time.monotonic()
        sent = user["sent"]
        while sent and now - sent[0] >= RATE_WINDOW:
            sent.popleft()
        if len(sent) >= RATE_LIMIT:
            return {"error": "You are sending too fast. Wait a few seconds."}
        sent.append(now)

    print(f"{user['name']}: {text}")
    emit('chat', {"name": user["name"], "text": text}, to=ROOM)
    return {"ok": True}


@socketio.on('disconnect')
def handle_disconnect(reason=None):
    with lock:
        user = users.pop(request.sid, None)

    if user:
        print(f"{user['name']} left")
        emit('system', f"{user['name']} left", to=ROOM)


if __name__ == '__main__':
    # 0.0.0.0 lets other devices on your network connect
    socketio.run(app, host='0.0.0.0', port=5000)
