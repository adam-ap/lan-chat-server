#!/usr/bin/env python3
"""
TERMINAL LAN CHAT v2.0
A zero-dependency, real-time chat server for a local network.

Run it on one laptop; every other device on the same Wi-Fi / hotspot opens
http://<laptop-ip>:<port> in a browser. No installs on the client side.

Transport: plain HTTP + Server-Sent Events (push) + small JSON POSTs (send).
Only the Python standard library is used.
"""

import argparse
import hmac
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

APP_NAME = "TERMINAL LAN CHAT"
VERSION = "2.0"
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

MAX_BODY = 8 * 1024          # bytes per request body
MAX_MSG_LEN = 1000           # characters per message
PING_INTERVAL = 10           # seconds between keep-alive pings on a stream
GRACE_PERIOD = 20            # seconds a user may be disconnected before "left"
RATE_WINDOW, RATE_MAX = 5.0, 8          # max 8 messages per 5 s per user
KEY_FAIL_WINDOW, KEY_FAIL_MAX = 60.0, 5  # max 5 wrong access keys per minute per IP
NICK_RE = re.compile(r"^[A-Za-z0-9_\-]{2,16}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")
COLOR_COUNT = 8

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

# 100.64.0.0/10 (carrier-grade NAT) is used by some hotspots but is not "private".
CGNAT = ipaddress.ip_network("100.64.0.0/10")


def now_ms():
    return int(time.time() * 1000)


def stamp():
    return time.strftime("%H:%M:%S")


def console(line):
    print(f"[{stamp()}] {line}", flush=True)


def get_lan_ips():
    """Best-effort list of this machine's IPv4 addresses, primary first."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # No packets are sent; this only asks the OS which interface it would route through.
            s.connect(("10.254.254.254", 1))
            ip = s.getsockname()[0]
            if not ip.startswith("127.") and not ip.startswith("0."):
                ips.append(ip)
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def ip_allowed(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return addr.is_private or addr.is_loopback or addr.is_link_local or addr in CGNAT


class User:
    __slots__ = ("token", "nick", "color", "ip", "is_host", "streams",
                 "last_detach", "sent")

    def __init__(self, nick, color, ip, is_host):
        self.token = secrets.token_urlsafe(24)
        self.nick = nick
        self.color = color
        self.ip = ip
        self.is_host = is_host
        self.streams = []              # one queue per open EventSource
        self.last_detach = time.time()  # when the last stream closed
        self.sent = deque()            # timestamps for rate limiting

    def public(self):
        return {"nick": self.nick, "color": self.color, "host": self.is_host}


class ChatState:
    def __init__(self, key, log_path, history_size):
        self.lock = threading.RLock()
        self.users = {}                          # token -> User
        self.history = deque(maxlen=history_size)  # (msg dict, visibility set|None, sse bytes)
        self.next_id = 1
        self.key = key
        self.log_path = log_path
        self.key_fails = {}                      # ip -> deque[timestamps]
        self.color_cursor = 0
        self.boot = secrets.token_hex(4)

    # ---- helpers -------------------------------------------------------
    def find_nick(self, nick):
        low = nick.lower()
        for u in self.users.values():
            if u.nick.lower() == low:
                return u
        return None

    def users_payload(self):
        return sorted((u.public() for u in self.users.values()),
                      key=lambda x: (not x["host"], x["nick"].lower()))

    @staticmethod
    def _put(q, item):
        try:
            q.put_nowait(item)
        except queue.Full:
            pass  # a stalled client misses this event; it will catch up on reconnect

    def _deliver(self, raw, visible_to=None, exclude=None):
        for u in self.users.values():
            if u is exclude:
                continue
            if visible_to is not None and u.token not in visible_to:
                continue
            for q in u.streams:
                self._put(q, raw)

    @staticmethod
    def sse(event, data, eid=None):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        head = f"id: {eid}\n" if eid is not None else ""
        return f"{head}event: {event}\ndata: {body}\n\n".encode("utf-8")

    # ---- messages ------------------------------------------------------
    def add_message(self, kind, text, sender=None, to=None):
        with self.lock:
            msg = {"id": self.next_id, "ts": now_ms(), "type": kind, "text": text}
            self.next_id += 1
            if sender is not None:
                msg["from"] = sender.nick
                msg["color"] = sender.color
                msg["host"] = sender.is_host
            visible = None
            if to is not None:
                msg["to"] = to.nick
                visible = {sender.token, to.token}
            raw = self.sse("msg", msg, msg["id"])
            self.history.append((msg, visible, raw))
            self._deliver(raw, visible)
            if self.log_path and visible is None:
                self._log(msg)
            return msg

    def _log(self, msg):
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(msg["ts"] / 1000))
        if msg["type"] == "chat":
            line = f"[{t}] <{msg['from']}> {msg['text']}"
        elif msg["type"] == "action":
            line = f"[{t}] * {msg['from']} {msg['text']}"
        else:
            line = f"[{t}] -!- {msg['text']}"
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError as e:
            console(f"! could not write log: {e}")

    def broadcast_users(self):
        with self.lock:
            self._deliver(self.sse("users", self.users_payload()))

    def typing(self, user):
        with self.lock:
            self._deliver(self.sse("typing", {"nick": user.nick}), exclude=user)

    # ---- sessions ------------------------------------------------------
    def join(self, nick, ip, is_host):
        with self.lock:
            existing = self.find_nick(nick)
            if existing is not None:
                # Take over our own ghost session (same device, connection dropped).
                if existing.ip == ip and not existing.streams:
                    self.users.pop(existing.token, None)
                    existing.token = secrets.token_urlsafe(24)
                    existing.last_detach = time.time()
                    self.users[existing.token] = existing
                    return existing, False
                return None, False
            u = User(nick, self.color_cursor % COLOR_COUNT, ip, is_host)
            self.color_cursor += 1
            self.users[u.token] = u
            self.add_message("system", f"{nick} has joined the channel")
            self.broadcast_users()
        console(f"+ {nick} joined from {ip}{' (host)' if is_host else ''}")
        return u, True

    def remove(self, user, text, kicked_reason=None):
        with self.lock:
            if self.users.pop(user.token, None) is None:
                return
            for q in user.streams:
                if kicked_reason is not None:
                    self._put(q, self.sse("kicked", {"reason": kicked_reason}))
                self._put(q, None)
            user.streams.clear()
            self.add_message("system", text)
            self.broadcast_users()
        console(f"- {text}")

    def check_key(self, key, ip):
        """Returns None if OK, otherwise an (http_code, error) tuple."""
        if not self.key:
            return None
        now = time.time()
        with self.lock:
            fails = self.key_fails.setdefault(ip, deque())
            while fails and now - fails[0] > KEY_FAIL_WINDOW:
                fails.popleft()
            if len(fails) >= KEY_FAIL_MAX:
                return 429, "TOO MANY ATTEMPTS. WAIT A MINUTE."
            if hmac.compare_digest(str(key or "").encode(), self.key.encode()):
                return None
            fails.append(now)
            return 403, "ACCESS DENIED: WRONG ACCESS KEY"

    def reap(self):
        """Remove users whose connections have been gone longer than the grace period."""
        now = time.time()
        with self.lock:
            gone = [u for u in self.users.values()
                    if not u.streams and now - u.last_detach > GRACE_PERIOD]
            for u in gone:
                self.remove(u, f"{u.nick} has left (connection lost)")
            for ip in [ip for ip, d in self.key_fails.items()
                       if not d or now - d[-1] > KEY_FAIL_WINDOW]:
                del self.key_fails[ip]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TerminalLanChat/" + VERSION
    sys_version = ""
    timeout = 120

    state: ChatState = None
    host_ips = set()
    allow_public = False
    lan_urls = []

    # ---- plumbing ------------------------------------------------------
    def log_message(self, fmt, *args):
        pass  # keep the console readable; presence events are printed instead

    def _common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def send_bytes(self, code, body, ctype, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self._common_headers()
        if ctype.startswith("text/html"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_bytes(code, body, "application/json; charset=utf-8")

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            self.send_json(413, {"error": "REQUEST TOO LARGE"})
            return None
        raw = self.rfile.read(length) if length else b""
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, UnicodeDecodeError):
            self.send_json(400, {"error": "BAD REQUEST"})
            return None

    @property
    def ip(self):
        return self.client_address[0]

    def guard(self):
        if self.allow_public or ip_allowed(self.ip):
            return True
        self.close_connection = True
        self.send_bytes(403, b"403 - local network only\n", "text/plain; charset=utf-8")
        return False

    def user_from(self, token):
        with self.state.lock:
            return self.state.users.get(str(token or ""))

    # ---- routing -------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.guard():
            return
        url = urlsplit(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            return self.serve_static("index.html")
        if path.startswith("/static/"):
            return self.serve_static(path[len("/static/"):])
        if path == "/favicon.ico":
            return self.serve_static("favicon.svg")
        if path == "/api/info":
            with self.state.lock:
                online = len(self.state.users)
            return self.send_json(200, {
                "name": APP_NAME, "version": VERSION, "boot": self.state.boot,
                "keyRequired": bool(self.state.key), "online": online,
                "urls": self.lan_urls,
            })
        if path == "/api/stream":
            return self.stream(parse_qs(url.query))
        self.send_json(404, {"error": "NOT FOUND"})

    def do_POST(self):
        if not self.guard():
            return
        path = urlsplit(self.path).path
        data = self.read_json()
        if data is None:
            return
        routes = {
            "/api/join": self.api_join,
            "/api/send": self.api_send,
            "/api/typing": self.api_typing,
            "/api/leave": self.api_leave,
        }
        fn = routes.get(path)
        if fn is None:
            return self.send_json(404, {"error": "NOT FOUND"})
        try:
            fn(data)
        except Exception as e:  # report, don't drop the connection
            console(f"! error in {path}: {e!r}")
            self.close_connection = True
            try:
                self.send_json(500, {"error": "SERVER ERROR"})
            except OSError:
                pass

    def serve_static(self, name):
        full = os.path.normpath(os.path.join(STATIC_DIR, name))
        if not full.startswith(STATIC_DIR + os.sep) or not os.path.isfile(full):
            return self.send_json(404, {"error": "NOT FOUND"})
        ctype = STATIC_TYPES.get(os.path.splitext(full)[1].lower())
        if ctype is None:
            return self.send_json(404, {"error": "NOT FOUND"})
        with open(full, "rb") as f:
            body = f.read()
        self.send_bytes(200, body, ctype, cache="no-cache")

    # ---- API -----------------------------------------------------------
    def api_join(self, data):
        st = self.state
        # Resume an existing session (page reload, brief network drop).
        token = data.get("token")
        u = self.user_from(token) if token else None
        if u is not None:
            return self.send_json(200, self.session_payload(u))

        err = st.check_key(data.get("key"), self.ip)
        if err:
            return self.send_json(err[0], {"error": err[1]})

        nick = str(data.get("nick") or "").strip()
        if not NICK_RE.match(nick):
            return self.send_json(400, {"error": "INVALID HANDLE: USE 2-16 CHARS (A-Z 0-9 _ -)"})
        is_host = self.ip in self.host_ips
        u, _ = st.join(nick, self.ip, is_host)
        if u is None:
            return self.send_json(409, {"error": f"HANDLE '{nick}' IS ALREADY IN USE"})
        self.send_json(200, self.session_payload(u))

    def session_payload(self, u):
        return {"token": u.token, "nick": u.nick, "color": u.color, "host": u.is_host,
                "boot": self.state.boot, "maxLen": MAX_MSG_LEN}

    def api_typing(self, data):
        u = self.user_from(data.get("token"))
        if u is None:
            return self.send_json(401, {"error": "SESSION EXPIRED"})
        self.state.typing(u)
        self.send_json(200, {"ok": True})

    def api_leave(self, data):
        u = self.user_from(data.get("token"))
        if u is not None:
            self.state.remove(u, f"{u.nick} has left the channel")
        self.send_json(200, {"ok": True})

    def api_send(self, data):
        st = self.state
        u = self.user_from(data.get("token"))
        if u is None:
            return self.send_json(401, {"error": "SESSION EXPIRED"})

        text = CTRL_RE.sub(" ", str(data.get("text") or "")).strip()
        if not text:
            return self.send_json(200, {"ok": True})
        if len(text) > MAX_MSG_LEN:
            return self.send_json(400, {"error": f"MESSAGE TOO LONG (MAX {MAX_MSG_LEN} CHARS)"})

        now = time.time()
        with st.lock:
            while u.sent and now - u.sent[0] > RATE_WINDOW:
                u.sent.popleft()
            if len(u.sent) >= RATE_MAX:
                return self.send_json(429, {"error": "SLOW DOWN: TOO MANY MESSAGES"})
            u.sent.append(now)

        if text.startswith("//"):
            text = text[1:]           # "//" escapes a literal slash
        elif text.startswith("/"):
            return self.run_command(u, text)

        st.add_message("chat", text, u)
        self.send_json(200, {"ok": True})

    def run_command(self, u, text):
        st = self.state
        parts = text.split(" ", 2)
        cmd = parts[0][1:].lower()
        arg1 = parts[1].strip() if len(parts) > 1 else ""
        rest = text.split(" ", 1)[1].strip() if " " in text else ""

        if cmd == "me":
            if not rest:
                return self.send_json(400, {"error": "USAGE: /me <action>"})
            st.add_message("action", rest, u)
            return self.send_json(200, {"ok": True})

        if cmd == "nick":
            new = arg1
            if not NICK_RE.match(new):
                return self.send_json(400, {"error": "INVALID HANDLE: USE 2-16 CHARS (A-Z 0-9 _ -)"})
            with st.lock:
                other = st.find_nick(new)
                if other is not None and other is not u:
                    return self.send_json(409, {"error": f"HANDLE '{new}' IS ALREADY IN USE"})
                old, u.nick = u.nick, new
                if old != new:
                    st.add_message("system", f"{old} is now known as {new}")
                    st.broadcast_users()
            console(f"~ {old} -> {new}")
            return self.send_json(200, {"ok": True, "nick": new})

        if cmd in ("msg", "w", "whisper"):
            body = parts[2].strip() if len(parts) > 2 else ""
            if not arg1 or not body:
                return self.send_json(400, {"error": "USAGE: /msg <handle> <text>"})
            with st.lock:
                target = st.find_nick(arg1)
                if target is None:
                    return self.send_json(404, {"error": f"NO SUCH USER: {arg1}"})
                if target is u:
                    return self.send_json(400, {"error": "TALKING TO YOURSELF?"})
                st.add_message("dm", body, u, to=target)
            return self.send_json(200, {"ok": True})

        if cmd == "kick":
            if not u.is_host:
                return self.send_json(403, {"error": "PERMISSION DENIED: HOST ONLY"})
            with st.lock:
                target = st.find_nick(arg1) if arg1 else None
                if target is None:
                    return self.send_json(404, {"error": f"NO SUCH USER: {arg1 or '?'}"})
                if target is u:
                    return self.send_json(400, {"error": "YOU CANNOT KICK YOURSELF"})
                reason = parts[2].strip() if len(parts) > 2 else ""
                st.remove(target, f"{target.nick} was kicked by {u.nick}"
                                  + (f" ({reason})" if reason else ""),
                          kicked_reason=reason or "removed by host")
            return self.send_json(200, {"ok": True})

        return self.send_json(400, {"error": f"UNKNOWN COMMAND: /{cmd} (TYPE /help)"})

    # ---- Server-Sent Events -------------------------------------------
    def stream(self, qs):
        st = self.state
        token = (qs.get("token") or [""])[0]
        try:
            since = int((qs.get("since") or ["0"])[0])
        except ValueError:
            since = 0
        try:
            since = max(since, int(self.headers.get("Last-Event-ID") or 0))
        except ValueError:
            pass

        with st.lock:
            u = st.users.get(token)
            if u is None:
                return self.send_json(401, {"error": "SESSION EXPIRED"})
            q = queue.Queue(maxsize=2000)
            u.streams.append(q)
            backlog = [raw for (m, vis, raw) in st.history
                       if m["id"] > since and (vis is None or token in vis)]
            users_raw = st.sse("users", st.users_payload())

        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self._common_headers()
            self.end_headers()
            self.wfile.write(b"retry: 2000\n\n" + b"".join(backlog) + users_raw)
            while True:
                try:
                    item = q.get(timeout=PING_INTERVAL)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    continue
                if item is None:
                    break
                # Batch whatever else is already queued into one write.
                chunks = [item]
                closing = False
                while True:
                    try:
                        nxt = q.get_nowait()
                    except queue.Empty:
                        break
                    if nxt is None:
                        closing = True
                        break
                    chunks.append(nxt)
                self.wfile.write(b"".join(chunks))
                if closing:
                    break
        except (OSError, ValueError):
            pass  # client went away
        finally:
            with st.lock:
                if q in u.streams:
                    u.streams.remove(q)
                    if not u.streams:
                        u.last_detach = time.time()


class ChatServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets two servers share a port silently; avoid that.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64


def reaper(state, stop):
    while not stop.wait(3):
        try:
            state.reap()
        except Exception as e:  # never let the janitor die
            console(f"! reaper error: {e}")


def main():
    ap = argparse.ArgumentParser(description=f"{APP_NAME} v{VERSION} - local network chat server")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5000)),
                    help="port to listen on (default 5000)")
    ap.add_argument("--bind", default="0.0.0.0",
                    help="address to bind (default 0.0.0.0 = all interfaces)")
    ap.add_argument("--key", default=os.environ.get("CHAT_KEY", ""),
                    help="optional access key users must enter to join")
    ap.add_argument("--log", metavar="FILE", default="",
                    help="append public chat to this text file (off by default)")
    ap.add_argument("--history", type=int, default=300,
                    help="messages kept in memory for late joiners (default 300)")
    ap.add_argument("--open", action="store_true",
                    help="open the chat in this laptop's browser on start")
    ap.add_argument("--allow-public", action="store_true",
                    help="accept connections from non-private IP ranges (not recommended)")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    state = ChatState(args.key, args.log, max(10, args.history))
    lan_ips = get_lan_ips()
    Handler.state = state
    Handler.allow_public = args.allow_public
    Handler.host_ips = {"127.0.0.1", "::1", *lan_ips}
    Handler.lan_urls = [f"http://{ip}:{args.port}" for ip in lan_ips]

    try:
        httpd = ChatServer((args.bind, args.port), Handler)
    except OSError as e:
        print(f"\n  ERROR: cannot listen on port {args.port}: {e}")
        print(f"  Is another copy already running? Try:  python server.py --port {args.port + 1}\n")
        sys.exit(1)

    stop = threading.Event()
    threading.Thread(target=reaper, args=(state, stop), daemon=True).start()

    bar = "=" * 58
    print(f"\n  {bar}")
    print(f"   {APP_NAME} v{VERSION}  ::  SERVER ONLINE")
    print(f"  {bar}")
    if lan_ips:
        print("   Devices on your Wi-Fi / hotspot can join at:\n")
        for i, url in enumerate(Handler.lan_urls):
            print(f"     >> {url}" + ("   <- most likely" if i == 0 and len(lan_ips) > 1 else ""))
    else:
        print("   ! No network address found. Connect this laptop to Wi-Fi")
        print("     or turn on its hotspot, then restart the server.")
    print(f"\n   On this laptop:  http://localhost:{args.port}")
    print(f"   Access key:      {'ENABLED' if args.key else 'off (anyone on this network can join)'}")
    print(f"   Chat log file:   {os.path.abspath(args.log) if args.log else 'off (messages kept in memory only)'}")
    print("\n   Press Ctrl+C to stop the server.")
    print(f"  {bar}\n", flush=True)

    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://localhost:{args.port}")).start()

    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n  Shutting down. Bye.\n")
    finally:
        stop.set()
        httpd.server_close()


if __name__ == "__main__":
    main()
