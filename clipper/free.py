"""Free mode: everything the bot needs, without an AI API key.

Used automatically when no ANTHROPIC_API_KEY is set. Clip picking uses transcript scoring; Vyro pages are read
and filled directly. Less smart than the AI path, but costs nothing.
"""
from __future__ import annotations

import os
import re
import time

KEY_ENV = "ANTHROPIC_API_KEY"


def ai_on() -> bool:
    return bool(os.environ.get(KEY_ENV, "").strip())


# =============================================================== clip picking from a transcript

HOOK_WORDS = {
    # English
    "never", "nobody", "secret", "crazy", "insane", "million", "billion", "why", "how", "truth", "biggest",
    "worst", "best", "actually", "wait", "what", "stop", "mistake", "wrong", "real", "honestly", "imagine",
    "shocking", "lie", "lied", "money", "rich", "broke", "fired", "quit", "died", "dead", "love", "hate",
    "afraid", "scared", "first", "last", "only", "everyone", "nothing", "everything", "problem", "story",
    "happened", "swear", "literally", "unbelievable", "rule", "trick", "hack", "free",
    # Hindi / Hinglish
    "kya", "kyun", "kaise", "sach", "paisa", "paise", "crore", "lakh", "kabhi", "galti", "asli", "dhoka",
}
FUNNY = re.compile(r"\[(laugh|laughter|laughs|applause|cheering)\]|\b(haha+|lol|lmao|bro+|dude|omg)\b", re.I)
FILLER_START = re.compile(r"^\s*(welcome|hey guys|what's up|today we|in this video|subscribe|before we|"
                          r"this episode|sponsored|thanks to)", re.I)
SENT_END = (".", "!", "?", "।", "…")


def _seg_score(text: str) -> float:
    words = re.findall(r"[\w']+", text.lower())
    if not words:
        return 0.0
    s = sum(1.0 for w in words if w in HOOK_WORDS)
    s += 1.5 * text.count("?") + 1.2 * text.count("!")
    s += 1.0 * len(re.findall(r"\$?\d[\d,.]*\s*(%|k|m|million|billion|crore|lakh)?", text, re.I))
    s += 2.0 * len(FUNNY.findall(text))
    s += 0.5 * sum(1 for w in words if w in ("you", "your", "tum", "aap"))
    return s


def pick_clips(segments: list[dict], video_title: str, campaign) -> list:
    """Same output as selector.pick_clips (ClipIdea list, best first), from transcript scoring."""
    from .selector import ClipIdea

    segs = [s for s in segments if (s.get("text") or "").strip()]
    if not segs:
        return []
    lo, hi = float(campaign.min_seconds), float(campaign.max_seconds)
    target = min(hi, max(lo, (lo + hi) / 2))
    cands = []
    for i, first in enumerate(segs):
        if FILLER_START.match(first["text"]) or first["start"] < 5 and i == 0 and len(segs) > 20:
            continue
        text, score = "", 0.0
        for j in range(i, len(segs)):
            seg = segs[j]
            dur = seg["end"] - first["start"]
            if dur > hi:
                break
            text += " " + seg["text"].strip()
            score += _seg_score(seg["text"])
            if dur >= lo and seg["text"].strip().endswith(SENT_END):
                words = len(text.split())
                pace = words / max(dur, 1)  # people talking fast and continuously = energy
                hook = _seg_score(first["text"]) * 2.0 + (2.0 if "?" in first["text"] else 0)
                total = (score / max(dur, 1)) * 30 + hook + min(pace, 4) - abs(dur - target) / 15
                cands.append((total, first["start"], seg["end"], first["text"].strip(), text.strip()))
    if not cands:  # no sentence punctuation in the transcript: fall back to fixed windows
        t = segs[0]["start"]
        while t + lo <= segs[-1]["end"]:
            win = [s for s in segs if s["start"] >= t and s["end"] <= t + target]
            if win:
                txt = " ".join(s["text"].strip() for s in win)
                cands.append((sum(_seg_score(s["text"]) for s in win), win[0]["start"], win[-1]["end"],
                              win[0]["text"].strip(), txt))
            t += target / 2

    cands.sort(key=lambda c: -c[0])
    picked = []
    for c in cands:
        if all(c[2] <= p[1] or c[1] >= p[2] for p in picked):
            picked.append(c)
        if len(picked) >= campaign.clips_per_video:
            break
    best = picked[0][0] if picked else 1
    tags = _hashtags(video_title, campaign)
    out = []
    for score, start, end, hook, text in picked:
        title = _title(hook, text, video_title)
        out.append(ClipIdea(start=start, end=end, title=title, description=f"{title}\n\n{video_title}".strip(),
                            hashtags=tags, hook=hook[:120], virality_score=max(1, min(10, round(10 * score / best))),
                            reason="free mode: strong hook words, questions, numbers and fast talking"))
    return out


def _title(hook: str, text: str, video_title: str) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text) if len(s.strip()) > 12]
    pick = max(sentences[:4], key=_seg_score) if sentences else hook
    pick = re.sub(r"\s+", " ", pick).strip(" .,")
    if len(pick) > 68:
        pick = pick[:65].rsplit(" ", 1)[0] + "..."
    return pick or (video_title or "Wait for it")[:68]


def _hashtags(video_title: str, campaign) -> list[str]:
    base = ["shorts", "viral", "fyp"]
    name = "" if campaign.campaign_name in ("default", "") else campaign.campaign_name
    words = re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", f"{name} {video_title}")
    seen, tags = set(), []
    for w in [*words[:4], *base]:
        k = w.lower()
        if k not in seen:
            seen.add(k)
            tags.append(k)
    return tags[:6]


# =============================================================== Vyro pages

MATERIAL_HOSTS = re.compile(r"(drive\.google|docs\.google|youtube\.com|youtu\.be|dropbox\.com|mega\.nz|vimeo\.com|"
                            r"twitch\.tv|kick\.com|streamable\.com|wetransfer|we\.tl|box\.com|onedrive|1drv\.ms|"
                            r"frame\.io|instagram\.com|tiktok\.com|x\.com|twitter\.com|rumble\.com|spotify\.com)", re.I)
PLATFORMS = {"youtube": r"youtube|shorts", "instagram": r"instagram|reels?", "tiktok": r"tik\s*tok", "x": r"\bx\.com|twitter"}

PANEL_JS = r"""
() => { const vis = e => e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
        const d = [...document.querySelectorAll('[role=dialog], dialog[open], [aria-modal=true]')].filter(vis).pop();
        const root = d || document.querySelector('main') || document.body;
        return {text: (root.innerText || '').slice(0, 12000),
                links: [...root.querySelectorAll('a[href]')].map(a => a.href)}; }
"""


def _panel(b) -> tuple[str, list[str]]:
    d = b.page.evaluate(PANEL_JS)
    return d["text"], d["links"]


def _click_text(b, pattern: str, timeout: int = 4000) -> bool:
    """Click the first visible button/link whose label matches. Never anything about money or the account."""
    from .browser_agent import BLOCKED_CLICK
    rx = re.compile(pattern, re.I)
    for role in ("button", "link"):
        loc = b.page.get_by_role(role, name=rx)
        for k in range(min(loc.count(), 5)):
            el = loc.nth(k)
            try:
                if not el.is_visible():
                    continue
                label = (el.inner_text(timeout=1000) or "").strip()
                if BLOCKED_CLICK.search(label):
                    continue
                el.click(timeout=timeout)
                time.sleep(1.5)
                return True
            except Exception:
                continue
    return False


def _check_login(b) -> None:
    from .vyro import LoginRequired
    url = b.page.url.lower()
    if any(h in url for h in ("login", "sign-in", "signin", "signup", "sign-up")):
        raise LoginRequired("Vyro login expired. Run: python bot.py --login")


def _seconds(text: str) -> tuple[int | None, int | None]:
    t = text.lower()
    rng = re.search(r"(\d{1,3})\s*(?:-|–|to)\s*(\d{1,3})\s*(?:s\b|sec|second)", t)
    if rng:
        return int(rng.group(1)), int(rng.group(2))
    lo = re.search(r"(?:at least|minimum|min\.?)\s*(\d{1,3})\s*(?:s\b|sec|second)", t)
    hi = re.search(r"(?:at most|maximum|max\.?|under|up to|no longer than)\s*(\d{1,3})\s*(?:s\b|sec|second)", t)
    mins = re.search(r"(?:at most|maximum|max\.?|under|up to)\s*(\d)\s*(?:min|minute)", t)
    return (int(lo.group(1)) if lo else None,
            int(hi.group(1)) if hi else (int(mins.group(1)) * 60 if mins else None))


def campaign_details(b, cfg, url: str) -> dict:
    b.goto(url)
    time.sleep(3)
    _check_login(b)
    text, _ = _panel(b)
    low = text.lower()
    joined = bool(re.search(r"\b(joined|leave campaign|submit (a )?(post|clip|link)|add submission|my submissions)\b", low))
    if not joined and _click_text(b, r"^\s*(join( campaign)?|participate|accept|apply|get started)\s*$"):
        _click_text(b, r"^\s*(i agree|agree|accept|confirm|continue|join)\s*$", 3000)  # terms box, if any
        time.sleep(1.5)
        text, _ = _panel(b)
        low = text.lower()
        joined = True
    # open the usual tabs so their text and links are included
    for tab in ("rules", "requirements", "assets", "content", "resources", "details"):
        _click_text(b, rf"^\s*{tab}\s*$", 2000)
    text, links = _panel(b)
    low = text.lower()
    materials = []
    for h in links:
        if h.startswith("http") and MATERIAL_HOSTS.search(h) and h not in materials:
            materials.append(h)
    for h in re.findall(r"https?://[^\s)\"'<>]+", text):  # links pasted as plain text
        if MATERIAL_HOSTS.search(h) and h not in materials:
            materials.append(h)
    tags = []
    for tok in re.findall(r"(?<![\w@])[#@][A-Za-z0-9_.]{2,30}", text):
        if tok not in tags:
            tags.append(tok)
    plats = [k for k, rx in PLATFORMS.items() if re.search(rx, low)]
    mn, mx = _seconds(text)
    inactive = re.search(r"\b(campaign (has )?ended|ended|paused|budget (is )?(exhausted|reached|spent)|"
                         r"locked for (new )?(posts|submissions)|no longer accepting)\b", low)
    return {"joined": joined, "active": not inactive, "rules": text[:6000], "required_caption": " ".join(tags[:10]),
            "platforms": plats, "min_seconds": mn, "max_seconds": mx, "material_links": materials[:20]}


def submit_post(b, cfg, campaign_url: str, post_url: str, platform: str, handles: list[str]) -> tuple[bool, str]:
    b.goto(campaign_url)
    time.sleep(3)
    _check_login(b)
    text, _ = _panel(b)
    if post_url in text:
        return True, "already submitted"
    if not _click_text(b, r"^\s*(\+\s*)?(submit( a)?( post| clip| link| video)?|add (a )?(post|clip|submission|link)|"
                          r"new submission|upload( link)?)\s*$"):
        return False, "free mode: Submit button nahi mila (campaign page pe khud submit karo)"
    box = None
    for sel in ('[role=dialog] input[type=url]', 'input[type=url]',
                '[role=dialog] input[placeholder*="http" i]', 'input[placeholder*="link" i]',
                'input[placeholder*="url" i]', 'input[name*="url" i]', 'input[name*="link" i]',
                '[role=dialog] input[type=text]', '[role=dialog] textarea'):
        loc = b.page.locator(sel)
        box = next((loc.nth(k) for k in range(min(loc.count(), 5)) if loc.nth(k).is_visible()), None)
        if box is not None:
            break
    if box is None:
        return False, "free mode: link daalne ka box nahi mila"
    box.fill(post_url)
    try:  # platform picker, if there is one
        sel = b.page.locator("[role=dialog] select, select").first
        if sel.count() and sel.is_visible():
            opts = sel.locator("option").all_inner_texts()
            want = next((o for o in opts if platform.lower()[:5] in o.lower()), None)
            if want:
                sel.select_option(label=want)
    except Exception:
        pass
    clicked = box.evaluate(r"""(box) => {
        const ok = /^\s*(submit|confirm|send|add|save|done)( (post|clip|link|submission))?\s*$/i;
        const bad = /withdraw|cash ?out|payout|delete|remove|logout|cancel/i;
        for (let r = box.parentElement; r && r !== document.body; r = r.parentElement) {
          const btns = [...r.querySelectorAll('button, [role=button], input[type=submit]')]
            .filter(x => x.getClientRects().length && !bad.test(x.innerText || x.value || ''));
          const hit = btns.filter(x => ok.test(x.innerText || x.value || '')).pop();
          if (hit) { hit.click(); return true; }
        }
        return false; }""")
    if not clicked:
        box.press("Enter")
    time.sleep(2)
    time.sleep(2)
    text, _ = _panel(b)
    low = text.lower()
    if re.search(r"(error|invalid|failed|not allowed|already been submitted by)", low) and post_url not in text:
        return False, f"free mode: Vyro ne mana kiya: {text[:200]}"
    if post_url in text or re.search(r"(submitted|success|under review|pending review|received)", low):
        return True, "submitted (free mode)"
    return True, "submit dabaya, confirmation text nahi dikha (free mode)"


_AMT = r"\$\s?([\d,]+(?:\.\d+)?)"


def _amount_after(text: str, labels: str) -> float | None:
    m = re.search(rf"(?:{labels})[^\n$]{{0,40}}\n?\s*{_AMT}", text, re.I) or \
        re.search(rf"{_AMT}\s*\n?\s*(?:{labels})", text, re.I)
    return float(m.group(1).replace(",", "")) if m else None


ROWS_JS = r"""
() => { const POST = /youtube\.com|youtu\.be|instagram\.com|tiktok\.com|x\.com|twitter\.com/i;
  const links = [...document.querySelectorAll('a[href]')].filter(a => POST.test(a.href));
  const n = el => links.filter(l => el.contains(l)).length;
  return links.map(a => { let r = a.closest('tr, li, [role=row]');
    if (!r) { r = a; while (r.parentElement && r.parentElement !== document.body && n(r.parentElement) === 1) r = r.parentElement; }
    return {href: a.href, text: (r.innerText || '').replace(/\t/g, '\n').slice(0, 400)}; }); }
"""


def _num(v: str) -> int:
    m = re.match(r"([\d,.]+)\s*([km])?", v.strip(), re.I)
    if not m:
        return 0
    n = float(m.group(1).replace(",", ""))
    return int(n * {"k": 1_000, "m": 1_000_000}.get((m.group(2) or "").lower(), 1))


def read_earnings(b, cfg) -> dict:
    from urllib.parse import urljoin
    texts, subs = [], {}
    for path in ("/earnings", "/wallet", "/dashboard", "/submissions", "/my-submissions"):
        try:
            b.goto(urljoin(cfg.vyro.start_url, path))
            time.sleep(2.5)
            _check_login(b)
            texts.append(b.page.inner_text("body") or "")
            for r in b.page.evaluate(ROWS_JS):
                t = r["text"]
                v = re.search(r"([\d,.]+\s*[km]?)\s*views", t, re.I)
                e = re.search(_AMT, t)
                st = re.search(r"\b(approved|pending|rejected|paid|in review|under review)\b", t, re.I)
                subs[r["href"]] = {"post_url": r["href"], "campaign": t.strip().split("\n")[0][:80],
                                   "views": _num(v.group(1)) if v else None,
                                   "earned_usd": float(e.group(1).replace(",", "")) if e else None,
                                   "status": st.group(1).lower() if st else ""}
        except Exception as ex:
            from .vyro import LoginRequired
            if isinstance(ex, LoginRequired):
                raise
    all_text = "\n".join(texts)
    return {"balance_usd": _amount_after(all_text, "available|balance|withdrawable"),
            "pending_usd": _amount_after(all_text, "pending|in review"),
            "total_earned_usd": _amount_after(all_text, "total earned|lifetime|all[- ]time|total earnings|earned"),
            "submissions": list(subs.values())[:60]}


# =============================================================== campaign -> page

NICHE_WORDS = {
    "podcast": "podcast interview episode show talk host guest conversation clips",
    "gaming": "game gaming gamer stream streamer twitch kick fortnite minecraft gta valorant cod roblox esports",
    "comedy": "comedy funny prank skit standup stand-up meme humor humour laugh jokes",
    "finance": "finance money crypto invest investing stock stocks trading business entrepreneur wealth rich",
    "fitness": "fitness gym workout health diet bodybuilding",
    "music": "music song artist rapper album concert",
    "sports": "sports football soccer nba basketball ufc boxing cricket",
}


def route_campaigns(campaigns: list[dict], cfg) -> list:
    from .vyro import Route
    out = []
    for c in campaigns:
        hay = f"{c.get('title', '')} {c.get('summary', '')} {c.get('brand', '')}".lower()
        best, best_score = None, 0
        for p in cfg.pages:
            words = set(re.findall(r"[a-z]{3,}", f"{p.name} {p.niche}".lower()))
            for key, extra in NICHE_WORDS.items():
                if key in words:
                    words |= set(extra.split())
            score = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", hay))
            if score > best_score:
                best, best_score = p, score
        cpm = c.get("cpm_usd")
        if cpm is None:
            m = re.search(r"\$\s?([\d.,]+)\s*(k)?\s*(?:per|/)\s*1\s*m", c.get("pay_rate", ""), re.I)
            if m:
                cpm = float(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1) / 1000
            else:
                m = re.search(r"\$\s?([\d.]+)\s*(?:per|/)\s*1\s*k", c.get("pay_rate", ""), re.I)
                cpm = float(m.group(1)) if m else None
        out.append(Route(url=c["url"], page=best.name if best else "none", cpm_usd=cpm,
                         reason=f"free mode: niche words match ({best_score})" if best else "free mode: niche match nahi"))
    return out
