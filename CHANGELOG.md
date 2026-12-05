# Changelog

All notable changes to Terminal LAN Chat. Versions are tagged in git (`v1.0`, `v2.0`).

## v2.0

Built because v1.0's users asked for it. It was rewritten from scratch, keeping the same idea:
one laptop serves a terminal-style chat to everyone on the local network.

### Added
- **Online user list**, with an **invite panel** showing the address others should open.
- **Private messages** (`/msg`, `/w`) and **quick reply** (`/r`).
- **Commands:** `/help`, `/nick`, `/me`, `/who`, `/clear`, `/theme`, `/mono`, `/beep`, `/quit`,
  and a host-only `/kick`.
- **Message history:** late joiners see the last 300 messages, configurable with `--history`.
- **Typing indicator**, **@mention highlighting**, **sound alerts** for mentions and DMs,
  and an **unread count** in the tab title.
- **Clickable links** (http/https only, built safely as DOM nodes).
- **↑/↓ command history** and **Tab completion** of handles.
- **Access key** (`--key`), with wrong guesses limited to 5 per minute per device.
- **Host role:** the person using the server laptop is marked `@` and can kick users.
- **Local-network-only filter:** requests from non-private IP addresses are rejected.
- **Optional chat log** (`--log`), off by default.
- **`start.bat` launcher.** It finds Python and opens the chat in the host's browser.
- **Automatic address detection.** The server prints the LAN address(es) to share, so nobody
  has to run `ipconfig`.
- **Session resume.** Refreshing the page keeps your handle and session.
- **Automatic reconnect** after a server restart, with a notice that earlier messages are gone.
- Security headers on every response (Content-Security-Policy, nosniff, no framing).

### Changed
- **No dependencies.** The Flask + Flask-SocketIO server was replaced by one Python
  standard-library file. Live updates now use Server-Sent Events plus small JSON POSTs instead
  of Socket.IO.
- **Full CRT redesign.** The chat now fills the screen, with scanlines, phosphor glow, a
  subtle flicker, a boot sequence with an ASCII logo, and 4 colour themes (green, amber, cyan,
  white). Each user gets a handle colour, and no web fonts are loaded, so it works offline.
- **Phone layout.** The user list becomes a slide-over panel, the layout uses the real visible
  screen height (`100dvh`) and safe areas, and animations respect reduced-motion settings.
- Handles are now 2–16 characters (were 1–20).
- Messages can be up to 1000 characters (were 500).
- Rate limit raised to 8 messages per 5 seconds (was 5). It's now tied to the user's session
  instead of the connection.

### Fixed
- **A Wi-Fi blip no longer spams the channel or loses messages.** v1.0 announced "left" and
  "joined" on every dropped connection, and messages sent in the meantime were gone. v2.0 waits
  20 seconds before announcing a leave, and replays missed messages when the client reconnects.
- **Reconnecting no longer resets the rate limit** (a documented v1.0 limitation).
- **Phones no longer zoom in when you tap the message box.** v1.0 shrank inputs to 14px on
  small screens.
- **The message box no longer hides under the phone's address bar.** v1.0 sized the window
  with `vh` units.
- **Late joiners no longer see an empty screen.** They get recent history.

### Removed
- `requirements.txt` and the `pip install` step.
- The bundled Socket.IO client (`static/socket.io.min.js`, 44 KB).

## v1.0

The first version, built during my internship so interns on the same office network could chat
from their browsers.

- Group chat over the LAN, built with Python, Flask-SocketIO and plain JavaScript.
- Green-on-black terminal-style interface.
- Nickname pop-up. Names are unique (ignoring case), and `system` is reserved.
- Join and leave notices sent as a separate event type, so they can't be faked.
- Messages displayed with `textContent`, so they're never read as HTML.
- Limits: 500 characters per message, 4 KB per packet, 5 messages per 5 seconds per connection.
- Control characters stripped, so log lines can't be faked.
- Automatic re-join with the same nickname after a reconnect.
