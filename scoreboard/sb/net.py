"""
Connection to Autodarts, in a background thread: sign-in (device code), the board's live state and the
running match, and the game controls (undo, next player, reset board).
The UI thread reads `Shared` and calls the control methods; nothing here touches pygame.
"""
import json
import logging
import os
import socket
import threading
import time
from typing import Any, Dict, Optional

from . import segments

# aiohttp and websockets are loaded by the background thread (_main), not here: they take seconds to
# load on the Pi at boot, and the screen should not wait for them.
asyncio = None
aiohttp = None
websockets = None

log = logging.getLogger("scoreboard.net")

AUTH = "https://api.autodarts.com/auth/v1"
GS = "https://api.autodarts.com/gs/v0"
BS = "https://api.autodarts.com/bs/v0"
WS_TICKET = "https://play.ws.autodarts.com/ms/v0/tickets"
WS_URL = "wss://play.ws.autodarts.com/ms/v0/subscribe?code={}"
DEVICE_CLIENT = "darts-caller"
PLAY_CLIENT = "autodarts-play"  # what play.autodarts.com signs in as with a username and password
UA = "Mozilla/5.0 (X11; Linux aarch64) AutodartsScoreboard/0.1"
HEADERS = {"Content-Type": "application/json", "User-Agent": UA}
END_WORDS = {"finish", "finished", "end", "ended", "abort", "aborted", "delete", "deleted", "stop", "cancel"}
KEEP_FINISHED = 20.0  # seconds a finished match stays on screen once the board leaves it


class Shared:
    """State the UI reads. Writers hold `lock` and call bump()."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.version = 0
        self.status = "starting"          # starting | login | connecting | online | offline
        self.status_text = "Starting ..."
        self.login: Optional[Dict[str, Any]] = None   # {"link", "code"} while signing in
        self.signed_out = False  # Autodarts ended the login (not a first start)
        self.login_busy = False  # a typed username/password is being checked
        self.avatar: Optional[bytes] = None  # the account's profile picture (image file bytes)
        self.user = ""
        self.user_id = ""
        self.boards: list = []          # [{"id", "name"}] of the account
        self.board_id = ""
        self.board_name = ""
        self.starting = False            # a match is being set up
        self.board_status = ""
        self.match_id: Optional[str] = None
        self.match: Optional[dict] = None
        self.match_ended_at = 0.0
        self.toast: Optional[tuple] = None  # (text, ok, time)

    def bump(self) -> None:
        self.version += 1

    def set(self, **kw: Any) -> None:
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)
            self.bump()

    def say(self, text: str, ok: bool = True) -> None:
        self.set(toast=(text, ok, time.time()))


def _local_ips() -> set:
    """This device's own network addresses."""
    ips = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))  # no packet is sent; picks the outgoing interface
            ips.add(sock.getsockname()[0])
    except OSError:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    return ips


def _own_board(boards: list) -> Optional[dict]:
    """The board running on this device (on the Pi: the board's address is our own)."""
    ips = _local_ips()
    for b in boards:
        ip = str(b.get("ip") or "")
        host = ip.split("://")[-1].split(":")[0].split("/")[0]
        if host and host in ips:
            return b
    return None


def _has_default_route() -> bool:
    """True once the Pi has a way to the internet (an IPv4 default route), or if that cannot be told."""
    try:
        with open("/proc/net/route") as f:
            next(f)
            for line in f:
                p = line.split()
                if len(p) > 3 and p[1] == "00000000" and int(p[3], 16) & 1:
                    return True
        return False
    except (OSError, ValueError, StopIteration):
        return True


def _link_switched_on() -> bool:
    """True once a network interface is switched on: the network service has started and taken over
    the Wi-Fi (or cable), a few seconds before there is an address. Also True if that cannot be told."""
    try:
        for name in os.listdir("/sys/class/net"):
            if name != "lo":
                with open(f"/sys/class/net/{name}/flags") as f:
                    if int(f.read(), 16) & 1:
                        return True
        return False
    except (OSError, ValueError):
        return True


def _wait_for(check, limit: float) -> None:
    until = time.monotonic() + limit
    while time.monotonic() < until and not check():
        time.sleep(0.2)


def _wait_for_network(shared, limit: float = 45.0) -> None:
    """At boot, the connection libraries (several MB, ~2-3 s to load on this processor) are loaded once the
    network service has started: until then it gets the SD card and the processor to itself, and while
    the Wi-Fi connects and gets its address the libraries are loaded."""
    if _has_default_route():
        return
    shared.set(status_text="Waiting for the network")
    _wait_for(lambda: _link_switched_on() or _has_default_route(), limit)


class AutodartsLink:
    def __init__(self, shared: Shared, secrets_path: str, board_manager: str = "http://127.0.0.1:3180",
                 follow_match: Optional[str] = None, raw_log: Optional[str] = None):
        self.s = shared
        self.follow_match = follow_match  # a match to show whatever the board does (testing)
        self.raw_log = raw_log            # file that gets every live message, for debugging
        self.secrets_path = secrets_path
        self.board_manager = board_manager.rstrip("/")
        self.sec: Dict[str, Any] = self._load()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._wake: Optional[asyncio.Event] = None  # set by "Try again" on the screen
        self.http: Optional[aiohttp.ClientSession] = None
        self.ws = None
        self._token_lock: Optional[asyncio.Lock] = None
        self._relogin = False

    # --- secrets -------------------------------------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.secrets_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        tmp = self.secrets_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.sec, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.secrets_path)

    # --- thread --------------------------------------------------------------------------------
    def start(self) -> None:
        threading.Thread(target=self._thread, name="autodarts", daemon=True).start()

    def _thread(self) -> None:
        t = time.monotonic()
        _wait_for_network(self.s)
        if time.monotonic() - t > 0.2:
            log.info("Network service started (waited %.1f s)", time.monotonic() - t)
        t = time.monotonic()
        global asyncio
        import asyncio as _asyncio
        asyncio = _asyncio
        self._t_import = t
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._main())

    def _call(self, coro) -> None:
        if self.loop:
            asyncio.run_coroutine_threadsafe(coro, self.loop)

    # Controls, called from the UI thread
    def undo(self) -> None:
        self._call(self._match_action("undo", "Undo"))

    def next_player(self) -> None:
        self._call(self._match_action("players/next", "Next player"))

    def reset_board(self) -> None:
        self._call(self._reset_board())

    def calibrate_board(self) -> None:
        self._call(self._calibrate_board())

    def correct_dart(self, index: int, label: str) -> None:
        """Dart index (0-2) of the current visit becomes label (T20, S5, 25, Bull, Miss)."""
        self._call(self._correct_dart(index, label))

    def start_match(self, setup: dict) -> None:
        self._call(self._start_match(dict(setup)))

    def end_match(self) -> None:
        self._call(self._end_match())

    def choose_board(self, board_id: str) -> None:
        """Use another board of the account: saved, and the connection restarts on it."""
        self.sec["board_id"] = board_id
        self._save()
        self.s.set(match=None, match_id=None)
        self._relogin = True  # reconnect (keeps the login)
        if self.ws is not None and self.loop:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.ws.close()))

    def retry_now(self) -> None:
        """Try to reach Autodarts again right away instead of waiting for the next attempt."""
        if self.loop and self._wake is not None:
            self.s.set(status="connecting", status_text="Connecting ...")
            self.loop.call_soon_threadsafe(self._wake.set)

    def password_login(self, username: str, password: str) -> None:
        """Sign in with a typed username (or email) and password. The password is only sent to Autodarts,
        never stored; like the QR sign-in, only the tokens Autodarts returns are kept."""
        self._call(self._password_login(username, password))

    def sign_out(self) -> None:
        self.sec = {}
        self._avatar_url = None
        self.s.set(avatar=None)
        try:
            os.remove(self.secrets_path)
        except OSError:
            pass
        self._relogin = True
        if self.ws is not None and self.loop:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.ws.close()))

    # --- main loop -----------------------------------------------------------------------------
    async def _main(self) -> None:
        global aiohttp, websockets
        import aiohttp as _aiohttp
        import websockets as _websockets
        aiohttp, websockets = _aiohttp, _websockets
        log.info("Connection libraries loaded in %.1f s", time.monotonic() - getattr(self, "_t_import", time.monotonic()))
        if not _has_default_route():  # at boot: the Wi-Fi is still connecting
            t = time.monotonic()
            while time.monotonic() - t < 45.0 and not _has_default_route():
                await asyncio.sleep(0.2)
            log.info("Network address there (waited %.1f s)", time.monotonic() - t)
        self._token_lock = asyncio.Lock()
        self._wake = asyncio.Event()
        async with aiohttp.ClientSession(headers={"User-Agent": UA}) as http:
            self.http = http
            delay = 3.0
            while True:
                try:
                    self._relogin = False
                    if not await self._token():
                        await self._device_login()
                        continue
                    await self._run_session()
                    delay = 3.0
                except Exception as e:  # network down, server hiccup ...
                    log.warning("Connection problem: %s", e)
                    self.s.set(status="offline", status_text="No connection to Autodarts")
                    try:  # wait for the next attempt, or for "Try again" on the screen
                        await asyncio.wait_for(self._wake.wait(), delay)
                        delay = 3.0
                    except asyncio.TimeoutError:
                        delay = min(60.0, delay * 2)
                    self._wake.clear()

    # --- tokens --------------------------------------------------------------------------------
    async def _token(self) -> Optional[str]:
        async with self._token_lock:
            if self.sec.get("access_token") and time.time() < self.sec.get("expires_at", 0) - 60:
                return self.sec["access_token"]
            if not self.sec.get("refresh_token"):
                return None
            server_trouble = False
            for ep in ("token", "device/token", "refresh"):
                for cid in (DEVICE_CLIENT, PLAY_CLIENT):
                    body = {"refresh_token": self.sec["refresh_token"], "client_id": cid, "grant_type": "refresh_token"}
                    # Network errors propagate: the main loop retries later and the login is kept
                    async with self.http.post(f"{AUTH}/{ep}", json=body, headers=HEADERS,
                                              timeout=aiohttp.ClientTimeout(total=8)) as r:
                        if r.status == 200:
                            tok = await r.json()
                            self._store_tokens(tok)
                            log.info("Sign-in renewed")
                            return self.sec["access_token"]
                        if r.status >= 500 or r.status == 429:
                            server_trouble = True
            if server_trouble:
                # Autodarts is having trouble, not a sign-out: keep the login and try again later
                raise RuntimeError("Autodarts sign-in service unavailable")
            log.warning("Autodarts no longer accepts the login - showing the sign-in screen")
            self.sec.pop("refresh_token", None)
            self.sec.pop("access_token", None)
            self.sec.pop("expires_at", None)
            self._save()
            self.s.set(signed_out=True)
            return None

    def _store_tokens(self, tok: dict) -> None:
        self.sec["access_token"] = tok["access_token"]
        self.sec["refresh_token"] = tok.get("refresh_token") or self.sec.get("refresh_token")
        self.sec["expires_at"] = time.time() + float(tok.get("expires_in", 900))
        self._save()

    async def _password_login(self, username: str, password: str) -> None:
        self.s.set(login_busy=True)
        try:
            async with self.http.post(f"{AUTH}/login", headers=HEADERS, timeout=aiohttp.ClientTimeout(total=12),
                                      json={"username": username, "password": password, "client_id": PLAY_CLIENT}) as r:
                data = await r.json(content_type=None)
                status = r.status
        except Exception as e:
            log.warning("Password sign-in: %s", e.__class__.__name__)
            self.s.set(login_busy=False)
            self.s.say("Could not reach Autodarts", ok=False)
            return
        finally:
            password = ""
        if status == 200 and isinstance(data, dict) and data.get("access_token"):
            self._store_tokens(data)
            log.info("Signed in with username and password")
            self.s.set(login=None, signed_out=False, login_busy=False, status="connecting", status_text="Signed in")
            self._wake.set()  # the waiting QR sign-in stops and the session starts
            return
        err = data.get("error") if isinstance(data, dict) else None
        code = (err.get("code") if isinstance(err, dict) else err) or ""
        log.info("Password sign-in refused: %s %s", status, code)
        if status in (400, 401) or "credential" in str(code).lower():
            msg = "Username or password incorrect"
        elif status == 403:
            msg = "This account cannot sign in here - use the QR code"
        else:
            msg = f"Sign-in failed ({status})"
        self.s.set(login_busy=False)
        self.s.say(msg, ok=False)

    async def _device_login(self) -> None:
        async with self.http.post(f"{AUTH}/device/code", json={"client_id": DEVICE_CLIENT}, headers=HEADERS,
                                  timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                raise RuntimeError(f"device code refused ({r.status})")
            code = await r.json()
        link = code.get("verification_uri_complete") or code.get("verification_uri") or ""
        self.s.set(status="login", status_text="Sign in to Autodarts",
                   login={"link": link, "code": code.get("user_code", ""),
                          "short": code.get("verification_uri", link)})
        interval = max(2, int(code.get("interval", 5)))
        deadline = time.time() + int(code.get("expires_in", 600))
        body = {"client_id": DEVICE_CLIENT, "device_code": code.get("device_code"),
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}
        while time.time() < deadline:
            try:  # wait for the next check - or stop early when the password sign-in got in
                await asyncio.wait_for(self._wake.wait(), interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            if self.sec.get("access_token") and time.time() < self.sec.get("expires_at", 0) - 60:
                return
            async with self.http.post(f"{AUTH}/device/token", json=body, headers=HEADERS,
                                      timeout=aiohttp.ClientTimeout(total=10)) as r:
                data = await r.json(content_type=None)
            if r.status == 200 and data.get("access_token"):
                self._store_tokens(data)
                self.s.set(login=None, signed_out=False, status="connecting", status_text="Signed in")
                return
            err = str(data.get("error", ""))
            if err == "slow_down":
                interval += 2
            elif err not in ("authorization_pending", ""):
                raise RuntimeError(f"sign-in failed: {err}")
        # code expired: the loop asks for a new one

    async def _load_avatar(self, url: str) -> None:
        """The profile picture, fetched once per sign-in (a small image; the screen shrinks it)."""
        if not url.startswith("https://") or url == getattr(self, "_avatar_url", None):
            return
        try:
            async with self.http.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200 and int(r.headers.get("Content-Length") or 0) < 3_000_000:
                    data = await r.read()
                    if len(data) < 3_000_000:
                        self._avatar_url = url
                        self.s.set(avatar=data)
        except Exception as e:
            log.info("No profile picture: %s", e)

    async def _get(self, url: str) -> Any:
        tok = await self._token()
        async with self.http.get(url, headers={"Authorization": f"Bearer {tok}"},
                                 timeout=aiohttp.ClientTimeout(total=8)) as r:
            if r.status == 200:
                return await r.json()
            if r.status == 401:
                self.sec["expires_at"] = 0
            raise RuntimeError(f"GET {url.rsplit('/', 2)[-2:]} -> {r.status}")

    # --- live session --------------------------------------------------------------------------
    def _background(self, coro) -> None:
        """Run alongside; the set keeps the task alive until it is done (asyncio holds only a weak reference)."""
        if not hasattr(self, "_tasks"):
            self._tasks = set()
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _user_info(self) -> None:
        """Name and profile picture: fetched alongside the board list, the picture in the background."""
        try:
            info = await self._get(f"{AUTH}/userinfo")
            self.s.set(user=info.get("preferred_username") or info.get("name") or "", user_id=info.get("sub") or "")
            self._background(self._load_avatar(info.get("picture") or ""))
        except Exception:
            pass

    async def _run_session(self) -> None:
        self.s.set(status="connecting", status_text="Connecting ...")
        self._background(self._user_info())
        boards = await self._get(f"{BS}/boards") or []
        board = next((b for b in boards if b.get("id") == self.sec.get("board_id")), None) or _own_board(boards) \
            or (boards[0] if boards else None)
        self.s.set(boards=[{"id": b.get("id"), "name": b.get("name") or "Board"} for b in boards if b.get("id")])
        if not board and not self.follow_match:
            self.s.set(status="online", status_text="No board on this account")
            await asyncio.sleep(30)
            return
        bid = board["id"] if board else ""
        if board:
            if self.sec.get("board_id") != bid:
                self.sec["board_id"] = bid
                self._save()
            self.s.set(board_name=board.get("name") or "Board", board_id=bid)
            log.info("Board %s (%s), match on it: %s", board.get("name"), bid, board.get("matchId"))
        if self.follow_match:
            await self._open_match(self.follow_match)
        elif board and board.get("matchId"):
            await self._open_match(board["matchId"])

        tok = await self._token()
        async with self.http.post(WS_TICKET, headers={"Authorization": f"Bearer {tok}"},
                                  timeout=aiohttp.ClientTimeout(total=8)) as r:
            ticket = (await r.json()).get("code")
        async with websockets.connect(WS_URL.format(ticket), ping_interval=20, ping_timeout=20,
                                      max_size=4 * 1024 * 1024) as ws:
            self.ws = ws
            self.s.set(status="online", status_text="Online")
            for topic in ("state", "events", "matches") if bid else ():
                await ws.send(json.dumps({"type": "subscribe", "channel": "autodarts.boards", "topic": f"{bid}.{topic}"}))
            if self.s.match_id:
                await self._subscribe_match(self.s.match_id)
            async for raw in ws:
                if self._relogin:
                    break
                if self.raw_log:
                    with open(self.raw_log, "a", encoding="utf-8") as f:
                        f.write(f"{time.strftime('%H:%M:%S')} {raw}\n")
                try:
                    await self._on_message(bid, json.loads(raw))
                except Exception:
                    log.exception("Bad message")
        self.ws = None
        if not self._relogin:
            raise RuntimeError("websocket closed")

    async def _subscribe_match(self, mid: str) -> None:
        if self.ws is not None:
            for topic in ("state", "events"):
                await self.ws.send(json.dumps({"type": "subscribe", "channel": "autodarts.matches", "topic": f"{mid}.{topic}"}))

    async def _open_match(self, mid: str) -> None:
        self.s.set(match_id=mid, match=None, match_ended_at=0.0)
        await self._subscribe_match(mid)
        try:
            # The live state (scores, turn, darts); the plain match info has only players and rules
            try:
                data = await self._get(f"{GS}/matches/{mid}/state")
            except Exception:
                data = await self._get(f"{GS}/matches/{mid}")
            if self.raw_log:
                with open(self.raw_log, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%H:%M:%S')} REST {json.dumps(data)}\n")
            if isinstance(data, dict) and self.s.match_id == mid:
                self._merge(data)
        except Exception as e:
            log.info("Could not load match %s yet: %s", mid, e)

    def _merge(self, state: dict) -> None:
        with self.s.lock:
            prev = self.s.match
            if state.get("variant") == "Bull-off":
                # keep the match's own scores; just flag the bull-off
                base = dict(prev or {})
                base.update({k: v for k, v in state.items() if k in ("players", "id", "turns", "player")})
                base["bullOff"] = True
                self.s.match = base
            else:
                merged = {**prev, **state} if prev and prev.get("id") in (None, state.get("id")) else dict(state)
                merged["bullOff"] = False
                self.s.match = merged
            self.s.bump()

    async def _on_message(self, bid: str, msg: dict) -> None:
        channel, topic, data = msg.get("channel"), str(msg.get("topic", "")), msg.get("data")
        if not isinstance(data, dict):
            return
        if channel == "autodarts.boards":
            if topic.endswith(".state"):
                status = str(data.get("status") or "")
                self.s.set(board_status=status)
                if "matchId" in data:
                    mid = data.get("matchId")
                    if self.follow_match:
                        pass
                    elif mid and mid != self.s.match_id:
                        await self._open_match(mid)
                    elif not mid and self.s.match_id:
                        self._match_gone()
            elif topic.endswith(".matches"):
                ev = str(data.get("event") or data.get("type") or "").lower()
                mid = data.get("id") or data.get("matchId")
                if self.follow_match:
                    pass
                elif ev in END_WORDS:
                    self._match_gone()
                elif mid and mid != self.s.match_id:
                    await self._open_match(mid)
        elif channel == "autodarts.matches":
            mid = topic.split(".")[0]
            if topic.endswith(".state") and mid == self.s.match_id:
                self._merge(data)

    def _match_gone(self) -> None:
        with self.s.lock:
            finished = bool(self.s.match and self.s.match.get("finished"))
            if finished:
                self.s.match_ended_at = time.time()  # the UI keeps the result up for a while
            else:
                self.s.match = None
            self.s.match_id = None
            self.s.bump()

    # --- controls ------------------------------------------------------------------------------
    async def _match_action(self, path: str, what: str) -> None:
        mid = self.s.match_id
        if not mid:
            self.s.say("No match running", ok=False)
            return
        try:
            tok = await self._token()
            async with self.http.post(f"{GS}/matches/{mid}/{path}", headers={"Authorization": f"Bearer {tok}"},
                                      timeout=aiohttp.ClientTimeout(total=8)) as r:
                ok = r.status in (200, 201, 202, 204)
                self.s.say(what if ok else f"{what} failed ({r.status})", ok=ok)
        except Exception as e:
            self.s.say(f"{what} failed: {e.__class__.__name__}", ok=False)

    async def _correct_dart(self, index: int, label: str) -> None:
        """As play.autodarts.io does it: a dart the board saw is moved (PATCH with its new coordinates),
        a dart it missed is added (POST, like a tap on the website's board)."""
        mid = self.s.match_id
        if not mid:
            self.s.say("No match running", ok=False)
            return
        with self.s.lock:
            turns = (self.s.match or {}).get("turns") or []
            seen = len((turns[-1] or {}).get("throws") or []) if turns and isinstance(turns[-1], dict) else 0
        name = segments.segment(label)["name"]
        try:
            if index < seen:
                await self._api("PATCH", f"{GS}/matches/{mid}/throws",
                                {"changes": {str(index): {"coords": segments.coords(label), "type": "normal"}}})
            else:
                await self._api("POST", f"{GS}/matches/{mid}/throws",
                                {"coords": segments.coords(label), "entry": "manual_coords",
                                 "segment": segments.segment(label)})
            log.info("dart %d corrected to %s", index + 1, name)  # the dart box shows it: no bubble
        except Exception as e:
            log.warning("correction failed: %s", e)
            self.s.say(f"Correction failed: {str(e)[:60]}", ok=False)

    async def _api(self, method: str, url: str, body: Any = None) -> Any:
        """An authorised call; raises with Autodarts' own message when it refuses."""
        tok = await self._token()
        async with self.http.request(method, url, json=body, headers={"Authorization": f"Bearer {tok}"},
                                     timeout=aiohttp.ClientTimeout(total=10)) as r:
            text = await r.text()
            if r.status not in (200, 201, 202, 204):
                try:
                    msg = json.loads(text).get("message") or json.loads(text).get("error") or text
                except (ValueError, AttributeError):
                    msg = text
                raise RuntimeError(f"{r.status}: {str(msg)[:80]}")
            try:
                return json.loads(text) if text else None
            except ValueError:
                return None

    @staticmethod
    def lobby_body(st: dict) -> dict:
        """The lobby play.autodarts.io would create for these setup choices."""
        body = {
            "variant": "X01",
            "settings": {"baseScore": st["base"], "inMode": st["in"], "outMode": st["out"],
                         "bullMode": st["bull"], "maxRounds": st["rounds"]},
            "bullOffMode": st["bulloff"], "isPrivate": True, "legs": st["legs"], "hasReferee": False,
        }
        if st.get("mode") == "sets":
            body["sets"] = st["sets"]
        return body

    @staticmethod
    def player_body(p: dict, bid: str, uid: str, me: str) -> dict:
        """A lobby player as play.autodarts.io adds it: you, a guest on your board, or a bot."""
        if p["kind"] == "me":
            return {"boardId": bid, "name": me, "userId": uid}
        if p["kind"] == "bot":
            return {"cpuPPR": 10 + 10 * int(p["level"]), "cpuSpeed": p.get("speed", "realistic"),
                    "name": f"Bot Level {p['level']}"}
        return {"boardId": bid, "hostId": uid, "name": p["name"]}

    async def _start_match(self, st: dict) -> None:
        """Private lobby -> the players (you, guests on this board, bots) -> start. Mirrors what play.autodarts.io does."""
        bid, uid, me = self.s.board_id, self.s.user_id, self.s.user
        if not bid or not uid:
            self.s.say("Not connected to Autodarts yet", ok=False)
            return
        self.s.set(starting=True)
        lobby_id = None
        try:
            lobby = await self._api("POST", f"{GS}/lobbies", self.lobby_body(st))
            lobby_id = lobby["id"]
            if self.raw_log:
                with open(self.raw_log, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%H:%M:%S')} LOBBY {json.dumps(lobby)}\n")
            for p in st["players"]:
                await self._api("POST", f"{GS}/lobbies/{lobby_id}/players", self.player_body(p, bid, uid, me))
            match = await self._api("POST", f"{GS}/lobbies/{lobby_id}/start")
            mid = (match or {}).get("id")
            log.info("Match started: %s", mid)
            self.s.say("Game on!")
            if mid:
                await self._open_match(mid)
        except Exception as e:
            log.warning("Could not start the match: %s", e)
            self.s.say(f"Could not start: {e}", ok=False)
            if lobby_id:
                try:
                    await self._api("DELETE", f"{GS}/lobbies/{lobby_id}")
                except Exception:
                    pass
        finally:
            self.s.set(starting=False)

    async def _end_match(self) -> None:
        mid = self.s.match_id
        if not mid:
            return
        try:
            await self._api("DELETE", f"{GS}/matches/{mid}")
            self.s.say("Match ended")
        except Exception as e:
            self.s.say(f"Could not end the match: {e}", ok=False)
            return
        with self.s.lock:
            self.s.match, self.s.match_id, self.s.match_ended_at = None, None, 0.0
            self.s.bump()

    async def _reset_board(self) -> None:
        # The board's own manager first (on the Pi itself), then Autodarts' cloud
        attempts = [("POST", f"{self.board_manager}/api/reset", None), ("PUT", f"{self.board_manager}/api/reset", None)]
        if self.sec.get("board_id"):
            attempts.append(("POST", f"{BS}/boards/{self.sec['board_id']}/reset", True))
        await self._board_command(attempts, "Board reset", "Reset failed")

    async def _calibrate_board(self) -> None:
        # The same two routes the Autodarts website uses for its Calibrate button
        attempts = [("POST", f"{self.board_manager}/api/config/calibration/auto", None)]
        if self.sec.get("board_id"):
            attempts.append(("POST", f"{BS}/boards/{self.sec['board_id']}/calibrate", True))
        await self._board_command(attempts, "Calibrating board ...", "Calibration failed")

    async def _board_command(self, attempts, ok_msg: str, fail_msg: str) -> None:
        last = ""
        for method, url, auth in attempts:
            try:
                headers = {"Authorization": f"Bearer {await self._token()}"} if auth else {}
                async with self.http.request(method, url, headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as r:
                    if r.status in (200, 201, 202, 204):
                        self.s.say(ok_msg)
                        return
                    last = str(r.status)
            except Exception as e:
                last = e.__class__.__name__
        self.s.say(f"{fail_msg} ({last})", ok=False)
