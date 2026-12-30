"""Tur tugagach — liga turnir jadvali (rasm). Faqat ichki chempionatlar.

Tur tugagan deb hisoblanadi: oxirgi 30 soat ichida o'yinlar tugagan, hozir o'yin ketmayapti va
keyingi 40 soat ichida shu ligada o'yin yo'q. Har tur uchun bir marta, bir ishga tushishda bitta liga.
"""
import html
import os
import time
import requests
from datetime import timedelta

from PIL import Image, ImageDraw

from post_results import (LEAGUES, LEAGUE_STYLE, TASHKENT, MONTHS, DAYS, F, W, get_events, get_logo, fit_text,
                          channel_info, league_title, send_photo, paste_logo, TEST_MODE)

# O'zbekiston terma jamoasi ishtirok etadigan guruh bosqichi turnirlari — o'yindan keyin O'zbekiston guruhi jadvali
GROUP_LEAGUES = ["fifa.world.u17", "fifa.world.u20", "fifa.world"]
GROUP_AFTER_HOURS = 30
# Jadval qaysi kuni (0=dushanba … 6=yakshanba) va soat nechadan keyin chiqadi — faqat tur tugagach.
TABLE_SCHEDULE = {"uefa.champions": {3}, "uefa.europa": {4}, "uefa.europa.conf": {4},
                  "eng.1": {0}, "esp.1": {0}, "ita.1": {0}, "ger.1": {0}, "fra.1": {0}}
TABLE_FROM_HOUR = 9
TABLE_SCHEDULE["uzb.1"] = {0}   # O'zbekiston Superligasi — ESPN'da yo'q, Sofascore'dan olinadi
TABLE_LEAGUES = list(TABLE_SCHEDULE)
TITLES = dict(LEAGUES)
TITLES["uzb.1"] = "O'ZBEKISTON — SUPERLIGA"
_league_title = league_title


def league_title(label):
    return _league_title(label).replace("O'Z", "O'z")
SOFA = "https://api.sofascore.com/api/v1"
SOFA_UZB = 772
SOFA_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/124.0 Safari/537.36", "Accept": "application/json",
                "Referer": "https://www.sofascore.com/"}


def table_hash(code, rows):
    import hashlib
    raw = "|".join(f"{r['rank']}:{r['pts']}:{r['p']}" for r in rows)
    return f"tablehash-{code}-" + hashlib.md5(raw.encode()).hexdigest()[:10]
STANDINGS = "https://site.api.espn.com/apis/v2/sports/soccer/{code}/standings"
AFTER_HOURS, BEFORE_HOURS = 30, 40


PARTIAL_AFTER_HOURS = 72   # oraliq jadval uchun: oxirgi 72 soatda tugagan o'yin bo'lsa kifoya
PARTIAL_BEFORE_HOURS = 18  # oraliq jadvaldan keyingi yakuniy jadval: keyingi o'yin 18 soatdan keyin bo'lsa tur tugagan


def scan_round(code, now):
    """(oxirgi 30 soatda tugagan o'yin vaqti, oxirgi 72 soatdagi tugagan o'yin bor-yo'qligi,
    hozir o'yin ketayaptimi, eng yaqin kelgusi o'yingacha soat)."""
    from datetime import datetime
    last_done, any_done, live, next_hrs = None, False, False, None
    for off in (-3, -2, -1, 0, 1, 2):
        d = (now + timedelta(days=off)).strftime("%Y-%m-%d")
        for ev in get_events(code, d):
            try:
                st = ev["competitions"][0]["status"]["type"].get("state")
                dt = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(TASHKENT)
            except Exception:
                continue
            hrs = (dt - now).total_seconds() / 3600
            if st == "in" or (st == "pre" and -3 < hrs < 0):
                live = True
            elif st == "pre" and hrs >= 0:
                if next_hrs is None or hrs < next_hrs:
                    next_hrs = hrs
            elif st == "post":
                if -PARTIAL_AFTER_HOURS <= hrs <= 0:
                    any_done = True
                if -AFTER_HOURS <= hrs <= 0 and (last_done is None or dt > last_done):
                    last_done = dt
    return last_done, any_done, live, next_hrs


def round_key(code, now):
    """Tur yakunlangan bo'lsa — noyob kalit, aks holda None."""
    last_done, _, live, next_hrs = scan_round(code, now)
    if live or last_done is None or (next_hrs is not None and next_hrs <= BEFORE_HOURS):
        return None
    return f"table-{code}-{last_done.strftime('%Y%m%d')}"


def fetch_table_sofa(tid=SOFA_UZB):
    """Sofascore'dan jadval (O'zbekiston Superligasi). Xato bo'lsa — bo'sh ro'yxat."""
    try:
        r = requests.get(f"{SOFA}/unique-tournament/{tid}/seasons", headers=SOFA_HEADERS, timeout=30)
        r.raise_for_status()
        season = r.json()["seasons"][0]["id"]
        r = requests.get(f"{SOFA}/unique-tournament/{tid}/season/{season}/standings/total",
                         headers=SOFA_HEADERS, timeout=30)
        r.raise_for_status()
        data = r.json()["standings"][0]["rows"]
    except Exception as e:
        print("SOFASCORE ERROR", tid, e)
        return []
    rows = []
    for e in data:
        try:
            tm = e["team"]
            rows.append({"rank": int(e["position"]), "name": tm.get("name", "?"),
                         "logo": f"https://api.sofascore.app/api/v1/team/{tm['id']}/image",
                         "p": int(e["matches"]), "w": int(e["wins"]), "d": int(e["draws"]), "l": int(e["losses"]),
                         "gd": int(e["scoresFor"]) - int(e["scoresAgainst"]), "pts": int(e["points"]),
                         "color": None, "zone": ""})
        except (KeyError, TypeError, ValueError):
            continue
    rows.sort(key=lambda r: r["rank"] or 99)
    return rows


def fetch_table(code, team=None):
    """Liga jadvali. team berilsa — shu jamoa turgan guruh jadvali (guruh nomi bilan birga qaytadi)."""
    if code == "uzb.1":
        return fetch_table_sofa()
    group = ""
    try:
        r = requests.get(STANDINGS.format(code=code), timeout=30)
        r.raise_for_status()
        children = r.json()["children"]
        child = max(children, key=lambda c: len(c.get("standings", {}).get("entries", [])))  # eng ko'p jamoali jadval (ЛЧ da bir nechta bo'lim bor)
        if team:
            child = next(c for c in children
                         if any(team in (en.get("team", {}).get("displayName", "") or "").lower()
                                for en in c["standings"]["entries"]))
            group = child.get("name", "")
        entries = child["standings"]["entries"]
    except Exception as e:
        print("STANDINGS ERROR", code, e)
        return ([], "") if team else []
    rows = []
    for e in entries:
        st = {s["name"]: s.get("value") for s in e.get("stats", [])}
        tm = e.get("team", {})
        logos = tm.get("logos") or [{}]
        note = e.get("note") or {}
        try:
            rows.append({"rank": int(st.get("rank") or 0), "name": tm.get("displayName", "?"),
                         "logo": logos[0].get("href"), "p": int(st.get("gamesPlayed") or 0),
                         "w": int(st.get("wins") or 0), "d": int(st.get("ties") or 0), "l": int(st.get("losses") or 0),
                         "gd": int(st.get("pointDifferential") or 0), "pts": int(st.get("points") or 0),
                         "gf": int(st.get("pointsFor") or 0), "ga": int(st.get("pointsAgainst") or 0),
                         "color": note.get("color"), "zone": note.get("description", "")})
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda r: (r["rank"] or 99, -r["pts"]))
    return (rows, group) if team else rows


ZONES = {"champions league": "Chempionlar Ligasi", "europa league": "Yevropa Ligasi",
         "conference league": "Konferensiyalar Ligasi", "relegation": "Pastki ligaga tushish",
         "europa conference league": "Konferensiyalar Ligasi", "relegation playoff": "Tushish pley-offi",
         "champions league qualifying": "Chempionlar Ligasi saralash", "promotion": "Yuqori ligaga chiqish"}


def zone_uz(z):
    return ZONES.get((z or "").strip().lower(), z)


def _hex(c, default=None):
    try:
        c = c.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def make_table_image(code, rows, now, title_text=None, sub_text="TURNIR JADVALI"):
    top, step, foot_h = 330, 62, 190
    legend = []
    for r in rows:
        if r["color"] and r["zone"] and r["zone"] not in [z for _, z in legend]:
            legend.append((_hex(r["color"]), r["zone"]))
    leg_h = 44 * len(legend) + (20 if legend else 0)
    height = top + 50 + len(rows) * step + leg_h + foot_h
    dark, accent = LEAGUE_STYLE.get(code, ((10, 40, 70), (75, 150, 220)))
    img = Image.new("RGBA", (W, height), dark + (255,))
    d = ImageDraw.Draw(img, "RGBA")
    for yy in range(height):
        k = yy / max(1, height - 1)
        d.line((0, yy, W, yy), fill=(int(dark[0] * (1 - 0.55 * k)), int(dark[1] * (1 - 0.55 * k)),
                                      int(dark[2] * (1 - 0.55 * k)), 255))
    if not paste_logo(img, 105, 92, 104):
        d.ellipse((55, 42, 155, 142), fill=(10, 72, 112, 130), outline=(70, 185, 240, 230), width=3)
        d.text((82, 59), "F", font=F(50, True), fill=(255, 255, 255, 255))
    d.text((185, 55), "FUTBOL OLAMI", font=F(48, True), fill=(245, 250, 255, 255))
    d.text((188, 112), "Futbol haqida hammasi!", font=F(26), fill=(150, 215, 250, 255))

    title, tf = fit_text(d, title_text or league_title(TITLES[code]), W - 110, 40, 26)
    d.text((55, 190), title, font=tf, fill=(255, 255, 255, 255))
    d.text((55, 250), sub_text, font=F(34, True), fill=accent + (255,))
    d.text((W - 55, 262), f"{now.strftime('%d.%m.%Y')} · {DAYS[now.weekday()]}", font=F(24),
           fill=(200, 225, 240, 255), anchor="rm")

    # ustunlar
    cols = [("O'", 640), ("G'", 710), ("D", 775), ("M", 840), ("+/-", 925), ("OCH", 1020)]
    hy = top + 20
    d.text((60, hy), "#", font=F(24, True), fill=(190, 215, 235, 255), anchor="lm")
    d.text((190, hy), "JAMOA", font=F(24, True), fill=(190, 215, 235, 255), anchor="lm")
    for name, x in cols:
        d.text((x, hy), name, font=F(24, True), fill=(190, 215, 235, 255), anchor="mm")
    y = top + 50
    for i, r in enumerate(rows):
        if i % 2 == 0:
            d.rounded_rectangle((40, y, W - 40, y + step - 4), 12, fill=(0, 0, 0, 70))
        col = _hex(r["color"])
        if col:
            d.rounded_rectangle((40, y + 4, 50, y + step - 8), 4, fill=col + (255,))
        cy = y + step // 2 - 2
        d.text((88, cy), str(r["rank"] or i + 1), font=F(30, True), fill=(255, 255, 255, 255), anchor="mm")
        lg = get_logo(r["logo"], 36)
        d.ellipse((130 - 25, cy - 25, 130 + 25, cy + 25), fill=(255, 255, 255, 255))
        if lg:
            img.alpha_composite(lg, (int(130 - lg.width / 2), int(cy - lg.height / 2)))
            d = ImageDraw.Draw(img, "RGBA")
        nm, nf = fit_text(d, r["name"], 330, 31, 21)
        d.text((190, cy), nm, font=nf, fill=(255, 255, 255, 255), anchor="lm")
        vals = [r["p"], r["w"], r["d"], r["l"], f"{r['gd']:+d}" if r["gd"] else "0", r["pts"]]
        for (name, x), v in zip(cols, vals):
            last = name == "OCH"
            d.text((x, cy), str(v), font=F(32 if last else 29, True),
                   fill=(255, 215, 90, 255) if last else (235, 245, 252, 255), anchor="mm")
        y += step
    y += 20
    for col, text in legend:
        d.rounded_rectangle((60, y + 6, 78, y + 30), 4, fill=(col or (150, 150, 150)) + (255,))
        d.text((95, y + 18), zone_uz(text), font=F(24), fill=(225, 238, 248, 255), anchor="lm")
        y += 44
    fy = height - foot_h + 20
    d.line((60, fy, W - 60, fy), fill=(255, 255, 255, 90), width=2)
    _, handle = channel_info()
    d.text((70, fy + 40), "Futbol bizni birlashtiradi!", font=F(33, True), fill=(238, 248, 255, 255), anchor="lm")
    tag = f"Telegram: {handle}" if handle else "Futbol olami  •  Futbol haqida hammasi!"
    d.text((70, fy + 98), tag, font=F(32, True), fill=(110, 205, 255, 255), anchor="lm")
    return img.convert("RGB")


def caption(code, partial=False):
    link, _ = channel_info()
    e = html.escape
    lines = [f"📊 <b>{e(league_title(TITLES[code]), quote=False)}</b>",
             "Turnir jadvali" if partial
             else "Tur yakunlandi — turnir jadvali"]
    lines.append(f'\n👉 <a href="{e(link)}">FUTBOL OLAMI</a> 👈' if link else "\n<b>FUTBOL OLAMI</b>")
    return "\n".join(lines)


SOFA_IDS = {"eng.1": 17, "esp.1": 8, "ita.1": 23, "ger.1": 35, "fra.1": 34, "uefa.champions": 7,
            "uefa.europa": 679, "uefa.europa.conf": 17015, "uzb.1": SOFA_UZB}


ESPN_CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues"


def _ej(url):
    r = requests.get(url.replace("http://", "https://"), timeout=25)
    r.raise_for_status()
    return r.json()


def fetch_leaders_espn(code, now, n=10):
    """Bombardirlar/assistentlar — ESPN core API (bot allaqachon ESPN bilan ishlaydi)."""
    from concurrent.futures import ThreadPoolExecutor
    year = now.year if now.month >= 7 else now.year - 1
    cats = {}
    for y in (year, year - 1):
        try:
            data = _ej(f"{ESPN_CORE}/{code}/seasons/{y}/types/1/leaders?lang=en&region=us")
            cats = {c.get("name"): c for c in data.get("categories", [])}
            if cats.get("goalsLeaders", {}).get("leaders"):
                break
        except Exception as e:
            print("ESPN LEADERS ERROR", code, y, e)
    picked = {}
    for key, name in (("goals", "goalsLeaders"), ("assists", "assistsLeaders")):
        picked[key] = (cats.get(name, {}).get("leaders") or [])[:n]
    refs = {}
    for lst in picked.values():
        for it in lst:
            for k in ("athlete", "team"):
                u = (it.get(k) or {}).get("$ref")
                if u:
                    refs[u] = None

    def load(u):
        try:
            return u, _ej(u)
        except Exception:
            return u, {}
    with ThreadPoolExecutor(8) as ex:
        for u, j in ex.map(load, list(refs)):
            refs[u] = j
    out = []
    for key in ("goals", "assists"):
        rows = []
        for it in picked[key]:
            try:
                a = refs.get((it.get("athlete") or {}).get("$ref")) or {}
                t = refs.get((it.get("team") or {}).get("$ref")) or {}
                aid = a.get("id") or (it["athlete"]["$ref"].split("/athletes/")[1].split("?")[0])
                tid = t.get("id") or it["team"]["$ref"].split("/teams/")[1].split("?")[0]
                # ESPN futbolchi rasmlarini bermaydi — o'rniga jamoa emblemasi
                rows.append((a.get("shortName") or a.get("displayName") or a.get("fullName") or "?",
                             t.get("displayName") or t.get("shortDisplayName") or "", int(float(it["value"])),
                             f"https://a.espncdn.com/i/teamlogos/soccer/500/{tid}.png"))
            except (KeyError, TypeError, ValueError, IndexError):
                continue
        out.append(rows)
    return out[0], out[1]


def fetch_leaders(code, n=10, now=None):
    """Bombardirlar va assistentlar. ESPN (asosiy), Sofascore — faqat ESPN'da yo'q ligalar uchun. Qaytaradi (bombardirlar, assistentlar) —
    har biri [(ism, jamoa, son), ...]. Xato bo'lsa — ([], [])."""
    if code != "uzb.1":
        from datetime import datetime
        return fetch_leaders_espn(code, now or datetime.now(TASHKENT), n)
    tid = SOFA_IDS.get(code)
    if not tid:
        return [], []
    try:
        r = requests.get(f"{SOFA}/unique-tournament/{tid}/seasons", headers=SOFA_HEADERS, timeout=30)
        r.raise_for_status()
        season = r.json()["seasons"][0]["id"]
        r = requests.get(f"{SOFA}/unique-tournament/{tid}/season/{season}/top-players/overall",
                         headers=SOFA_HEADERS, timeout=30)
        r.raise_for_status()
        top = r.json()["topPlayers"]
    except Exception as e:
        print("LEADERS ERROR", code, e)
        return [], []

    def pick(key, stat):
        out = []
        for it in top.get(key, [])[:n]:
            try:
                v = int((it.get("statistics") or {}).get(stat))
                out.append((it["player"].get("name", "?"), it.get("team", {}).get("name", ""), v,
                            f"https://api.sofascore.app/api/v1/player/{it['player']['id']}/image"))
            except (KeyError, TypeError, ValueError):
                continue
        return out
    return pick("goals", "goals"), pick("assists", "assists")


def _paste_player(img, url, name, cx, cy, size):
    """Futbolchi rasmi doira ichida; rasm bo'lmasa — bosh harflar."""
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((cx - size // 2 - 2, cy - size // 2 - 2, cx + size // 2 + 2, cy + size // 2 + 2),
              fill=(255, 255, 255, 255) if "teamlogos" in (url or "") else (7, 30, 47, 255), outline=(110, 205, 255, 230), width=2)
    ph = None
    try:
        ph = get_logo(url, 400)
        if ph is not None:
            ph = ph.convert("RGBA")
            if "teamlogos" in url:   # emblema: aylanaga kesmaymiz, ichiga sig'diramiz
                inner = int(size * 0.74)
                ph.thumbnail((inner, inner), Image.Resampling.LANCZOS)
                img.alpha_composite(ph, (cx - ph.width // 2, cy - ph.height // 2))
            else:
                ph = ph.resize((size, size), Image.Resampling.LANCZOS)
                mask = Image.new("L", (size, size), 0)
                ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
                ph.putalpha(Image.composite(ph.getchannel("A"), Image.new("L", (size, size), 0), mask))
                img.alpha_composite(ph, (cx - size // 2, cy - size // 2))
    except Exception as e:
        print("PLAYER PHOTO ERROR", url, e)
        ph = None
    if ph is None:
        words = [w for w in name.split() if w]
        ini = (words[0][0] + words[-1][0]).upper() if len(words) > 1 else name[:2].upper()
        d.text((cx, cy), ini, font=F(20, True), fill=(220, 235, 245, 255), anchor="mm")


def make_leaders_image(code, scorers, assists, now):
    top, step, foot_h, sec_h = 330, 62, 190, 70
    height = top + 2 * sec_h + (len(scorers) + len(assists)) * step + foot_h
    dark, accent = LEAGUE_STYLE.get(code, ((10, 40, 70), (75, 150, 220)))
    img = Image.new("RGBA", (W, height), dark + (255,))
    d = ImageDraw.Draw(img, "RGBA")
    for yy in range(height):
        k = yy / max(1, height - 1)
        d.line((0, yy, W, yy), fill=(int(dark[0] * (1 - 0.55 * k)), int(dark[1] * (1 - 0.55 * k)),
                                      int(dark[2] * (1 - 0.55 * k)), 255))
    if not paste_logo(img, 105, 92, 104):
        d.ellipse((55, 42, 155, 142), fill=(10, 72, 112, 130), outline=(70, 185, 240, 230), width=3)
        d.text((82, 59), "F", font=F(50, True), fill=(255, 255, 255, 255))
    d.text((185, 55), "FUTBOL OLAMI", font=F(48, True), fill=(245, 250, 255, 255))
    d.text((188, 112), "Futbol haqida hammasi!", font=F(26), fill=(150, 215, 250, 255))
    title, tf = fit_text(d, league_title(TITLES[code]), W - 110, 40, 26)
    d.text((55, 190), title, font=tf, fill=(255, 255, 255, 255))
    d.text((55, 250), "BOMBARDIRLAR VA ASSISTENTLAR", font=F(28, True), fill=accent + (255,))
    d.text((W - 55, 262), f"{now.strftime('%d.%m.%Y')} · {DAYS[now.weekday()]}", font=F(24),
           fill=(200, 225, 240, 255), anchor="rm")
    y = top
    for head, rows in (("⚽ BOMBARDIRLAR (gollar)", scorers), ("🅰 ASSISTENTLAR (golli uzatmalar)", assists)):
        if not rows:
            continue
        d.text((60, y + 30), head.split(" ", 1)[1], font=F(30, True), fill=accent + (255,), anchor="lm")
        y += sec_h
        for i, (name, team, val, photo) in enumerate(rows):
            if i % 2 == 0:
                d.rounded_rectangle((40, y, W - 40, y + step - 4), 12, fill=(0, 0, 0, 70))
            cy = y + step // 2 - 2
            d.text((88, cy), str(i + 1), font=F(30, True), fill=(255, 255, 255, 255), anchor="mm")
            _paste_player(img, photo, name, 168, cy, 52)
            d = ImageDraw.Draw(img, "RGBA")
            nm, nf = fit_text(d, name, 340, 31, 21)
            d.text((215, cy), nm, font=nf, fill=(255, 255, 255, 255), anchor="lm")
            tm, tfnt = fit_text(d, team, 300, 26, 18)
            d.text((590, cy), tm, font=tfnt, fill=(190, 215, 235, 255), anchor="lm")
            d.text((W - 90, cy), str(val), font=F(34, True), fill=(255, 215, 90, 255), anchor="mm")
            y += step
    fy = height - foot_h + 20
    d.line((60, fy, W - 60, fy), fill=(255, 255, 255, 90), width=2)
    _, handle = channel_info()
    d.text((70, fy + 40), "Futbol bizni birlashtiradi!", font=F(33, True), fill=(238, 248, 255, 255), anchor="lm")
    tag = f"Telegram: {handle}" if handle else "Futbol olami  •  Futbol haqida hammasi!"
    d.text((70, fy + 98), tag, font=F(32, True), fill=(110, 205, 255, 255), anchor="lm")
    return img.convert("RGB")


def post_leaders(code, now):
    """Jadvaldan keyin — shu chempionatning bombardirlar va assistentlar ro'yxati (alohida rasm)."""
    try:
        sc, asst = fetch_leaders(code, now=now)
        if len(sc) < 3 and len(asst) < 3:
            print("LEADERS EMPTY", code)
            return False
        link, _ = channel_info()
        cap = (f"⚽ <b>{html.escape(league_title(TITLES[code]), quote=False)}</b>\nBombardirlar va assistentlar"
               + (f'\n\n👉 <a href="{html.escape(link)}">FUTBOL OLAMI</a> 👈' if link else "\n\n<b>FUTBOL OLAMI</b>"))
        if TEST_MODE:
            return False
        ok = bool(send_photo(make_leaders_image(code, sc, asst, now), cap))
        if ok and code in ("eng.1", "esp.1", "ita.1", "ger.1", "fra.1"):
            post_totw(code, now)
        return ok
    except Exception as e:
        print("LEADERS POST ERROR", code, e)
        return False


def post_totw(code, now):
    """Tur terma jamoasi (4-3-3, o'zimiz hisoblagan ball) — bombardirlar ro'yxatidan keyin."""
    try:
        import team_of_week
        img, xi = team_of_week.build(code, now)
        if not img:
            print("TOTW EMPTY", code)
            return False
        link, _ = channel_info()
        cap = (f"⭐ <b>{html.escape(league_title(TITLES[code]), quote=False)}</b>\nTur terma jamoasi"
               + (f'\n\n👉 <a href="{html.escape(link)}">FUTBOL OLAMI</a> 👈' if link else "\n\n<b>FUTBOL OLAMI</b>"))
        return bool(send_photo(img, cap))
    except Exception as e:
        print("TOTW POST ERROR", code, e)
        return False


def _pending_partial(code, now, sent):
    """Oraliq jadval yuborilgan, lekin yakuniysi hali yuborilmagan bo'lsa — oraliq jadval sanasi (YYYYMMDD)."""
    for off in (0, -1, -2):
        ds = (now + timedelta(days=off)).strftime("%Y%m%d")
        if f"tablepart-{code}-{ds}" in sent and f"tablefin-{code}-{ds}" not in sent:
            return ds
    return None


def _lead(code, now, sent):
    if post_leaders(code, now):
        sent.add(f"leaders-{code}-{now.strftime('%Y%m%d')}")


def _catch_up_leaders(now, sent):
    """Jadval bugun/kecha yuborilgan, lekin bombardirlar ro'yxati hali yuborilmagan bo'lsa — yuboramiz."""
    today = now.strftime("%Y%m%d")
    yest = (now - timedelta(days=1)).strftime("%Y%m%d")
    for code in TABLE_SCHEDULE:
        if f"leaders-{code}-{today}" in sent:
            continue
        posted = (f"tablepart-{code}-{today}" in sent or f"table-{code}-{today}" in sent
                  or ((f"table-{code}-{yest}" in sent or f"tablepart-{code}-{yest}" in sent)
                      and f"leaders-{code}-{yest}" not in sent))
        if posted:
            _lead(code, now, sent)
            if f"leaders-{code}-{today}" in sent:
                return True
    return False


def post_tables(now, sent):
    """Jadval: dushanba (yoki tegishli kun) ertalab tur tugamagan bo'lsa ham oraliq jadval yuboriladi,
    tur tugagach — yakuniy jadval (har qanday kuni). Bir ishga tushishda bitta jadval."""
    if now.hour >= TABLE_FROM_HOUR and _catch_up_leaders(now, sent):
        return
    for code, days in TABLE_SCHEDULE.items():
        if now.hour < TABLE_FROM_HOUR:
            continue
        if code == "uzb.1":   # ESPN'da yo'q: dushanba ertalab bir marta, jadval o'zgargan bo'lsa
            wkey = f"table-uzb.1-{now.strftime('%Y%m%d')}"
            if now.weekday() not in days or wkey in sent:
                continue
            rows = fetch_table(code)
            if len(rows) < 8:
                continue
            hk = table_hash(code, rows)
            if hk in sent:
                sent.add(wkey)
                continue
            print("TABLE:", code, wkey)
            if not TEST_MODE:
                if send_photo(make_table_image(code, rows, now, sub_text="TURNIR JADVALI"), caption(code, partial=True)):
                    sent.add(wkey); sent.add(hk)
                    _lead(code, now, sent)
            return
        pend = _pending_partial(code, now, sent)
        if now.weekday() not in days and not pend:
            continue
        last_done, any_done, live, next_hrs = scan_round(code, now)
        limit = PARTIAL_BEFORE_HOURS if pend else BEFORE_HOURS
        final_ready = (not live) and last_done is not None and (next_hrs is None or next_hrs > limit)
        sub = "LIGA BOSQICHI JADVALI" if code.startswith("uefa.") else "TURNIR JADVALI"
        if final_ready:
            key = f"table-{code}-{last_done.strftime('%Y%m%d')}"
            if key in sent:
                if pend:
                    sent.add(f"tablefin-{code}-{pend}")
                continue
            rows = fetch_table(code)
            if len(rows) < 8:
                continue
            hk = table_hash(code, rows)
            if hk in sent:
                if pend:   # ESPN jadvali hali yangilanmagan — keyingi safar qayta urinamiz
                    continue
                sent.add(key)  # jadval o'zgarmagan — qayta yubormaymiz
                continue
            print("TABLE:", code, key)
            if not TEST_MODE:
                if send_photo(make_table_image(code, rows, now, sub_text=sub), caption(code)):
                    sent.add(key); sent.add(hk)
                    _lead(code, now, sent)
                    if pend:
                        sent.add(f"tablefin-{code}-{pend}")
            return
        # tur tugamagan: dushanba ertalab oraliq jadval (kuniga bir marta)
        pkey = f"tablepart-{code}-{now.strftime('%Y%m%d')}"
        if pend or pkey in sent or now.weekday() not in days or not any_done:
            continue
        rows = fetch_table(code)
        if len(rows) < 8:
            continue
        hk = table_hash(code, rows)
        if hk in sent:
            sent.add(pkey); sent.add(f"tablefin-{code}-{now.strftime('%Y%m%d')}")
            continue
        print("TABLE (oraliq):", code, pkey)
        if not TEST_MODE:
            if send_photo(make_table_image(code, rows, now, sub_text=sub), caption(code, partial=True)):
                sent.add(pkey); sent.add(hk)
                _lead(code, now, sent)
        return


def post_forced(now, sent):
    """Qo'lda buyurtma: force_post.txt dagi qatorlar "<chempionat kodi> <YYYYMMDD>" — shu kuni jadval + bombardirlar yuboriladi (bir marta)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "force_post.txt")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8").read().splitlines():
        parts = line.split()
        if len(parts) != 2 or parts[1] != now.strftime("%Y%m%d") or parts[0] not in TITLES:
            continue
        code = parts[0]
        key = f"force-{code}-{parts[1]}"
        if key in sent:
            continue
        rows = fetch_table(code)
        if len(rows) < 8:
            print("FORCE: jadval topilmadi", code)
            continue
        sub = "LIGA BOSQICHI JADVALI" if code.startswith("uefa.") else "TURNIR JADVALI"
        print("FORCE TABLE:", code)
        if not TEST_MODE and send_photo(make_table_image(code, rows, now, sub_text=sub), caption(code, partial=True)):
            sent.add(key)
            time.sleep(3.5)
            post_leaders(code, now)


def group_title(group):
    """'Group E' -> 'E GURUHI'."""
    g = (group or "").strip()
    return (g.split()[-1].upper() + " GURUHI") if g else "GURUH"


def post_group_tables(now, sent):
    """O'zbekiston o'yini tugagach — uning guruhi jadvali (har o'yin uchun bir marta)."""
    for code in GROUP_LEAGUES:
        for off in (-1, 0):
            d = (now + timedelta(days=off)).strftime("%Y-%m-%d")
            for ev in get_events(code, d):
                try:
                    comp = ev["competitions"][0]
                    names = " ".join(c["team"]["displayName"] for c in comp["competitors"]).lower()
                    if "uzbekistan" not in names:
                        continue
                    if comp["status"]["type"].get("state") != "post":
                        continue
                    from datetime import datetime
                    dt = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(TASHKENT)
                except Exception:
                    continue
                hrs = (dt - now).total_seconds() / 3600
                key = f"group-{code}-{ev['id']}"
                if key in sent or not (-GROUP_AFTER_HOURS <= hrs <= -2.0):
                    continue
                rows, group = fetch_table(code, "uzbekistan")
                if len(rows) < 3:
                    continue
                # jadval yangilanmagan bo'lsa (O'zbekiston o'yini hisobga olinmagan) — keyingi safar
                if not any("uzbekistan" in r["name"].lower() and r["p"] > 0 for r in rows):
                    continue
                print("GROUP TABLE:", code, key)
                if not TEST_MODE:
                    title = f"{league_title(TITLES[code])}"
                    img = make_table_image(code, rows, now, title_text=title, sub_text=group_title(group))
                    link, _ = channel_info()
                    cap = (f"📊 <b>{html.escape(title, quote=False)} · {html.escape(group_title(group), quote=False)}</b>\n"
                           "O'zbekiston o'yinidan keyin — guruh jadvali"
                           + (f'\n\n👉 <a href="{html.escape(link)}">FUTBOL OLAMI</a> 👈' if link else "\n\n<b>FUTBOL OLAMI</b>"))
                    if send_photo(img, cap):
                        sent.add(key)
                return
