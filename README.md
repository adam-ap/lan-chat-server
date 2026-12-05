# Terminal LAN Chat

A real-time group chat that runs on one laptop and works for everyone on the same Wi-Fi or
mobile hotspot. Other people just open an address in their browser. They don't install an app,
create an account or need an internet connection, and it looks like an old-school terminal.

![Terminal LAN Chat v2.0: four people chatting, with a private message and the online list](docs/screenshot.jpg)

```
 laptop (server)  <── same Wi-Fi / hotspot ──>  phones, tablets, PCs (any browser)
 python server.py                               http://192.168.x.x:5000
```

## Why I built it

I built the first version during my internship. A group of us interns sat on the same office
network all day and wanted an easy way to talk among ourselves: trading opinions, planning
lunch, sorting out where to hang out after work. We didn't want to install anything or send
our chatter through outside messaging apps. So I turned my laptop into a small chat server
that anyone on the network could open in a browser.

The green-on-black terminal look was on purpose too. In an office full of terminal windows,
a chat that looks like one fits right in.

**v1.0** worked, and people kept using it. After a while my peers started asking for more:
private messages, seeing who's online, not losing messages when the Wi-Fi dropped, and a
version that worked properly on phones. **v2.0** is the answer to those requests. It was
rebuilt with no dependencies, given a full CRT-terminal redesign, and its v1.0 rough edges
were fixed. People asking for an update was the best sign that this small first project
was actually useful.

### The problem it solves

* **Talk to the people around you without third-party apps.** Messages stay between the
  devices on your network and the laptop running the server.
* **Nothing to install for participants.** A browser is enough on any phone, tablet or PC.
* **Works offline.** A phone hotspot with no data is enough.
* **Easy for non-technical people.** The host double-clicks a file, and everyone else types
  one address.

## Features

* **Real-time messaging** with Server-Sent Events. On a LAN, delivery takes a few milliseconds.
* **Zero dependencies.** The server is pure Python standard library, and the client is plain
  HTML/CSS/JS. There's no `pip install`, no CDN and no build step.
* **Chat features:** online user list, private messages (`/msg`, `/r`), actions (`/me`),
  nickname changes, typing indicator, @mention highlighting, sound alerts, clickable links,
  and an unread count in the tab title.
* **Terminal feel:** CRT scanlines and glow, a boot sequence, IRC-style commands, ↑/↓ command
  history, Tab-completion of handles, and 4 colour themes (green, amber, cyan, white).
* **Works on phones:** full-screen layout, a slide-over user list, and no zoom-on-focus.
* **Holds up on flaky networks:** refreshing the page keeps your session, short Wi-Fi drops
  are covered by a 20-second grace period, missed messages are replayed, and clients
  reconnect on their own after a server restart.
* **Privacy controls:** only local/private network addresses are accepted, an optional access
  key lets people in, the host can `/kick`, and history is kept in memory only unless you ask
  for a log file.

## Quick start

**Host laptop** (needs Python 3.8+, and only on this laptop):

* **Windows:** double-click **`start.bat`**. It starts the server and opens the chat.
* **Any OS:** run `python server.py`.

The console shows the address to share:

```
   Devices on your Wi-Fi / hotspot can join at:

     >> http://192.168.43.120:5000
```

The same address is shown inside the chat, in **USERS → // INVITE**.

**Everyone else:**

1. Join the **same Wi-Fi or hotspot** as the host laptop.
2. Open the address in a browser, e.g. `http://192.168.43.120:5000`.
3. Pick a handle (plus the access key, if the host set one) and start typing.

Hotspot tips: if the laptop is connected to a phone's hotspot, use the laptop's address on that
hotspot (often `192.168.43.x` or `172.20.10.x`). If the laptop *is* the hotspot (Windows
"Mobile hotspot"), the address is usually `http://192.168.137.1:5000`.

### Server options

| Option | What it does |
|---|---|
| `--port 5050` | Use a different port (default `5000`) |
| `--key secret123` | Require an access key to join |
| `--log chat.log` | Append public messages to a text file (off by default) |
| `--history 500` | How many recent messages late joiners see (default 300) |
| `--open` | Open the chat in the host's browser on start |
| `--allow-public` | Accept non-private IP addresses (not recommended) |

Options work with the launcher too: `start.bat --key pizza42`.

## Commands

| Command | |
|---|---|
| `/help` | list commands |
| `/nick <handle>` | change your handle |
| `/me <action>` | action message (`* kern raises hand`) |
| `/msg <handle> <text>` (`/w`) | private message |
| `/r <text>` | reply to the last private message |
| `/who` | who's online |
| `/clear` | clear your screen |
| `/theme green\|amber\|cyan\|white` | change colour theme (saved per device) |
| `/mono` | single-colour handles |
| `/beep` | toggle sound on mentions and DMs |
| `/quit` | disconnect |
| `/kick <handle> [reason]` | **host only:** remove a user |

Keys: **↑/↓** recall previous lines, **Tab** completes a handle, and `//text` sends a message
that starts with `/`. Tap a name in the user list to start a private message.

The **host** is whoever opens the chat on the server laptop itself. They're marked `@` and are
the only one who can `/kick`. Other devices can't claim host rights, because the server
decides based on the network address a connection comes from.

## How it works

```
 browser ──POST /api/join────────▶ ┐
 browser ──POST /api/send────────▶ │  server.py (Python stdlib)
 browser ◀──GET /api/stream (SSE)─ ┘   ThreadingHTTPServer + in-memory state
```

* **Sending** is a small JSON `POST`. **Receiving** is a single long-lived
  [Server-Sent Events](https://developer.mozilla.org/docs/Web/API/Server-sent_events) stream
  per browser tab. Every modern browser supports SSE, and it reconnects automatically.
* Each message gets an increasing ID. A reconnecting client sends the last ID it saw and gets
  only what it missed, so nothing is duplicated or lost.
* Sessions are random tokens. If a user's stream drops, they stay "online" for 20 seconds before
  a "left" notice, so a Wi-Fi blip doesn't spam the channel.
* The client renders everything with `textContent`, never `innerHTML`, so messages can't inject
  HTML or scripts.

## v1.0 → v2.0

| | v1.0 | v2.0 |
|---|---|---|
| Server stack | Flask + Flask-SocketIO | Python standard library only |
| Setup | `pip install -r requirements.txt` | none; double-click `start.bat` |
| Finding the address | run `ipconfig` yourself | printed by the server and shown in the chat |
| Messages for late joiners | none | last 300 replayed |
| Private messages, user list, typing | no | yes |
| Commands | none | 12 IRC-style commands |
| Access control | anyone on the network | private-IP filter, optional access key, host `/kick` |
| Wi-Fi drop | instant "left"/"joined", messages lost | 20 s grace period, missed messages replayed |
| Phones | input could hide under the address bar, zoom on focus | full-screen layout, slide-over user list |
| Look | green terminal box | full CRT: scanlines, glow, boot sequence, 4 themes |

The full list is in [CHANGELOG.md](CHANGELOG.md). The v1.0 code is kept under the
[`v1.0` tag](../../tree/v1.0).

## Troubleshooting

**Other devices can't connect, but `http://localhost:5000` works on the host.**
Windows Firewall is blocking it. When Windows asks on first run, allow Python on **Private
networks**. If you dismissed that prompt, run this once in an **administrator** PowerShell:

```powershell
New-NetFirewallRule -DisplayName "Terminal LAN Chat" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow -Profile Private
```

Also make sure the network is set to **Private**: Settings → Network & internet → Wi-Fi →
(your network) → Network profile type.

**Guest or public Wi-Fi** often blocks device-to-device traffic ("client isolation"). Use a
phone hotspot or the laptop's Mobile hotspot instead.

**"cannot listen on port 5000".** Something else is using the port. Try `--port 5050`.

**Several addresses are listed.** The first is the most likely. Others can belong to virtual
adapters (WSL, VirtualBox, VPN). Use the one in the same range as the other devices.

## Security notes and limitations

This is a project for small, trusted groups on a local network. Don't expose it to the internet.

* Traffic is **plain HTTP and not encrypted**. Someone on the same network with packet-sniffing
  tools could read it, so don't send passwords or sensitive information.
* Requests from outside private IP ranges are rejected, and the server never contacts the internet.
* The access key keeps uninvited people out, and wrong guesses are limited to 5 per minute per device.
* Messages are capped at 1000 characters and 8 per 5 seconds per user. Control characters are
  stripped, and the client renders messages as plain text.
* A handle isn't proof of identity, and it can be reused after its owner leaves.
* History lives in memory and disappears when the server stops, unless `--log` is used.
* It runs on Python's built-in `http.server`, which is fine for a room full of people but isn't
  a hardened production server.

## Project structure

```
server.py          the whole backend (stdlib only)
start.bat          double-click launcher for Windows
static/index.html  page shell
static/style.css   CRT terminal theme
static/app.js      client: login, live stream, commands, reconnects
docs/              screenshots
CHANGELOG.md       version history
LICENSE            MIT license
```

## License

[MIT](LICENSE). You're free to use, change and share this code, as long as you keep the
copyright notice. Ideas and pull requests are welcome.
