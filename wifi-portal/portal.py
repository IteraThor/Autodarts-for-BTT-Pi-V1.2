#!/usr/bin/env python3
"""
Autodarts setup helper for the BTT Pi - made for a board that travels, and for people who never
want to see a terminal.

Wi-Fi: the board remembers every Wi-Fi it has joined. Whenever it has no network for a while (a new
place, or the router is off) it first tries the remembered ones in range. If none is there, it opens
its own Wi-Fi "Autodarts-Setup": join it with a phone, a page pops up (like hotel Wi-Fi), pick the
Wi-Fi of this place, type the password, done. A wrong password brings the setup Wi-Fi back. While the
setup Wi-Fi is open and nobody uses the page, the board looks for remembered networks every few
minutes, so after a power cut it finds the home router again once that is back up.

Autodarts account: once online, http://autodarts.local (port 80) is a phone-sized page that signs the
board in to Autodarts (one tap, the code is filled in for you) and then sets the board up by itself:
a new account gets a new board, an account with boards gets a choice. The page the phone showed while
the board was switching Wi-Fi jumps there on its own.

Board settings: http://autodarts.local/settings looks after the board without a screen (updates, LED
lighting, time, Wi-Fi, SSH, logs, restart) - see maintenance.py.

Runs all the time as root from systemd (autodarts-wifi-portal.service). Only Python's standard library,
NetworkManager's nmcli and the board's own Autodarts API (http://127.0.0.1:3180) are used. Options:
  --test          ignore the network cable and remembered networks, keep the setup Wi-Fi open (for trying it)
  --ignore-cable  act as if no network cable is plugged in
  --grace N       seconds without network before acting (default 60)
"""
import html
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import maintenance  # noqa: E402  (board settings page)

AP_NAME = "autodarts-setup"          # NetworkManager connection name
AP_SSID = "Autodarts-Setup"          # the Wi-Fi people join
AP_IP = "10.42.0.1"
IFACE = "wlan0"
LOCAL_NAME = "autodarts.local"       # the board's name on the home network (avahi, hostname "autodarts")
CAPTIVE_DNS = "/etc/NetworkManager/dnsmasq-shared.d/autodarts-captive.conf"
CONNECT_TIMEOUT = 40
RECHECK = 180        # with the setup Wi-Fi open: look for remembered networks this often...
IDLE_PAGE = 120      # ...but not while someone used the page in the last 2 minutes
TEST = "--test" in sys.argv                                   # always show the setup page
IGNORE_CABLE = TEST or "--ignore-cable" in sys.argv          # act as if no cable is plugged in
AUTODARTS = "http://127.0.0.1:3180"
def _default_board_name() -> str:
    """Suggested name for a new Autodarts board: "Raspberry Pi 5" on a Pi, else "BTT Pi"."""
    try:
        with open("/proc/device-tree/model", encoding="utf-8", errors="replace") as f:
            model = f.read().strip("\x00 \n")
    except OSError:
        return "BTT Pi"
    m = re.match(r"Raspberry Pi (\d+)", model)
    return f"Raspberry Pi {m.group(1)}" if m else "BTT Pi"


DEFAULT_BOARD_NAME = _default_board_name()
# A touchscreen scoreboard on the board touches this file while its Wi-Fi settings are open. Meanwhile the
# setup Wi-Fi stays closed: while the board is a hotspot it can neither search for networks nor join one.
SCREEN_HOLD = "/dev/shm/scoreboard-wifi"
SCREEN_HOLD_FOR = 90


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def screen_busy() -> bool:
    """Someone is setting up the Wi-Fi on the board's touchscreen right now."""
    try:
        return not TEST and time.time() - os.path.getmtime(SCREEN_HOLD) < SCREEN_HOLD_FOR
    except OSError:
        return False


def nmcli(*args, timeout=60) -> subprocess.CompletedProcess:
    return subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)


def online() -> bool:
    """A real network on Wi-Fi or cable (not our own setup Wi-Fi)."""
    out = nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device").stdout
    for line in out.splitlines():
        dev, typ, state, con = (line.split(":") + ["", "", "", ""])[:4]
        if IGNORE_CABLE and typ == "ethernet":
            continue
        if typ in ("wifi", "ethernet") and state == "connected" and con != AP_NAME:
            return True
    return False


def remembered() -> dict:
    """Wi-Fi networks joined before: {ssid: NetworkManager connection name}."""
    out = nmcli("-t", "-f", "NAME,TYPE", "connection", "show").stdout
    known = {}
    for line in out.splitlines():
        name, _, typ = line.rpartition(":")
        name = name.replace(r"\:", ":")
        if typ != "802-11-wireless" or name == AP_NAME:
            continue
        ssid = nmcli("-g", "802-11-wireless.ssid", "connection", "show", name).stdout.strip()
        if ssid:
            known[ssid] = name
    return known


def join_remembered(networks: list) -> bool:
    """Join the strongest remembered Wi-Fi that is in range."""
    if TEST:
        return False
    known = remembered()
    for n in networks:  # strongest first
        name = known.get(n["ssid"])
        if name:
            log(f"Remembered Wi-Fi '{n['ssid']}' is in range - joining")
            if nmcli("connection", "up", name, timeout=CONNECT_TIMEOUT + 10).returncode == 0 and online():
                return True
    return False


def scan() -> list:
    """Nearby Wi-Fi networks, strongest first, one entry per name."""
    nmcli("device", "wifi", "rescan", "ifname", IFACE, timeout=20)
    time.sleep(4)
    out = nmcli("-t", "-e", "yes", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", IFACE).stdout
    best = {}
    for line in out.splitlines():
        parts, cur, esc = [], "", False
        for ch in line:  # split on unescaped ':'
            if esc:
                cur += ch; esc = False
            elif ch == "\\":
                esc = True
            elif ch == ":":
                parts.append(cur); cur = ""
            else:
                cur += ch
        parts.append(cur)
        if len(parts) < 3 or not parts[0] or parts[0] == AP_SSID or parts[0].startswith("DIRECT-"):
            continue  # hidden names, our own setup Wi-Fi, printers/TVs (Wi-Fi Direct)
        ssid, signal, security = parts[0], int(parts[1] or 0), parts[2]
        if ssid not in best or signal > best[ssid]["signal"]:
            best[ssid] = {"ssid": ssid, "signal": signal, "open": security in ("", "--"), "security": security}
    return sorted(best.values(), key=lambda n: -n["signal"])


def start_ap() -> None:
    os.makedirs(os.path.dirname(CAPTIVE_DNS), exist_ok=True)
    with open(CAPTIVE_DNS, "w") as f:
        f.write(f"# Autodarts setup portal: every name points at the board while the setup Wi-Fi is on\n"
                f"address=/#/{AP_IP}\n")
    nmcli("connection", "delete", AP_NAME)
    nmcli("connection", "add", "type", "wifi", "ifname", IFACE, "con-name", AP_NAME, "autoconnect", "no",
          "ssid", AP_SSID, "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
          "ipv4.method", "shared", "ipv4.addresses", f"{AP_IP}/24", "ipv6.method", "disabled")
    r = nmcli("connection", "up", AP_NAME)
    log(f"Setup Wi-Fi '{AP_SSID}' {'is on' if r.returncode == 0 else 'failed: ' + r.stderr.strip()}")


def stop_ap() -> None:
    nmcli("connection", "down", AP_NAME)
    nmcli("connection", "delete", AP_NAME)
    try:
        os.remove(CAPTIVE_DNS)
    except FileNotFoundError:
        pass


def wifi_profiles() -> dict:
    """Saved Wi-Fi entries: {connection name: ssid} (our setup Wi-Fi left out)."""
    out = nmcli("-t", "-f", "NAME,TYPE", "connection", "show").stdout
    profiles = {}
    for line in out.splitlines():
        name, _, typ = line.rpartition(":")
        name = name.replace(r"\:", ":")
        if typ == "802-11-wireless" and name != AP_NAME:
            profiles[name] = nmcli("-g", "802-11-wireless.ssid", "connection", "show", name).stdout.strip()
    return profiles


def try_connect(ssid: str, password: str, networks: list) -> bool:
    """
    Leave the setup Wi-Fi and join the chosen one, as a new saved network. Its security is set explicitly:
    right after hotspot mode the scan list may not know it yet, and nmcli's quick connect then fails
    ("key-mgmt: property is missing"). Saved networks are never lost: an older entry for the same name
    is only replaced once the new one works, and a failed new entry is removed again.
    """
    seen = next((n for n in networks if n["ssid"] == ssid), None)
    stop_ap()
    time.sleep(2)

    before = wifi_profiles()
    if not password:  # a Wi-Fi the board knows: use its saved password
        for name, known_ssid in before.items():
            if known_ssid == ssid:
                r = nmcli("connection", "up", name, timeout=CONNECT_TIMEOUT + 10)
                if r.returncode == 0 and online():
                    nmcli("connection", "modify", name, "connection.autoconnect", "yes")
                    log(f"Joined saved Wi-Fi '{ssid}'")
                    return True
                log(f"Saved Wi-Fi '{ssid}' did not work: {(r.stderr or r.stdout).strip()}")

    taken = set(nmcli("-t", "-f", "NAME", "connection", "show").stdout.replace(r"\:", ":").splitlines())
    name, i = ssid, 2
    while name in taken:
        name = f"{ssid} ({i})"
        i += 1
    args = ["connection", "add", "type", "wifi", "ifname", IFACE, "con-name", name, "ssid", ssid,
            "connection.autoconnect", "yes"]
    if seen is None:
        args += ["802-11-wireless.hidden", "yes"]  # typed by hand: may be a hidden network
    if password:
        sec = (seen or {}).get("security", "")
        wpa3_only = ("SAE" in sec or "WPA3" in sec) and "WPA2" not in sec and "WPA1" not in sec
        args += ["wifi-sec.key-mgmt", "sae" if wpa3_only else "wpa-psk", "wifi-sec.psk", password,
                 "wifi-sec.wps-method", "disabled"]  # no router push-button try at every start: a second sooner
    r = nmcli(*args)
    if r.returncode != 0:
        log(f"Could not save '{ssid}': {(r.stderr or r.stdout).strip()}")
        return False
    r = nmcli("connection", "up", name, timeout=CONNECT_TIMEOUT + 10)
    if r.returncode == 0 and online():
        log(f"Joined '{ssid}'")
        for other, other_ssid in before.items():  # older entries for this network (e.g. an old password)
            if other_ssid == ssid:
                nmcli("connection", "delete", other)
        return True
    log(f"Could not join '{ssid}': {(r.stderr or r.stdout).strip()}")
    nmcli("connection", "delete", name)
    return False


# --------------------------------------------------------------------------------------------
# Autodarts account: sign in, then claim or create the board - through the board's own API
# --------------------------------------------------------------------------------------------
def ad(method: str, path: str, body=None, timeout=10):
    """Call the board's Autodarts API. Returns (status, parsed JSON or text); status 0 = not reachable."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(AUTODARTS + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode(errors="replace")
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read().decode(errors="replace"), e.code
    except (OSError, ValueError):
        return 0, None
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


class Account:
    """What the setup page shows about Autodarts, and the steps that need no choice from anybody."""

    def __init__(self):
        self.lock = threading.Lock()
        self.boards = None        # last /api/user/boards answer
        self.boards_at = 0.0
        self.message = ""         # an error to show on the page
        self.busy = ""            # what we are doing right now

    def board_list(self, fresh=False):
        if fresh or not self.boards or time.monotonic() - self.boards_at > 20:
            st, b = ad("GET", "/api/user/boards", timeout=15)
            if st == 200 and isinstance(b, dict):
                self.boards, self.boards_at = b, time.monotonic()
        return self.boards

    def state(self) -> dict:
        st, user = ad("GET", "/api/user")
        if st != 200 or not isinstance(user, dict):
            return {"running": False}
        _, system = ad("GET", "/api/system")
        system = system if isinstance(system, dict) else {}
        status = system.get("status", {})
        board_id = ((system.get("config") or {}).get("auth") or {}).get("boardId", "")
        login = user.get("login") or {}
        out = {
            "running": True,
            "signedIn": bool(user.get("signedIn")),
            "user": user.get("name", ""),
            "login": {"active": bool(login.get("active")), "url": login.get("verificationUriComplete", ""),
                      "code": login.get("userCode", ""), "error": login.get("error", "")},
            "boardId": board_id,
            "cloud": status.get("cloud", ""),
            "setupPending": bool(status.get("setupPending")),
            "calibrated": bool(status.get("calibrated")),
            "busy": self.busy,
            "message": self.message,
        }
        b = self.board_list() if out["signedIn"] else None
        if b:  # left out when the list could not be loaded: then nothing is decided for the user
            out["boards"] = {"claimable": [{"id": x.get("id"), "name": x.get("name")} for x in b.get("claimable", [])],
                             "canCreate": bool(b.get("canCreate", True)), "createHint": b.get("createHint", "")}
            out["boardName"] = next((x.get("name") for x in b.get("all", []) if x.get("id") == board_id), "")
        return out

    def sign_in(self) -> dict:
        """Start a sign-in unless one is already waiting; the page opens the returned link."""
        st, user = ad("GET", "/api/user")
        if st == 200 and isinstance(user, dict) and not user.get("signedIn"):
            if not (user.get("login") or {}).get("active"):
                ad("POST", "/api/user/login", timeout=20)
                log("Autodarts sign-in started")
        return self.state()

    def set_up(self, mode: str, board_id: str = "", name: str = "") -> None:
        """Put the board on the account (a new one, or move an existing one here), then finish setup."""
        with self.lock:
            self.message = ""
            if mode == "claim":
                self.busy = "Moving your board here…"
                st, _ = ad("POST", "/api/user/boards/claim", {"boardId": board_id}, timeout=30)
            else:
                self.busy = "Creating your board…"
                st, _ = ad("POST", "/api/user/boards", {"name": (name or DEFAULT_BOARD_NAME)[:40]}, timeout=30)
            log(f"Autodarts board {mode}: HTTP {st}")
            if st not in (200, 201, 204):
                self.message = "That did not work. Please try again."
                self.busy = ""
                return
            self.finish()
            time.sleep(2)  # the account's board list needs a moment to show a new board
            self.board_list(fresh=True)
            self.busy = ""

    def finish(self) -> None:
        st, _ = ad("POST", "/api/setup/finish", timeout=20)
        log(f"Autodarts setup finished: HTTP {st}")

    def autopilot(self) -> None:
        """
        Runs in the background, so nothing depends on the phone staying on the page: an account without
        boards gets a new board right after signing in, and a claimed board finishes its setup.
        """
        while True:
            time.sleep(5)
            try:
                s = self.state()
                if not s.get("running") or not s.get("signedIn") or self.busy:
                    continue
                if not s["boardId"]:
                    b = s.get("boards")
                    if b and not b["claimable"] and b["canCreate"]:
                        self.set_up("new")
                elif s["setupPending"]:
                    self.finish()
            except Exception as e:  # never let the helper die
                log(f"autopilot: {e}")


# --------------------------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------------------------
STYLE = """:root{--bg:#09090b;--card:#18181b;--line:#27272a;--mut:#a1a1aa;--txt:#fafafa;--acc:#2dd4bf;--red:#f87171}
*{box-sizing:border-box}body{margin:0;font:17px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--txt);-webkit-font-smoothing:antialiased}
main{max-width:460px;margin:0 auto;padding:28px 18px 40px}h1{font-size:26px;letter-spacing:-.02em;margin:8px 0 6px}p{color:var(--mut);margin:0 0 18px}
.i{width:20px;height:20px}.c{text-align:center}
.big{width:60px;height:60px;margin:10px auto 16px;border-radius:16px;background:var(--card);border:1px solid var(--line);display:grid;place-items:center;color:var(--acc)}
.big .i{width:28px;height:28px}
.net{display:flex;align-items:center;gap:12px;width:100%;padding:15px 16px;margin:0 0 8px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:inherit;font:inherit;text-align:left;cursor:pointer}
.net.on{border-color:var(--acc);background:#042f2e}.net b{flex:1;font-weight:500;word-break:break-word}.bars{color:var(--acc);letter-spacing:-2px}
.net b small{display:block;font-weight:400;font-size:14px;margin-top:2px}
label{display:block;margin:18px 0 6px;font-weight:500}
input{width:100%;padding:13px 14px;font:inherit;border-radius:10px;border:1px solid var(--line);background:var(--card);color:inherit}
input:focus{outline:none;border-color:var(--acc)}
.go{display:block;width:100%;margin-top:18px;padding:15px;font:inherit;font-weight:600;border:0;border-radius:12px;background:var(--acc);color:#042f2e;cursor:pointer;text-align:center;text-decoration:none}
.go:disabled{opacity:.4}.go.alt{background:var(--card);color:var(--txt);border:1px solid var(--line);font-weight:500}
.err{background:#2a1414;border:1px solid #7f1d1d;color:#fecaca;padding:12px 14px;border-radius:12px;margin:0 0 16px}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-top:20px;color:var(--txt)}b.t{color:var(--acc)}
.show{display:flex;gap:8px;align-items:center;margin-top:8px;color:var(--mut);font-size:15px;font-weight:400}.show input{width:auto}
details{margin-top:14px;color:var(--mut)}summary{cursor:pointer}small{color:var(--mut)}
.spin{width:40px;height:40px;margin:18px auto;border:3px solid var(--line);border-top-color:var(--acc);border-radius:50%;animation:s 1s linear infinite}
@keyframes s{to{transform:rotate(360deg)}}
.foot{display:inline-flex;align-items:center;gap:8px;color:var(--mut);text-decoration:none;font-size:15px}.foot .i{width:17px;height:17px}"""

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Autodarts Wi-Fi setup</title>
<style>__STYLE__</style></head><body><main>
<div class="big">__I_wifi__</div><h1>Connect your dartboard</h1>
<p>1. Tap your Wi-Fi &nbsp; 2. Type its password &nbsp; 3. Tap Connect</p>
__ERROR__
<form method="post" action="/connect" id="f">
__NETWORKS__
<details><summary>My Wi-Fi is not in the list</summary><label for="other">Wi-Fi name</label><input id="other" name="other" autocomplete="off"></details>
<label for="pw">Wi-Fi password</label>
<input id="pw" name="password" type="password" autocomplete="off" enterkeyhint="go">
<label class="show"><input type="checkbox" onclick="pw.type=this.checked?'text':'password'"> show password</label>
<input type="hidden" name="ssid" id="ssid">
<button class="go" id="go" disabled>Connect</button>
</form></main>
<script>
const f=document.getElementById('f'),go=document.getElementById('go'),ssid=document.getElementById('ssid'),other=document.getElementById('other'),pw=document.getElementById('pw');
function upd(){go.disabled=!(ssid.value||other.value.trim())}
document.querySelectorAll('.net').forEach(b=>b.onclick=e=>{e.preventDefault();document.querySelectorAll('.net').forEach(x=>x.classList.remove('on'));b.classList.add('on');ssid.value=b.dataset.ssid;other.value='';upd();
  if(b.dataset.known){pw.value='';pw.placeholder='not needed – saved';go.scrollIntoView({behavior:'smooth',block:'center'})}else{pw.placeholder='';pw.focus()}});
pw.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();if(!go.disabled)f.requestSubmit?f.requestSubmit():f.submit()}});
other.oninput=()=>{if(other.value.trim()){ssid.value='';document.querySelectorAll('.net').forEach(x=>x.classList.remove('on'))}upd()};
</script></body></html>"""

# Shown while the board leaves the setup Wi-Fi. It keeps asking the board, on the home network, whether
# it is there yet, and moves on to the Autodarts sign-in by itself. If the password was wrong the setup
# Wi-Fi comes back, and the page shows the Wi-Fi list again.
DONE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Connecting…</title><style>__STYLE__</style></head><body><main class="c">
<div class="big">__I_wifi__</div><h1>Your board is joining “__SSID__”</h1>
<div class="spin"></div>
<p>This takes about half a minute.</p>
<div class="box" style="text-align:left"><b>Last step:</b><br>1. Make sure your phone is on the Wi-Fi <b class="t">“__SSID__”</b><br>
2. Open your browser (Chrome, Safari…) and type<div style="font-size:30px;font-weight:800;text-align:center;margin:12px 0 4px;color:#14b8a6">__LOCAL__</div></div>
<div class="box" id="hint" hidden></div>
</main><script>
const t0=Date.now(),hint=document.getElementById('hint');
async function ask(url){const c=new AbortController();const t=setTimeout(()=>c.abort(),3500);
  try{const r=await fetch(url,{cache:'no-store',signal:c.signal});return await r.json()}catch(e){return null}finally{clearTimeout(t)}}
async function loop(){
  const home=await ask('http://__LOCAL__/state.json');
  if(home&&!home.ap){location.href='http://__LOCAL__/';return}
  const ap=await ask('http://__AP__/state.json');
  if(ap&&ap.ap&&ap.error){location.href='http://__AP__/';return}
  if((Date.now()-t0)/1000>75){hint.hidden=false;hint.innerHTML='Not working? If the password was wrong, the Wi-Fi <b class="t">Autodarts-Setup</b> comes back within two minutes. Join it again and tap the “sign in” message to try once more.'}
  setTimeout(loop,2000)}
setTimeout(loop,4000);
</script></body></html>"""

# The page on the home network (http://autodarts.local): Autodarts sign-in and board setup
HOME = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Autodarts setup</title><style>__STYLE__</style></head><body><main id="m" class="c"><div class="spin"></div></main>
<p class="c" style="margin:10px 0 30px"><a class="foot" href="/settings">__I_settings__Board settings</a></p>
<script>
const m=document.getElementById('m');let s=null,asked=0,view='';
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function post(path,body){try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});return await r.json()}catch(e){return null}}
function show(key,h){if(view!==key){view=key;m.innerHTML=h}}
function render(){
  if(!s||!s.running){return show('start','<div class="big">__I_clock__</div><h1>Starting Autodarts…</h1><div class="spin"></div><p>This takes up to a minute after plugging the board in.</p>')}
  const err=s.message?'<div class="err">'+esc(s.message)+'</div>':'';
  if(!s.signedIn){
    if(!s.login.active&&Date.now()-asked>8000){asked=Date.now();post('/signin')}
    if(!s.login.url){return show('wait','<div class="big">__I_key__</div><h1>Getting your sign-in ready…</h1><div class="spin"></div>')}
    return show('signin'+s.login.url,'<div class="big">__I_key__</div><h1>Sign in to Autodarts</h1><p>Your board is online. Now link it to your Autodarts account.</p>'+
      '<a class="go" href="'+esc(s.login.url)+'" target="_blank" rel="noopener">Sign in with Autodarts</a>'+
      '<p style="margin-top:14px"><small>No account yet? You can create one on the next page. Your code: <b class="t">'+esc(s.login.code)+'</b></small></p>'+
      '<p><small>After signing in, come back to this page.</small></p>')}
  if(s.busy){return show('busy'+s.busy,'<div class="big">__I_target__</div><h1>'+esc(s.busy)+'</h1><div class="spin"></div>')}
  if(!s.boardId){
    const b=s.boards||{claimable:[],canCreate:true};
    if(!b.claimable.length&&b.canCreate){return show('auto','<div class="big">__I_target__</div><h1>Setting up your board…</h1><div class="spin"></div>')}
    let h='<div class="big">__I_target__</div><h1>Hi '+esc(s.user)+'!</h1><p>Is this a new board, or one you already use with Autodarts?</p>'+err;
    if(b.canCreate){h+='<label for="nm">New board – give it a name</label><input id="nm" value="__DEFAULT__" maxlength="40">'+
      '<button class="go" onclick="post(\\'/board\\',{mode:\\'new\\',name:document.getElementById(\\'nm\\').value})">Set up as a new board</button>'}
    else if(b.createHint){h+='<p>'+esc(b.createHint)+'</p>'}
    if(b.claimable.length){h+='<p style="margin-top:26px">Or move one of your boards to this one:</p>'+b.claimable.map(x=>
      '<button class="go alt" onclick="if(confirm(\\'Move “\\'+this.dataset.n+\\'” here? It stops working on any other device.\\'))post(\\'/board\\',{mode:\\'claim\\',boardId:this.dataset.id})" data-id="'+esc(x.id)+'" data-n="'+esc(x.name)+'">'+esc(x.name)+'</button>').join('')}
    return show('choose'+JSON.stringify(b)+s.message,h)}
  if(s.setupPending){return show('finish','<div class="big">__I_target__</div><h1>Almost done…</h1><div class="spin"></div>')}
  const cal=s.calibrated?'':'<div class="box">Last step, on a computer: open <b class="t">http://__LOCAL__:3180</b> and tap <b>Calibrate</b> so the cameras know your board.</div>';
  show('ready'+s.calibrated+s.boardName,'<div class="big">__I_check__</div><h1>Ready to play!</h1><p>'+(s.boardName?'“'+esc(s.boardName)+'” is ':'Your board is ')+'online as <b class="t">'+esc(s.user)+'</b>.</p>'+
    '<a class="go" href="https://play.autodarts.io">Play</a>'+cal)}
async function poll(){try{const r=await fetch('/state.json',{cache:'no-store'});s=(await r.json()).autodarts}catch(e){s=null}render();setTimeout(poll,2500)}
poll();
</script></body></html>"""


class Portal:
    def __init__(self):
        self.networks: list = []
        self.error = ""
        self.request: dict = {}
        self.target = ""          # the Wi-Fi the board is switching to
        self.ap_on = False
        self.wake = threading.Event()
        self.last_seen = 0.0      # when someone last loaded the page
        self.account = Account()
        self.change_wifi = False  # "Connect to a different Wi-Fi" on the settings page
        self.maint = maintenance.Maintenance(self.request_wifi_change)

    def request_wifi_change(self) -> None:
        self.change_wifi = True

    def page(self) -> str:
        if self.networks:
            nets = "".join(
                f'<button type="button" class="net" data-ssid="{html.escape(n["ssid"], quote=True)}"'
                f' data-known="{1 if n.get("known") else ""}">'
                f'<b>{html.escape(n["ssid"])}'
                f'{"<small>saved – no password needed</small>" if n.get("known") else "<small>open</small>" if n["open"] else ""}</b>'
                f'<span class="bars">{"▂▄▆█"[: max(1, min(4, n["signal"] // 25 + 1))]}</span></button>'
                for n in self.networks)
        else:
            nets = "<p>No Wi-Fi found nearby. Type its name below.</p>"
        err = f'<div class="err">{html.escape(self.error)}</div>' if self.error else ""
        return fill(PAGE).replace("__NETWORKS__", nets).replace("__ERROR__", err)


def fill(page: str) -> str:
    page = (page.replace("__EXTRA__", maintenance.EXTRA_STYLE).replace("__STYLE__", STYLE)
            .replace("__LOCAL__", LOCAL_NAME).replace("__AP__", AP_IP).replace("__DEFAULT__", DEFAULT_BOARD_NAME))
    return maintenance.icons(page)


def make_handler(portal: Portal):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body="", ctype="text/html; charset=utf-8", headers=None):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj):
            # readable from the setup Wi-Fi page too, which asks across addresses
            self._send(200, json.dumps(obj), "application/json", {"Access-Control-Allow-Origin": "*"})

        def _json_private(self, obj):
            self._send(200, json.dumps(obj), "application/json")

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(min(n, 4096)) or b"{}")
            except ValueError:
                return {}

        def _settings_ok(self) -> bool:
            """The settings page answers only under the board's own names and addresses (no other website
            can reach it through a look-alike name), and while the setup Wi-Fi is open only on that."""
            raw = (self.headers.get("Host") or "").lower()
            host = raw[1:].split("]")[0] if raw.startswith("[") else raw.split(":")[0]  # without the port
            if portal.ap_on:
                return host == AP_IP
            me = socket.gethostname().lower()
            return (host in (LOCAL_NAME, me, me + ".local", "localhost", AP_IP)
                    or host.endswith(".ts.net")  # the board's Tailscale name (names only Tailscale hands out)
                    or bool(re.fullmatch(r"[0-9.]+|[0-9a-f:]+", host)))

        def settings_get(self, path):
            if path == "/settings":
                return self._send(200, fill(maintenance.SETTINGS_PAGE))
            if path == "/settings/state.json":
                return self._send(200, json.dumps(portal.maint.state()), "application/json")
            if path == "/settings/log":
                what = parse_qs(self.path.partition("?")[2]).get("what", [""])[0]
                return self._send(200, portal.maint.log(what), "text/plain; charset=utf-8")
            return self._send(404, "")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path.startswith("/settings") and self._settings_ok():
                return self.settings_get(path)
            if path == "/state.json":
                out = {"ap": portal.ap_on, "error": portal.error if portal.ap_on else "", "target": portal.target}
                if not portal.ap_on:
                    out["autodarts"] = portal.account.state()
                return self._json(out)
            if portal.ap_on:
                host = (self.headers.get("Host") or "").split(":")[0]
                # Phones test a known address to find out whether they are online: sending them to our page
                # makes the setup page pop up by itself
                if host != AP_IP:
                    return self._send(302, headers={"Location": f"http://{AP_IP}/"})
                portal.last_seen = time.monotonic()
                return self._send(200, portal.page())
            return self._send(200, fill(HOME))

        def do_POST(self):
            path = self.path.split("?")[0]
            if path == "/settings/do":
                # The custom header keeps other websites from pressing these buttons (browsers only send it
                # from our own page)
                if not self._settings_ok() or self.headers.get("X-Autodarts") != "1":
                    return self._send(403, "")
                b = self._body()
                try:
                    return self._json_private(portal.maint.act(str(b.get("action", "")), b))
                except Exception as e:  # never let a button take the helper down
                    log(f"settings: {e}")
                    return self._json_private({"ok": False, "msg": f"Something went wrong: {e}"})
            if path == "/connect" and portal.ap_on:
                return self.connect()
            if portal.ap_on:
                return self._send(404, "")
            if path == "/signin":
                return self._json(portal.account.sign_in())
            if path == "/board":
                b = self._body()
                mode = "claim" if b.get("mode") == "claim" and b.get("boardId") else "new"
                threading.Thread(target=portal.account.set_up, daemon=True,
                                 args=(mode, str(b.get("boardId", "")), str(b.get("name", "")).strip())).start()
                time.sleep(0.3)
                return self._json({"ok": True})
            return self._send(404, "")

        def connect(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(min(n, 4096)).decode(errors="replace"))
            ssid = (form.get("other", [""])[0].strip() or form.get("ssid", [""])[0]).strip()
            password = form.get("password", [""])[0]
            if not ssid:
                portal.error = "Choose your Wi-Fi first."
                return self._send(303, headers={"Location": f"http://{AP_IP}/"})
            if password and not 8 <= len(password) <= 63:
                portal.error = "Wi-Fi passwords have 8 to 63 characters. Please check it."
                return self._send(303, headers={"Location": f"http://{AP_IP}/"})
            self._send(200, fill(DONE).replace("__SSID__", html.escape(ssid)))
            portal.error = ""
            portal.request = {"ssid": ssid, "password": password}
            portal.wake.set()

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # a phone that closes the page mid-request is normal, not worth a traceback in the log
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def main() -> None:
    grace = 60
    if "--grace" in sys.argv:
        grace = int(sys.argv[sys.argv.index("--grace") + 1])

    portal = Portal()
    server = Server(("0.0.0.0", 80), make_handler(portal))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=portal.account.autopilot, daemon=True).start()
    threading.Thread(target=portal.maint.camera_watch, daemon=True).start()
    stop_ap()  # a setup Wi-Fi left over from before a restart
    offline_since = None
    log("Watching the network")

    while True:
        if online() and not portal.change_wifi:
            portal.ap_on = False
            if offline_since is not None:
                log("Online")
            offline_since = None
            time.sleep(10)
            continue
        if portal.change_wifi and offline_since is None:
            offline_since = time.monotonic() - grace
            log("Asked to change the Wi-Fi - opening the setup Wi-Fi")
        if offline_since is None:
            offline_since = time.monotonic()
            log(f"No network - waiting {grace}s before stepping in")
        if time.monotonic() - offline_since < grace:
            time.sleep(5)
            continue
        if screen_busy() and not portal.change_wifi:
            time.sleep(5)  # the touchscreen is choosing a Wi-Fi: let it
            continue

        portal.networks = scan()
        known = set(wifi_profiles().values())
        for n in portal.networks:
            n["known"] = n["ssid"] in known
        portal.networks.sort(key=lambda n: not n["known"])  # saved ones first, then by signal
        log(f"Found {len(portal.networks)} networks")
        if not portal.change_wifi and join_remembered(portal.networks):
            continue

        # Open the setup Wi-Fi until someone picks a network, or it is time to look around again
        start_ap()
        portal.ap_on = True
        portal.wake.clear()
        opened = time.monotonic()
        while not portal.wake.wait(10):
            if screen_busy():
                break
            idle = time.monotonic() - max(opened, portal.last_seen)
            if not TEST and time.monotonic() - opened >= RECHECK and idle >= IDLE_PAGE:
                break
        if not portal.wake.is_set():
            log("The touchscreen is setting up the Wi-Fi - closing the setup Wi-Fi" if screen_busy()
                else "Nobody used the setup page - looking for remembered Wi-Fi again")
            portal.change_wifi = False
            portal.ap_on = False
            stop_ap()
            continue
        time.sleep(3)  # let the phone show the "Connecting" page first
        req = portal.request
        portal.target = req["ssid"]
        # ap_on stays set while switching, so a phone that still reaches us is told to keep waiting
        if try_connect(req["ssid"], req["password"], portal.networks):
            portal.change_wifi = False
            portal.ap_on = False
            portal.error = ""
            offline_since = None
            continue
        portal.error = f"Could not connect to “{req['ssid']}”. Check the password and try again."


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop_ap()
