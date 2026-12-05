# Terminal LAN Chat

A lightweight, terminal-styled group chat for devices on the same local network.
Built with Python, Flask-SocketIO and plain JavaScript. No database, and it works
without an internet connection once installed.

![Two users chatting](docs/screenshot.jpg)

## Run it

```
pip install -r requirements.txt
python app.py
```

On the host computer, open `http://localhost:5000`. Other devices on the same
network open `http://<host-ip>:5000` (find the host's IP with `ipconfig` on
Windows or `ip addr` on Linux). Your firewall may ask you to allow Python.

## Security measures

| Risk | What the app does |
|---|---|
| Impersonation | The server stores each connection's nickname and attaches it to every message. Duplicate names (ignoring case) and `system` are rejected. |
| Fake system notices | Join and leave notices are sent as a separate event type that clients cannot trigger with custom text. |
| HTML/script injection | Messages are displayed with `textContent`, so they are never read as HTML. |
| Oversized input | Messages are limited to 500 characters and incoming packets to 4 KB. |
| Message spam | Each connection can send 5 messages every 5 seconds. |
| Fake log lines | Control characters are removed before messages are printed or sent. |
| Reading without joining | Only users who have a nickname receive messages. |

## Limitations

This is a learning project for trusted networks. Do not expose it to the internet.

- No passwords: anyone who can reach port 5000 can join. A nickname is not proof
  of identity, and a name can be reused after its owner leaves.
- No HTTPS: others on the network may be able to read the traffic.
- The rate limit is per connection, so reconnecting resets it. Joining and
  leaving repeatedly is not limited.
- It runs on Flask's development server.
- Messages are not saved. Users see only what is sent while they are connected.

## Credits

Includes the [Socket.IO client](https://socket.io) 4.5.4 (MIT License) in `static/`.
