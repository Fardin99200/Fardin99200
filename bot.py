"""Rare Cash bot engine (24x7).

Loop: scan Vyro campaigns -> route to niche pages -> join + read material -> make clips ->
post on YouTube Shorts / Instagram Reels (rate-limited per page) -> submit post links on Vyro ->
refresh views for analytics.

Usually started by the dashboard (python rarecash.py). Standalone use:
    python bot.py --login          # one time: log in to Vyro in the bot's browser
    python bot.py --setup-youtube  # one time: connect each page's YouTube channel
    python bot.py                  # run forever without the dashboard
    python bot.py --once           # one cycle (for testing)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from clipper import instagram, network, pipeline, telegram, tiktok, uploader, vpn, vyro
from clipper.telegram import notify
from clipper.botconfig import BotConfig, Page
from clipper import browser_agent
from clipper.browser_agent import Browser
from clipper.config import Campaign
from clipper.state import State

log = logging.getLogger("bot")
OUT = Path("output")
CONFIG = "bot.yaml"
STATS_EVERY_HOURS = 2


def setup_logging() -> None:
    if log.handlers:
        return
    Path("logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler("logs/bot.log", encoding="utf-8")):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)


def status(st: State, text: str) -> None:
    st.set("status", text)
    st.set("heartbeat", time.time())


def browser(cfg: BotConfig) -> Browser:
    # a VPN extension only works in a visible window, so extensions imply headless off
    return Browser(cfg.vyro.profile_dir, cfg.vyro.allowed_domains,
                   cfg.vyro.headless and not cfg.vyro.allow_extensions, cfg.vyro.allow_extensions)


def page_platforms(page: Page) -> list[str]:
    out = []
    if page.youtube and page.youtube.enabled:
        out.append("youtube")
    if page.instagram and page.instagram.enabled:
        out.append("instagram")
    if page.tiktok and page.tiktok.enabled:
        out.append("tiktok")
    return out


def platform_allowed(platform: str, campaign_platforms: list[str]) -> bool:
    if not campaign_platforms:
        return True  # campaign didn't say; assume all
    names = {"youtube": ("youtube", "shorts", "yt"), "instagram": ("instagram", "reels", "ig"),
             "tiktok": ("tiktok", "tik tok", "tt")}
    return any(any(n in p.lower() for n in names[platform]) for p in campaign_platforms)


def is_manual(campaign_url: str) -> bool:
    return campaign_url.startswith("manual:")


# ---------------------------------------------------------------- 1. scan

def scan_status(st: State, ok: bool, msg: str, count: int | None = None, how: str = "") -> None:
    st.set("scan_status", json.dumps({"at": time.time(), "ok": ok, "msg": msg, "count": count, "how": how},
                                     ensure_ascii=False))


def has_claude() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def list_marketplace(b: Browser, cfg: BotConfig, active: BotConfig) -> tuple[list[dict], str]:
    """Fast page read first (no AI). Claude agent only if the page layout wasn't recognised."""
    try:
        found = vyro.quick_scan(b, cfg)
        if found:
            return found, "direct"
        log.info("  direct read found nothing, trying the AI agent")
    except vyro.LoginRequired:
        raise
    except Exception as e:
        log.warning(f"  direct read failed: {e}")
    if not has_claude():
        return [], "direct"
    return vyro.scan_campaigns(b, active), "ai"


def scan(cfg: BotConfig, st: State) -> None:
    active = cfg.model_copy(update={"pages": [p for p in cfg.pages if p.enabled]})
    pending = st.campaigns("pending")  # Vyro links you added in the dashboard
    status(st, "Vyro pe naye campaigns dhundh raha hai")
    log.info("Scanning Vyro campaigns...")
    scan_status(st, True, "Scan chal raha hai...", None, "")
    try:
        with browser(cfg) as b:
            if has_claude():
                for row in pending:
                    read_campaign(b, cfg, st, row["url"], row["title"] or "", json.loads(row["data"]), row["page"], active)

            found, how = list_marketplace(b, cfg, active)
            log.info(f"  {len(found)} campaigns on Vyro ({how})")
            st.set("vyro_marketplace", json.dumps({"at": time.time(), "items": found}, ensure_ascii=False))
            if found:
                scan_status(st, True, f"{len(found)} campaigns mile", len(found), how)
            else:
                where = b.page.url
                text = ""
                try:
                    text = (b.page.inner_text("body") or "").lower()
                except Exception:
                    pass
                if "not available in your region" in text:
                    msg = ("Vyro bol raha hai 'Not available in your region': bot ka browser abhi India IP pe hai. "
                           "VPN on karo (Rare Cash VPN, ya bot browser mein VeePN extension).")
                else:
                    msg = f"Vyro page pe koi campaign card nahi mila ({where})."
                    if not has_claude():
                        msg += " Claude API key daal do to AI se dhundhega."
                scan_status(st, False, msg, 0, how)

            if not active.pages or not has_claude():
                return  # marketplace list only; joining needs pages + Claude
            new = [c for c in found if c.get("url") and not st.campaign_known(c["url"])
                   and c.get("region_ok", True) and not c.get("locked")]
            if not new:
                return
            routes = {r.url: r for r in vyro.route_campaigns(new, active)}
            accepted = 0
            for c in new:
                r = routes.get(c["url"])
                page = r.page if r and active.page(r.page) else ""
                c["cpm_usd"] = (r.cpm_usd if r else None) or c.get("cpm_usd")
                cpm_ok = c["cpm_usd"] is None or c["cpm_usd"] >= cfg.vyro.min_cpm_usd
                usable = page and cpm_ok and any(platform_allowed(p, c.get("platforms") or [])
                                                 for p in page_platforms(active.page(page)))
                if not usable:
                    st.add_campaign(c["url"], c.get("title", ""), {**c, "skip_reason": r.reason if r else "no match"}, "", "skipped")
                    log.info(f"  skip: {c.get('title')} ({r.reason if r else 'no route'})")
                    continue
                if accepted >= cfg.vyro.max_new_campaigns_per_scan:
                    continue  # left unknown, so the next scan picks it up
                if read_campaign(b, cfg, st, c["url"], c.get("title", ""), c, page):
                    accepted += 1
    except vyro.LoginRequired:
        scan_status(st, False, "Vyro login nahi hai / expire ho gaya. Settings → Vyro Login.", 0)
        raise
    except Exception as e:
        cur = json.loads(st.get("scan_status", "{}") or "{}")
        if not cur.get("count"):
            scan_status(st, False, f"Scan mein error: {str(e)[:300]}", 0)
        raise


def read_campaign(b: Browser, cfg: BotConfig, st: State, url: str, title: str, data: dict, page: str,
                  active: BotConfig | None = None) -> bool:
    try:
        details = vyro.campaign_details(b, cfg, url)
    except vyro.LoginRequired:
        raise
    except Exception as e:
        log.warning(f"  could not open {title or url}: {e}")
        if st.campaign_known(url):
            st.update_campaign(url, status="failed", error=str(e)[:500])
        return False
    merged = {**data, **details}
    merged["material_links"] = list(dict.fromkeys(data.get("material_links", []) + details.get("material_links", [])))
    if not page and active and active.pages:  # added from the dashboard without choosing a page
        summary = {"url": url, "title": title, "platforms": merged.get("platforms", []),
                   "summary": (merged.get("rules") or "")[:800]}
        r = next(iter(vyro.route_campaigns([summary], active)), None)
        page = r.page if r and active.page(r.page) else ""
        merged["cpm_usd"] = r.cpm_usd if r else None
    ok = details.get("active", True) and merged["material_links"] and page
    new_status = "ready" if ok else "skipped"
    if st.campaign_known(url):
        st.update_campaign(url, data=merged, page=page or "", status=new_status, title=title or details.get("title", ""))
    else:
        st.add_campaign(url, title, merged, page if ok else "", new_status)
    log.info(f"  {'+' if ok else 'skip'} {title or url} -> page '{page}' ({len(merged['material_links'])} links)")
    if ok:
        notify("campaigns", f"🆕 Naya campaign: {title or url}\nPage: {page} · pay: {merged.get('pay_rate') or '?'}")
    return bool(ok)


# ---------------------------------------------------------------- 2. clips

def campaign_settings(cfg: BotConfig, page: Page, data: dict) -> Campaign:
    c = Campaign(**cfg.clip_defaults)
    c.campaign_name = data.get("title", "")
    c.rules = data.get("rules", "")
    c.language = page.language
    c.clips_per_video = page.clips_per_video
    if data.get("min_seconds"):
        c.min_seconds = int(data["min_seconds"])
    if data.get("max_seconds"):
        c.max_seconds = min(int(data["max_seconds"]), 90)
    c.description_suffix = data.get("required_caption", "") or ""
    c.upload = False
    return c


def make_clips(cfg: BotConfig, st: State) -> None:
    """Process one ready campaign per cycle so posting keeps flowing."""
    ready = [r for r in st.campaigns("ready") if (cfg.page(r["page"]) and cfg.page(r["page"]).enabled)]
    if not ready:
        return
    row = ready[0]
    data, page = json.loads(row["data"]), cfg.page(row["page"])
    c = campaign_settings(cfg, page, data)
    log.info(f"Making clips for '{row['title']}' (page {page.name})")
    links = [u for u in data.get("material_links", []) if not st.material_done(u, row["url"])]
    for link in links[: cfg.vyro.max_materials_per_campaign]:
        status(st, f"Clips bana raha hai: {row['title'][:60]}")
        try:
            source = link
            host = (urlparse(link).hostname or "").lower()
            if any(host == d or host.endswith("." + d) for d in cfg.vyro.allowed_domains):
                # file hosted on Vyro itself: download with the logged-in session
                dest = Path(c.download_dir) / "vyro" / (Path(urlparse(link).path).name or "material.mp4")
                with browser(cfg) as b:
                    source = str(b.download(link, dest))
            clips = pipeline.make_clips(source, c, OUT / page.name)
            for meta in clips:
                st.add_clip(row["url"], page.name, meta)
            st.mark_material(link, row["url"], "done")
            log.info(f"  {len(clips)} clips from {link}")
        except Exception as e:
            st.mark_material(link, row["url"], "failed", str(e)[:500])
            log.warning(f"  material failed {link}: {e}")
    remaining = [u for u in data.get("material_links", []) if not st.material_done(u, row["url"])]
    if not remaining or len(data.get("material_links", [])) - len(remaining) >= cfg.vyro.max_materials_per_campaign:
        st.update_campaign(row["url"], status="done")


# ---------------------------------------------------------------- 3. post

def next_slot(st: State, page: Page, platform: str) -> tuple[float, int, int]:
    """(epoch seconds when the next post is allowed, posts in last 24h, daily limit)."""
    limit = {"youtube": page.youtube, "instagram": page.instagram, "tiktok": page.tiktok}[platform].max_per_day
    recent = st.posts_since(page.name, platform, 24)
    t = time.time()
    if recent:
        last = datetime.fromisoformat(recent[0]["posted_at"]).timestamp()
        t = max(t, last + page.min_gap_minutes * 60)
    if len(recent) >= limit:
        oldest = datetime.fromisoformat(recent[limit - 1]["posted_at"]).timestamp()
        t = max(t, oldest + 24 * 3600)
    return t, len(recent), limit


def post_due(cfg: BotConfig, st: State) -> None:
    for page in cfg.pages:
        if not page.enabled:
            continue
        for platform in page_platforms(page):
            when, _, _ = next_slot(st, page, platform)
            if when > time.time():
                continue
            clip = pick_clip(st, page.name, platform)
            if clip is None:
                continue
            if not vpn_check(cfg, st):  # VPN dropped in the middle of the round
                return
            meta = json.loads(clip["meta"])
            status(st, f"Post kar raha hai: {page.name} / {platform}")
            log.info(f"Posting to {page.name}/{platform}: {meta['title']}")
            try:
                url, pid = publish(page, platform, meta)
                # private TikTok posts (SELF_ONLY, or no public video link came back) can't earn on Vyro
                private = platform == "tiktok" and (page.tiktok.privacy == "SELF_ONLY" or "/video/" not in url)
                st.record_post(clip["id"], platform, page.name, url, None, pid,
                               "not_needed" if is_manual(clip["campaign_url"]) or private else None)
                log.info(f"  -> {url}")
                notify("posts", f"✅ Post ho gaya ({page.name} · {platform})\n{meta['title']}\n{url}")
            except Exception as e:
                st.record_post(clip["id"], platform, page.name, None, str(e)[:500])
                log.warning(f"  post failed: {e}")
                notify("errors", f"⚠️ Post fail ({page.name} · {platform}): {str(e)[:200]}", dedupe_minutes=60)


def pick_clip(st: State, page: str, platform: str):
    for clip in st.queue(page, platform):
        platforms = st.campaign_data(clip["campaign_url"]).get("platforms", [])
        if platform_allowed(platform, platforms) and Path(clip["path"]).exists():
            return clip
        # not allowed for this platform: mark so we don't pick it again
        st.db.execute("INSERT OR REPLACE INTO posts (clip_id, platform, page, status, error, attempts) "
                      "VALUES (?,?,?, 'failed', 'platform not allowed or file missing', 99)",
                      (clip["id"], platform, page))
        st.db.commit()
    return None


def publish(page: Page, platform: str, meta: dict) -> tuple[str, str]:
    """Returns (public url, platform's own id)."""
    path = Path(meta["path"])
    if platform == "youtube":
        y = page.youtube
        url = uploader.upload_short(path, meta["title"], meta["final_description"], meta["hashtags"],
                                    y.privacy, y.token_file, y.client_secret)
        return url, uploader.video_id(url)
    caption = f"{meta['title']}\n\n{meta['final_description']}"
    if platform == "tiktok":
        t = page.tiktok
        url, pid, _ = tiktok.post_video(path, caption, t.token_file or f"tokens/tiktok_{page.name}.json",
                                        t.privacy, t.username)
        return url, pid
    ig = page.instagram
    return instagram.post_reel(path, caption, ig.user_id, os.getenv(ig.token_env, ""), ig.graph_version)


# ---------------------------------------------------------------- 4. submit

def submit_due(cfg: BotConfig, st: State) -> None:
    todo = [p for p in st.posts_to_submit() if not is_manual(p["campaign_url"])]
    if not todo:
        return
    status(st, f"Vyro pe {len(todo)} links submit kar raha hai")
    log.info(f"Submitting {len(todo)} posts on Vyro...")
    with browser(cfg) as b:
        for p in todo:
            if not vpn_check(cfg, st):
                return
            page = cfg.page(p["page"])
            try:
                ok, notes = vyro.submit_post(b, cfg, p["campaign_url"], p["url"], p["platform"],
                                             page.handles if page else [])
                st.record_submission(p["clip_id"], p["platform"], ok, None if ok else notes[:500])
                if not ok:
                    notify("errors", f"⚠️ Vyro submit fail: {p['url']}\n{notes[:200]}", dedupe_minutes=60)
                log.info(f"  {'OK' if ok else 'FAILED'} {p['url']} {'' if ok else notes[:150]}")
            except vyro.LoginRequired:
                raise
            except Exception as e:
                st.record_submission(p["clip_id"], p["platform"], False, str(e)[:500])
                log.warning(f"  submit error {p['url']}: {e}")


# ---------------------------------------------------------------- 5. analytics

def refresh_stats(cfg: BotConfig, st: State) -> None:
    if time.time() - float(st.get("last_stats", "0")) < STATS_EVERY_HOURS * 3600:
        return
    st.set("last_stats", time.time())
    posts = st.posts_for_stats()
    if not posts:
        return
    status(st, "Views update kar raha hai")
    for page in cfg.pages:
        mine = [p for p in posts if p["page"] == page.name]
        yt = [p for p in mine if p["platform"] == "youtube"]
        if yt and page.youtube:
            try:
                stats = uploader.get_stats([p["platform_id"] for p in yt], page.youtube.token_file,
                                           page.youtube.client_secret)
                for p in yt:
                    if p["platform_id"] in stats:
                        st.record_stats(p["clip_id"], "youtube", *stats[p["platform_id"]])
            except Exception as e:
                log.warning(f"YouTube stats failed for {page.name}: {e}")
        tt = [p for p in mine if p["platform"] == "tiktok" and p["platform_id"] and p["platform_id"].isdigit()]
        if tt and page.tiktok:
            try:
                stats = tiktok.get_stats([p["platform_id"] for p in tt],
                                         page.tiktok.token_file or f"tokens/tiktok_{page.name}.json")
                for p in tt:
                    if p["platform_id"] in stats:
                        st.record_stats(p["clip_id"], "tiktok", *stats[p["platform_id"]])
            except Exception as e:
                log.warning(f"TikTok stats failed for {page.name}: {e}")
        if page.instagram:
            token = os.getenv(page.instagram.token_env, "")
            for p in (p for p in mine if p["platform"] == "instagram"):
                try:
                    st.record_stats(p["clip_id"], "instagram",
                                    *instagram.get_stats(p["platform_id"], token, page.instagram.graph_version))
                except Exception as e:
                    log.warning(f"Instagram stats failed for {p['url']}: {e}")


def sync_earnings(cfg: BotConfig, st: State, force: bool = False) -> None:
    """Read real earnings from Vyro twice a day (or now, when asked from the dashboard)."""
    if not force and st.get("earnings_sync") != "1" and \
            time.time() - float(st.get("last_earnings_sync", "0")) < 12 * 3600:
        return
    if not st.db.execute("SELECT 1 FROM posts WHERE vyro_status='submitted' LIMIT 1").fetchone() and not force \
            and st.get("earnings_sync") != "1":
        return  # nothing submitted yet, nothing to read
    st.set("earnings_sync", "0")
    st.set("last_earnings_sync", time.time())
    status(st, "Vyro se asli kamai padh raha hai")
    with browser(cfg) as b:
        data = vyro.read_earnings(b, cfg)
    matched = st.record_vyro_earnings(data)
    log.info(f"Vyro earnings: balance {data.get('balance_usd')} pending {data.get('pending_usd')} "
             f"total {data.get('total_earned_usd')} · {matched} posts matched")


# ---------------------------------------------------------------- control

LOGIN_HINTS = ("login", "log-in", "signin", "sign-in", "sign_in", "signup", "sign-up", "auth")


def verify_login(cfg: BotConfig, st: State | None = None) -> bool:
    """Open Vyro in the background and check we are not bounced to a sign-in page."""
    st = st or State("bot.db")
    try:
        with Browser(cfg.vyro.profile_dir, cfg.vyro.allowed_domains, headless=not cfg.vyro.allow_extensions,
                     allow_extensions=cfg.vyro.allow_extensions) as b:
            b.page.goto(cfg.vyro.start_url, wait_until="domcontentloaded", timeout=45000)
            b._settle()
            time.sleep(3)  # single-page apps redirect to /login after loading
            url = b.page.url.lower()
            title = (b.page.title() or "")[:80]
            text = (b.page.inner_text("body") or "").lower()[:6000]
            email_box = b.page.locator("input[type=email], input[name*=email]").count() > 0
        on_login_page = any(h in url for h in LOGIN_HINTS) or (
            email_box and any(k in text for k in ("log in", "login", "sign in", "continue with", "enter your email")))
        ok = not on_login_page
    except Exception as e:
        log.warning(f"Login check failed: {e}")
        msg = str(e)
        if "asyncio loop" in msg or "in use" in msg.lower() or "Target page, context or browser has been closed" in msg:
            msg = "Browser abhi busy tha (login window band nahi hui thi). Rare Cash restart karke dobara 'Check karo' dabao."
        st.set("login_check", json.dumps({"ok": None, "at": time.time(), "error": msg[:200]}))
        return False
    st.set("login_check", json.dumps({"ok": ok, "at": time.time(), "url": url[:120], "title": title,
                                      "seen": " ".join(text.split())[:160]}))
    if ok:
        st.set("login_ok_at", time.time())
        st.set("login_required", "0")
    log.info(f"Vyro login check: {'logged in' if ok else 'NOT logged in'} ({url[:80]})")
    return ok


def _google_refused(page) -> bool:
    """True on Google's 'Couldn't sign you in / This browser or app may not be secure' page."""
    try:
        if "accounts.google.com" not in page.url:
            return False
        text = page.inner_text("body", timeout=1000).lower()
        return "couldn" in text and ("not be secure" in text or "sign you in" in text)
    except Exception:
        return False


def normal_browser_login(cfg: BotConfig, st: State, sb: tuple[str, str], target: str) -> None:
    """A plain (not automated) Edge/Chrome window on the bot's profile: Google sign-in works here.
    Finishes when the window is closed or 'Login ho gaya' is pressed in the dashboard."""
    profile = str(Path(browser_agent.profile_path(cfg.vyro.profile_dir)).resolve())
    st.set("login_done", "0")
    st.set("login_window", "normal")
    args = [sb[1], f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--new-window"]
    if os.getenv("RARECASH_PROXY"):  # log in from the same (VPN) country the bot will use
        args.append(f"--proxy-server={os.environ['RARECASH_PROXY']}")
    proc = subprocess.Popen(args + [target])
    started = time.time()
    while proc.poll() is None and st.get("login_done") != "1" and time.time() - started < 30 * 60:
        time.sleep(2)
        st.set("heartbeat", time.time())
    if proc.poll() is None:  # button pressed (or 30 min passed): give the browser time to save, then close
        time.sleep(5)
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    time.sleep(3)  # cookies are written when the window closes
    browser_agent.close_profile_browsers(profile)  # Edge often keeps running in the background
    st.set("login_window", "")


def login(cfg: BotConfig, st: State | None = None, mode: str = "bot", link: str = "") -> bool:
    """Open a browser window on Vyro so you can log in. Closing the window saves the login.

    mode "bot":    the bot's own browser (installed Edge/Chrome when available). Paste the email
                   login link into its address bar if Vyro emails you one.
    mode "normal": a completely normal browser window on the same profile, for sign-ins
                   (Google) that refuse automated browsers. Close it when done.
    link:          open this login link (from Vyro's email) directly in the bot's profile.
    """
    st = st or State("bot.db")
    if vpn_wanted(st) and vpn.tunnel.status()["state"] != "on":
        # the login window would send everything through a VPN that isn't connected: nothing would load
        msg = "VPN ON hai par connect nahi hua, isliye login page load nahi hoga. Pehle VPN connect karo ya VPN OFF karo."
        log.error(msg)
        status(st, msg)
        st.set("login_check", json.dumps({"ok": False, "at": time.time(), "error": msg}))
        return False
    status(st, "Vyro login window khuli hai: login karke window band karo")
    print("Browser mein Vyro pe login karo, phir browser window band kar do.")
    target = link or cfg.vyro.start_url
    sb = browser_agent.system_browser()
    if mode == "normal" and sb:
        normal_browser_login(cfg, st, sb, target)
    else:
        google_blocked = False
        try:
            with Browser(cfg.vyro.profile_dir, cfg.vyro.allowed_domains, headless=False,
                         allow_extensions=cfg.vyro.allow_extensions) as b:
                b.page.goto(target)
                # wait for the window to close; if Google refuses this (automated) browser, switch over
                while b.ctx.pages:
                    if any(_google_refused(pg) for pg in list(b.ctx.pages)):
                        google_blocked = True
                        break
                    st.set("heartbeat", time.time())
                    b.ctx.pages[0].wait_for_timeout(1500)
        except Exception as e:
            if "closed" not in str(e).lower() and "target" not in str(e).lower():
                raise
        if google_blocked and sb:
            log.info("Google ne bot browser mein login roka: normal browser khol raha hoon")
            status(st, "Google ne bot browser roka: normal browser mein login karo")
            normal_browser_login(cfg, st, sb, target)
    status(st, "Vyro login check ho raha hai...")
    ok = verify_login(cfg, st)
    status(st, "Vyro login ho gaya" if ok else "Vyro login nahi hua: dobara try karo")
    return ok


def setup_youtube(cfg: BotConfig, only_page: str | None = None) -> None:
    for page in cfg.pages:
        if page.youtube and page.youtube.enabled and (only_page is None or page.name == only_page):
            print(f"\n== {page.name}: is page ka YouTube channel choose karo")
            uploader._service(Path(page.youtube.token_file), Path(page.youtube.client_secret))


NEEDS_VPN = {"scan", "post_due", "submit_due", "sync_earnings"}


def vpn_wanted(st: State) -> bool:
    return st.get("vpn_on") == "1"


def vpn_check(cfg: BotConfig, st: State) -> bool:
    if vpn_wanted(st) and vpn.tunnel.status()["state"] != "on":
        st.set("vpn", json.dumps({"pass": False, "country_name": "VPN connect nahi", "country": "",
                                  "required": True, "ip": ""}))
        return False
    v = network.vpn_status(cfg.network.allowed_countries, cfg.network.vpn_required or vpn_wanted(st))
    st.set("vpn", json.dumps(v))
    return v["pass"]


def cycle(cfg: BotConfig, st: State) -> None:
    notify.cfg = cfg
    steps = [make_clips, post_due, submit_due, refresh_stats, sync_earnings]
    if (time.time() - float(st.get("last_scan", "0")) >= cfg.vyro.scan_every_hours * 3600
            or st.campaigns("pending") or st.get("scan_now") == "1"):
        steps.insert(0, scan)
        st.set("last_scan", time.time())
        st.set("scan_now", "0")
    vpn_warned = False
    for step in steps:
        if step.__name__ in NEEDS_VPN and not vpn_check(cfg, st):
            v = json.loads(st.get("vpn", "{}"))
            where = v.get("country_name") or "unknown"
            if step.__name__ == "scan":
                scan_status(st, False, f"Scan ruka: VPN guard ({where}). VPN on karo, ya VeePN extension use kar rahe ho "
                                       "to Settings → VPN guard OFF karo.", 0)
            if not vpn_warned:
                log.warning(f"VPN guard: internet {where} se aa raha hai (allowed: {', '.join(cfg.network.allowed_countries)}). "
                            "Vyro/posting ruki hai, sirf clips ban rahe hain.")
                status(st, f"VPN band hai ({where}): Vyro aur posting ruki hai")
                notify("errors", f"🔴 VPN band hai ({where}). Vyro aur posting ruki hai.", dedupe_minutes=30)
                vpn_warned = True
            continue
        try:
            step(cfg, st)
        except vyro.LoginRequired as e:
            # clipping + posting keep running; only Vyro steps wait for a new login
            st.set("login_required", "1")
            log.error(f"{step.__name__}: {e}")
            notify("errors", "🔑 Vyro login expire ho gaya. Dashboard → Settings → Vyro Login.", dedupe_minutes=180)
        except Exception as e:
            log.error(f"{step.__name__} crashed:\n{traceback.format_exc()}")
            notify("errors", f"❌ {step.__name__} mein error: {str(e)[:200]}", dedupe_minutes=60)
    st.set("last_cycle", time.time())
    log.info(f"Status: {st.summary()}")


def today_text(st: State) -> str:
    since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0).isoformat()
    q = lambda sql: st.db.execute(sql, (since,)).fetchone()[0]
    clips = q("SELECT COUNT(*) FROM clips WHERE created_at>=?")
    posts = q("SELECT COUNT(*) FROM posts WHERE status='posted' AND posted_at>=?")
    subs = q("SELECT COUNT(*) FROM posts WHERE vyro_status='submitted' AND posted_at>=?")
    views = st.db.execute("SELECT COALESCE(SUM(views),0) FROM posts").fetchone()[0]
    return (f"📊 Aaj ka hisaab\nClips bane: {clips}\nPosts: {posts}\nVyro submitted: {subs}\n"
            f"Total views (sab posts): {views:,}")


def telegram_handlers() -> dict:
    def vpn_on(st):
        name = st.get("vpn_config", "") or next((c["name"] for c in vpn.list_configs()), "")
        if not name:
            return "Koi VPN server add nahi hai (Settings → VPN)"
        st.set("vpn_config", name)
        st.set("vpn_on", "1")
        threading.Thread(target=lambda: vpn.tunnel.watchdog(True, name), daemon=True).start()
        return f"VPN connect ho raha hai: {name}"

    def vpn_off(st):
        st.set("vpn_on", "0")
        vpn.tunnel.stop()
        return "VPN OFF"

    def status_cmd(st):
        t = vpn.tunnel.status()
        return (f"Bot: {'ON' if st.get('enabled', '1') == '1' else 'OFF'}\n{st.get('status', '')}\n"
                f"VPN: {t['state']} {t['country']}\n{st.summary()}")

    return {
        "start": lambda st: telegram.HELP, "help": lambda st: telegram.HELP, "status": status_cmd,
        "on": lambda st: (st.set("enabled", "1"), "Bot ON ✅")[1],
        "off": lambda st: (st.set("enabled", "0"), "Bot OFF ⏸ (abhi wala kaam khatam karke rukega)")[1],
        "run": lambda st: (st.set("run_now", "1"), "Ek round abhi chal raha hai ▶")[1],
        "scan": lambda st: (st.set("scan_now", "1"), "Vyro scan shuru 🔎")[1],
        "vpn_on": vpn_on, "vpn_off": vpn_off, "today": today_text,
    }


def run_forever(stop: threading.Event | None = None, once: bool = False) -> None:
    """Main loop. Reads on/off, run-now and login requests from the dashboard via the DB."""
    setup_logging()
    stop = stop or threading.Event()
    st = State("bot.db")
    log.info("Rare Cash bot engine started")
    if not once:
        def cfg_now():
            try:
                return BotConfig.load(CONFIG)
            except Exception:
                return BotConfig()
        threading.Thread(target=telegram.command_loop, args=(stop, cfg_now, lambda: State("bot.db"), telegram_handlers()),
                         daemon=True, name="rarecash-telegram").start()
    last_vpn = 0.0
    while not stop.is_set():
        if time.time() - last_vpn > 20:  # keep the built-in VPN up while it's switched ON
            vpn.tunnel.watchdog(vpn_wanted(st), st.get("vpn_config", ""))
            last_vpn = time.time()
        try:
            cfg = BotConfig.load(CONFIG)
        except Exception as e:
            status(st, f"bot.yaml mein galti hai: {e}")
            stop.wait(30)
            continue

        if st.get("login_request") == "1":
            st.set("login_request", "0")
            try:
                login(cfg, st, st.get("login_mode", "bot") or "bot", st.get("login_link", "") or "")
            except Exception as e:
                log.error(f"Login failed: {e}")
            finally:
                st.set("login_link", "")
        if st.get("login_verify") == "1":
            st.set("login_verify", "0")
            verify_login(cfg, st)

        notify.cfg = cfg
        day = datetime.now().strftime("%Y-%m-%d")
        if datetime.now().hour >= cfg.telegram.summary_hour and st.get("summary_day") != day:
            st.set("summary_day", day)
            notify("summary", today_text(st))

        if st.get("earnings_sync") == "1" and st.get("enabled", "1") != "1":
            try:  # asked from the dashboard while the bot is OFF: do just this
                if vpn_check(cfg, st):
                    sync_earnings(cfg, st, force=True)
            except Exception as e:
                log.error(f"Earnings sync failed: {e}")
                st.set("earnings_sync", "0")

        if st.get("scan_now") == "1" and st.get("enabled", "1") != "1" and st.get("run_now") != "1":
            st.set("scan_now", "0")  # asked from the dashboard while the bot is OFF: only list campaigns
            try:
                if vpn_check(cfg, st):
                    scan(cfg, st)
                    st.set("last_scan", time.time())
                else:
                    v = json.loads(st.get("vpn", "{}"))
                    scan_status(st, False, f"Scan ruka: VPN guard ({v.get('country_name') or 'unknown'}). VPN on karo, "
                                           "ya VeePN extension use kar rahe ho to Settings → VPN guard OFF karo.", 0)
            except vyro.LoginRequired as e:
                st.set("login_required", "1")
                log.error(f"scan: {e}")
            except Exception:
                log.error(f"Scan failed:\n{traceback.format_exc()}")

        if st.get("enabled", "1") == "1" or st.get("run_now") == "1" or once:
            st.set("run_now", "0")
            try:
                cycle(cfg, st)
            except Exception:
                log.error(f"Cycle crashed:\n{traceback.format_exc()}")
            if once:
                return
            wake = time.time() + cfg.loop_minutes * 60
            status(st, f"Aaram: agla round {datetime.fromtimestamp(wake).strftime('%H:%M')} pe")
        else:
            wake = time.time() + 5
            status(st, "Bot OFF hai")

        while time.time() < wake and not stop.is_set():
            if st.get("run_now") == "1" or st.get("login_request") == "1" or st.get("login_verify") == "1" \
                    or st.get("earnings_sync") == "1" or st.get("scan_now") == "1":
                break
            if st.get("enabled", "1") == "0" and not st.get("status", "").startswith("Bot OFF"):
                status(st, "Bot OFF hai")
            st.set("heartbeat", time.time())
            stop.wait(2)


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--setup-youtube", action="store_true")
    ap.add_argument("--once", action="store_true", help="run one cycle and exit")
    args = ap.parse_args()

    cfg = BotConfig.load(CONFIG)
    if args.login:
        login(cfg)
        return 0
    if args.setup_youtube:
        setup_youtube(cfg)
        return 0
    run_forever(once=args.once)
    return 0


if __name__ == "__main__":
    sys.exit(main())
