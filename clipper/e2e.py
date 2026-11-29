"""Windows end-to-end checks, run by the build (`RareCash.exe --e2e`) on a real Windows machine with Edge.

They exercise the parts that unit tests in a Linux sandbox can't: the real Edge login windows, a leftover
Edge holding the bot profile, the dashboard app window, the tray icon and a real WireGuard tunnel
(two local wireproxy instances). A release is only published when all of them pass.
"""
from __future__ import annotations

import http.server
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from base64 import b64encode
from pathlib import Path

FAKE_PORT = 8899

PAGES = {
    "/app": '<html><body>loading<script>setTimeout(()=>location.href="/login",300)</script></body></html>',
    "/login": '<html><body><h1>Log in to Vyro</h1><input type="email" placeholder="Enter your email">'
              '<button>Continue with email</button></body></html>',
    "/campaigns": '<!doctype html><html><body><nav><a href="/campaigns">Campaigns</a> <a href="/earnings">Earnings</a></nav><h1>Campaigns</h1><div class="grid" style="display:grid;grid-template-columns:1fr 1fr"><div class="c" data-id="kick-adin"><img src="x.png"><div><span>Kick Streaming</span></div><div><p>Clip Adin Ross best moments</p></div><div><b>$1,000</b> <span>PER 1M VIEWS</span></div><small>2d ago</small></div><div class="c" data-id="mrbeast"><div><span>MrBeast</span></div><div><p>Beast Games highlight clips</p></div><div><b>$2.5k</b> <span>PER 1M VIEWS</span></div><small>Locked for new posts</small></div><div class="c" data-id="pod"><div><span>Flagrant Podcast</span></div><div><p>Funniest podcast moments</p></div><div><b>$800</b> <span>PER 1M VIEWS</span></div></div></div><div id="dlg" role="dialog" style="display:none"></div><script>document.querySelectorAll(\'.c\').forEach(c => c.onclick = () => {  history.pushState({}, \'\', \'/campaigns?c=\' + c.dataset.id);  const d = document.getElementById(\'dlg\'); d.style.display=\'block\';  d.innerText = \'Details\\n1.0 CPM\\nLanguage\\nEnglish\\n\' + (c.dataset.id===\'pod\' ? \'Not available in your region\' : \'\');});document.addEventListener(\'keydown\', e => { if (e.key===\'Escape\') { document.getElementById(\'dlg\').style.display=\'none\'; history.pushState({}, \'\', \'/campaigns\'); }});</script></body></html>',
    "/camp": '<!doctype html><html><body><main><h1>Kick Streaming</h1><p>Clip Adin Ross best moments. Clips must be 15-60 seconds. Post on TikTok, YouTube Shorts and Instagram Reels.</p><p>Caption must include #kick @adinross</p><div id="t"><button onclick="document.getElementById(\'joinbox\').style.display=\'block\'" id="join">Join campaign</button></div><div id="joinbox" role="dialog" style="display:none"><p>Accept terms?</p><button onclick="joined()">I agree</button></div><div id="tabs"><button onclick="document.getElementById(\'assets\').style.display=\'block\'">Assets</button></div><div id="assets" style="display:none"><a href="https://drive.google.com/drive/folders/abc">Source folder</a> <a href="https://www.youtube.com/watch?v=xyz">VOD</a> <a href="/withdraw">Withdraw</a></div><div id="sub" style="display:none"><button onclick="document.getElementById(\'form\').style.display=\'block\'">Submit post</button></div><div id="form" style="display:none"><input type="url" placeholder="Paste your post link" id="u"><select><option>YouTube</option><option>TikTok</option></select><button onclick="done()">Submit</button></div><ul id="list"></ul></main><script>function joined(){document.getElementById(\'joinbox\').style.display=\'none\';document.getElementById(\'t\').innerHTML=\'<span>Joined</span>\';document.getElementById(\'sub\').style.display=\'block\';localStorage.j=1}if(localStorage.j){joined()}function done(){const li=document.createElement(\'li\');li.innerText=document.getElementById(\'u\').value+\' - under review\';document.getElementById(\'list\').appendChild(li);document.getElementById(\'form\').style.display=\'none\'}</script></body></html>',
    "/earnings": '<!doctype html><html><body><h1>Earnings</h1><div>Available balance</div><div>$12.50</div><div>Pending</div><div>$4.20</div><div>Total earned</div><div>$30.00</div><table><tr><td>Kick Streaming</td><td><a href="https://www.youtube.com/shorts/abc123">post</a></td><td>12.5K views</td><td>$1.25</td><td>Approved</td></tr><tr><td>MrBeast</td><td><a href="https://www.tiktok.com/@me/video/999">post</a></td><td>800 views</td><td>$0.10</td><td>Pending</td></tr></table><button>Withdraw</button></body></html>',
    "/dash": '<html><head><title>Vyro</title></head><body><h1>Campaigns</h1><a href="/c/1">Podcast</a></body></html>',
}


class _Fake(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path.split("?")[0], "<html><body>ok</body></html>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


# ---- X25519 (RFC 7748) so the test can make WireGuard keys without extra packages ----------
_P = 2 ** 255 - 19
_A24 = 121665


def _x25519(k: bytes, u: bytes) -> bytes:
    k_l = bytearray(k)
    k_l[0] &= 248
    k_l[31] &= 127
    k_l[31] |= 64
    kn = int.from_bytes(k_l, "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in reversed(range(255)):
        kt = (kn >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def _keypair() -> tuple[str, str]:
    priv = secrets.token_bytes(32)
    pub = _x25519(priv, (9).to_bytes(32, "little"))
    return b64encode(priv).decode(), b64encode(pub).decode()


def _edge_running_with(profile: str) -> int:
    if os.name != "nt":
        return 0
    target = str(Path(profile).resolve()).lower().replace("'", "''")
    ps = ("(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -and "
          f"$_.CommandLine.ToLower().Contains('{target}') }} | Measure-Object).Count")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
    try:
        return int(out.stdout.strip() or 0)
    except ValueError:
        return 0


def run(open_app_window) -> int:
    import bot
    from clipper import browser_agent, vpn
    from clipper.botconfig import BotConfig
    from clipper.state import State

    results = []

    def check(name, fn):
        t0 = time.time()
        try:
            detail = fn()
            results.append(True)
            print(f"  OK    {name} ({time.time() - t0:.0f}s)" + (f"  {detail}" if detail else ""), flush=True)
        except Exception as e:
            results.append(False)
            print(f"  FAIL  {name}: {type(e).__name__}: {e}", flush=True)

    work = Path(tempfile.mkdtemp(prefix="rarecash_e2e_"))
    os.chdir(work)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", FAKE_PORT), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{FAKE_PORT}"
    st = State("bot.db")
    cfg = BotConfig()
    cfg.vyro.allowed_domains = ["127.0.0.1"]
    cfg.vyro.profile_dir = str(work / "browser_profile")
    profile = browser_agent.profile_path(cfg.vyro.profile_dir)
    sb = browser_agent.system_browser()
    print(f"Rare Cash Windows e2e (browser: {sb[0] if sb else 'none'}, workdir {work})", flush=True)

    def verify_detects_logged_out():
        cfg.vyro.start_url = f"{base}/app"
        assert bot.verify_login(cfg, st) is False, json.loads(st.get("login_check"))
        return "redirect to /login seen as logged out"

    def verify_detects_logged_in():
        cfg.vyro.start_url = f"{base}/dash"
        assert bot.verify_login(cfg, st) is True, json.loads(st.get("login_check"))
        return "dashboard seen as logged in"

    def leftover_edge_does_not_block():
        assert sb, "no Edge/Chrome found"
        p = subprocess.Popen([sb[1], f"--user-data-dir={Path(profile).resolve()}", "--headless=new",
                              "--no-first-run", "--no-default-browser-check", "about:blank"])
        time.sleep(4)
        assert _edge_running_with(profile) > 0, "test Edge did not start"
        cfg.vyro.start_url = f"{base}/dash"
        ok = bot.verify_login(cfg, st)
        left = _edge_running_with(profile)
        p.kill()
        assert ok, json.loads(st.get("login_check"))
        return f"profile was locked by a leftover Edge; check still passed, {left} bot-profile Edge left"

    def normal_window_login_then_check():
        assert sb, "no Edge/Chrome found"
        st.set("login_done", "0")
        threading.Timer(6, lambda: State("bot.db").set("login_done", "1")).start()  # user presses "Login ho gaya"
        t0 = time.time()
        bot.normal_browser_login(cfg, st, sb, f"{base}/dash")
        took = time.time() - t0
        assert took < 60, f"normal login window did not finish ({took:.0f}s)"
        assert _edge_running_with(profile) == 0, "bot-profile Edge still running after login"
        cfg.vyro.start_url = f"{base}/dash"
        assert bot.verify_login(cfg, st) is True, json.loads(st.get("login_check"))
        return f"window closed in {took:.0f}s, profile free, login check passed"

    def repeated_checks_survive_failure():
        # a failed launch used to break every later browser in the thread ("Sync API inside the asyncio loop")
        os.environ["BOT_CHROME_PATH"] = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "whoami.exe")
        try:
            try:
                with browser_agent.Browser(cfg.vyro.profile_dir + "_x", ["127.0.0.1"], headless=True):
                    pass
            except Exception:
                pass
        finally:
            os.environ.pop("BOT_CHROME_PATH", None)
        cfg.vyro.start_url = f"{base}/dash"
        assert bot.verify_login(cfg, st) is True, json.loads(st.get("login_check"))
        return "browser works again after a failed launch"

    def app_window_opens():
        before = _app_windows()
        open_app_window(f"{base}/dash")
        for _ in range(20):
            time.sleep(0.5)
            if _app_windows() > before:
                break
        else:
            raise AssertionError("dashboard app window did not start")
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine "
                        "-like '*--app=*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                       capture_output=True, timeout=30)
        return "Edge app-mode window started"

    def tray_icon_builds():
        import pystray
        from PIL import Image
        pystray.Icon("RareCashTest", Image.new("RGBA", (64, 64)), "test")
        return "pystray + Pillow OK"

    def vpn_tunnel_end_to_end():
        s_priv, s_pub = _keypair()
        c_priv, c_pub = _keypair()
        server = work / "server.conf"
        server.write_text(f"[Interface]\nPrivateKey = {s_priv}\nAddress = 10.66.0.2/32\nListenPort = 51821\n\n"
                          f"[Peer]\nPublicKey = {c_pub}\nAllowedIPs = 10.66.0.1/32\n\n"
                          f"[TCPServerTunnel]\nListenPort = 8080\nTarget = 127.0.0.1:{FAKE_PORT}\n")
        exe = vpn.ensure_binary()
        import shutil
        srv_exe = work / "test-server-wireproxy.exe"
        shutil.copyfile(exe, srv_exe)
        srv_proc = subprocess.Popen([str(srv_exe), "-c", str(server)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(2)
            name = vpn.save_config("e2e-test", f"[Interface]\nPrivateKey = {c_priv}\nAddress = 10.66.0.1/32\n\n"
                                               f"[Peer]\nPublicKey = {s_pub}\nEndpoint = 127.0.0.1:51821\n"
                                               f"AllowedIPs = 10.66.0.0/24\nPersistentKeepalive = 5\n")
            # an old engine/other program already holding the usual port must not break the VPN
            blocker = socket.socket()
            blocker.bind(("127.0.0.1", vpn.HTTP_PORT))
            blocker.listen(1)
            try:
                vpn.tunnel.start(name)  # its internet check fails here (test server has no internet): fine
            except Exception:
                pass
            blocker.close()
            if not vpn.tunnel.running():
                log = (work / "vpn" / "wireproxy.log")
                tail = log.read_text(errors="replace")[-800:] if log.exists() else "(no log)"
                raise AssertionError(f"client wireproxy not running; status={vpn.tunnel.status()}; log: {tail}")
            assert os.environ.get("HTTPS_PROXY") == vpn.PROXY_URL, "kill switch env not set"
            body = b""
            for _ in range(10):  # first packets wait for the WireGuard handshake
                try:
                    with socket.create_connection(("127.0.0.1", vpn.tunnel.port), timeout=10) as sk:
                        sk.sendall(b"CONNECT 10.66.0.2:8080 HTTP/1.1\r\nHost: 10.66.0.2:8080\r\n\r\n")
                        if b" 200" not in sk.recv(1024).split(b"\r\n")[0]:
                            raise OSError("CONNECT refused")
                        sk.sendall(b"GET /dash HTTP/1.1\r\nHost: 10.66.0.2\r\nConnection: close\r\n\r\n")
                        while chunk := sk.recv(4096):
                            body += chunk
                    if b"Campaigns" in body:
                        break
                except OSError:
                    time.sleep(1)
            assert b"Campaigns" in body, "no page came back through the WireGuard tunnel"
        finally:
            vpn.tunnel.stop()
            srv_proc.kill()
        assert os.environ.get("RARECASH_PROXY") is None, "proxy env not restored after VPN OFF"

        # an engine left running by an earlier (force-closed) Rare Cash on the usual port gets cleaned up
        orphan_cfg = work / "orphan.conf"
        orphan_cfg.write_text(f"WGConfig = {(work / 'vpn' / 'configs' / (name + '.conf')).resolve()}\n\n"
                              f"[http]\nBindAddress = 127.0.0.1:{vpn.HTTP_PORT}\n")
        orphan = subprocess.Popen([str(exe), "-c", str(orphan_cfg)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
        srv_proc = subprocess.Popen([str(srv_exe), "-c", str(server)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            try:
                vpn.tunnel.start(name)
            except Exception as e:
                print(f"    (second start: {e})", flush=True)
            assert orphan.poll() is not None, "orphan engine was not stopped"
            assert vpn.tunnel.port == vpn.HTTP_PORT, f"expected usual port back, got {vpn.tunnel.port}"
        finally:
            vpn.tunnel.stop()
            srv_proc.kill()
            if orphan.poll() is None:
                orphan.kill()
        return (f"port {vpn.HTTP_PORT} was busy -> used {vpn.tunnel.port}; page fetched through a real WireGuard tunnel;"
                " VPN OFF restored the network; leftover engine on the usual port was cleaned up")

    def campaigns_scan_without_ai():
        saved = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            cfg.vyro.start_url = f"{base}/campaigns"
            bot.scan(cfg, st)
        finally:
            if saved is not None:
                os.environ["ANTHROPIC_API_KEY"] = saved
        s = json.loads(st.get("scan_status"))
        items = json.loads(st.get("vyro_marketplace"))["items"]
        assert s["ok"] and s["count"] == 3, s
        by = {i["brand"]: i for i in items}
        assert by["Kick Streaming"]["url"].endswith("?c=kick-adin"), by
        assert by["MrBeast"]["locked"] and not by["Flagrant Podcast"]["region_ok"], by
        return f"{len(items)} campaigns read from the page without Claude"

    def free_mode_vyro_tasks():
        from clipper import vyro
        saved = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            cfg.vyro.start_url = f"{base}/campaigns"
            with bot.browser(cfg) as b:
                d = vyro.campaign_details(b, cfg, f"{base}/camp")
                assert d["joined"] and d["min_seconds"] == 15 and d["max_seconds"] == 60, d
                assert "https://drive.google.com/drive/folders/abc" in d["material_links"], d
                assert "#kick" in d["required_caption"], d
                ok, note = vyro.submit_post(b, cfg, f"{base}/camp", "https://www.youtube.com/shorts/e2e1", "youtube", [])
                assert ok and note == "submitted (free mode)", note
                e = vyro.read_earnings(b, cfg)
                assert e["balance_usd"] == 12.5 and len(e["submissions"]) == 2, e
                assert e["submissions"][0]["views"] == 12500, e
        finally:
            if saved is not None:
                os.environ["ANTHROPIC_API_KEY"] = saved
        return "join + rules + materials, submit link, earnings: all without an API key"

    tests = [("Vyro campaigns scan without AI", campaigns_scan_without_ai),
             ("free mode: join, submit, earnings", free_mode_vyro_tasks),
             ("login check: logged out", verify_detects_logged_out),
             ("login check: logged in", verify_detects_logged_in),
             ("leftover Edge on bot profile", leftover_edge_does_not_block),
             ("normal-window login + check", normal_window_login_then_check),
             ("browser recovers after failed launch", repeated_checks_survive_failure),
             ("dashboard app window", app_window_opens),
             ("tray icon", tray_icon_builds),
             ("built-in VPN tunnel", vpn_tunnel_end_to_end)]
    only = os.getenv("RARECASH_E2E_ONLY")
    for name, fn in tests:
        if not only or only in name:
            check(name, fn)
    srv.shutdown()
    print("E2E ALL OK" if all(results) else "E2E FAILED", flush=True)
    return 0 if all(results) else 1


def _app_windows() -> int:
    ps = ("(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*--app=*' }"
          " | Measure-Object).Count")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
    try:
        return int(out.stdout.strip() or 0)
    except ValueError:
        return 0
