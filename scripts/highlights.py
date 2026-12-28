import os, json, html, hashlib, re, time, unicodedata, requests
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BOT = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["CHANNEL_ID"]
ADMIN_ID = os.environ["ADMIN_CHAT_ID"]
YT_KEY = os.environ["YOUTUBE_API_KEY"]
TEST = os.environ.get("TEST_MODE", "false") == "true"
GROUP_ID = os.environ.get("GROUP_ID", "").strip()  # masalan @uzb_fut_fan_club
TG = f"https://api.telegram.org/bot{BOT}/"
TASHKENT = ZoneInfo("Asia/Tashkent")
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard"
STATE = "highlights.json"
LEAGUES = {"eng.1": "Premier Liga", "esp.1": "La Liga", "ita.1": "Seriya A",
           "ger.1": "Bundesliga", "fra.1": "Ligue 1", "uefa.champions": "Chempionlar Ligasi",
           "uefa.europa": "Yevropa Ligasi",
           "ita.coppa_italia": "Italiya Kubogi", "ita.super_cup": "Italiya Superkubogi", "esp.copa_del_rey": "Ispaniya Kubogi", "eng.fa": "FA Kubogi",
           "eng.league_cup": "Liga Kubogi", "ger.dfb_pokal": "Germaniya Kubogi", "fra.coupe_de_france": "Fransiya Kubogi"}

def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"offered": {}, "offset": 0}

def save(s):
    s["offered"] = dict(list(s["offered"].items())[-800:])
    s["tries"] = dict(list(s.get("tries", {}).items())[-500:])
    s["videos"] = dict(list(s.get("videos", {}).items())[-800:])
    json.dump(s, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def tg(method, **data):
    try:
        r = requests.post(TG + method, json=data, timeout=30)
        print(method, r.status_code, r.text[:150])
        return r.json()
    except Exception as e:  # сеть / не-JSON ответ не должны ронять весь запуск
        print("TG ERROR", method, e)
        return {"ok": False, "result": []}

def finished_matches():
    now = datetime.now(TASHKENT)
    out = []
    for code, league in LEAGUES.items():
        for i in (range(7, -1, -1) if TEST else (1, 0)):
            d = (now - timedelta(days=i)).strftime("%Y%m%d")
            try:
                evs = requests.get(ESPN.format(code=code), params={"dates": d}, timeout=30).json().get("events", [])
            except Exception as e:
                print("ESPN", e); continue
            for ev in evs:
                c = ev["competitions"][0]
                if not c["status"]["type"].get("completed"):
                    continue
                t = {x["homeAway"]: x for x in c["competitors"]}
                end = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")) + timedelta(hours=2)
                out.append({"id": ev["id"], "code": code, "league": league, "end": end,
                            "home": t["home"]["team"]["displayName"], "away": t["away"]["team"]["displayName"],
                            "hg": t["home"].get("score", "0"), "ag": t["away"].get("score", "0")})
    return out

# Официальные каналы: ID каналов YouTube (начинаются с UC...). Заполни сам.
# Как найти: открой канал на YouTube -> «О канале» -> «Поделиться» -> «Копировать ID канала».
# Пример проверенного: UEFA = UCyGa1YEx9ST66rYrJTGIKOw
# Формат: "ID канала": ("Название", [коды лиг, для которых искать на этом канале])
# Коды лиг: eng.1, esp.1, ita.1, ger.1, fra.1, uefa.champions, uefa.europa
OFFICIAL_CHANNELS = {
    "UCyGa1YEx9ST66rYrJTGIKOw": ("UEFA", ["uefa.champions", "uefa.europa"]),
}
MAX_TRIES = 50  # обзор ищем до 24 часов после матча (поиск каждые 30 мин, дешёвый)

# Rasmiy liga kanallari: ID ni bot o'zi handle bo'yicha topadi va kanal nomini tekshiradi
# (nomi mos kelmasa — o'tkazib yuboradi, noto'g'ri kanaldan video olmaydi).
# Формат: код лиги: (слово, которое должно быть в названии канала, [варианты @handle])
LEAGUE_HANDLES = {
    "eng.1": ("premier league", ["premierleague"]),
    "esp.1": ("laliga", ["LaLiga"]),
    "ita.1": ("serie a", ["SerieA"]),
    "ger.1": ("bundesliga", ["bundesliga"]),
    "fra.1": ("ligue 1", ["ligue1ubereats", "Ligue1McDonalds", "Ligue1"]),
}
# Adminga tugmali taklif (eski xatti-harakat) faqat shu ligalar uchun; qolganlarda faqat havola eslab qolinadi
DM_CODES = {c for _, cs in OFFICIAL_CHANNELS.values() for c in cs}

def short(name):
    stop = {"fc", "cf", "afc", "club", "united", "city", "real", "de"}
    words = [w for w in name.lower().replace("-", " ").split() if w not in stop and len(w) > 2]
    return words[0] if words else name.lower()

def norm(t):
    return "".join(c for c in unicodedata.normalize("NFKD", (t or "").lower()) if not unicodedata.combining(c))

ALIASES = {
    "manchester city": ["man city", "manchester city"], "manchester united": ["man utd", "man united", "manchester united"],
    "tottenham hotspur": ["tottenham", "spurs"], "newcastle united": ["newcastle"], "west ham united": ["west ham"],
    "wolverhampton wanderers": ["wolves", "wolverhampton"], "nottingham forest": ["nottingham forest", "nott'm forest", "forest"],
    "brighton & hove albion": ["brighton"], "leeds united": ["leeds"], "leicester city": ["leicester"],
    "real madrid": ["real madrid"], "atletico madrid": ["atletico"], "athletic club": ["athletic"],
    "ac milan": ["milan"], "inter milan": ["inter"], "as roma": ["roma"],
    "paris saint-germain": ["psg", "paris saint", "paris sg"], "as monaco": ["monaco"],
    "olympique marseille": ["marseille"], "olympique lyonnais": ["lyon"],
    "bayern munich": ["bayern"], "borussia dortmund": ["dortmund"], "bayer leverkusen": ["leverkusen"],
    "borussia monchengladbach": ["gladbach", "monchengladbach"], "eintracht frankfurt": ["frankfurt"], "rb leipzig": ["leipzig"],
}
SKIP_WORDS = ("preview", "press conference", "reaction", "interview", "team news", "predict", "training", "trailer")

def team_keys(name):
    n = norm(name)
    return ALIASES.get(n) or [n, norm(short(name))]

_uploads = {}

def uploads(ch_id, pages=1):
    """Последние видео канала: 50 на страницу (1 единица квоты за страницу, вместо дорогого поиска за 100)."""
    key = (ch_id, pages)
    if key not in _uploads:
        out, token = [], None
        try:
            for _ in range(pages):
                params = {"key": YT_KEY, "part": "snippet", "playlistId": "UU" + ch_id[2:], "maxResults": 50}
                if token:
                    params["pageToken"] = token
                r = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", params=params, timeout=30).json()
                out += [(it["snippet"]["title"], it["snippet"]["publishedAt"], it["snippet"]["resourceId"]["videoId"])
                        for it in r.get("items", [])]
                token = r.get("nextPageToken")
                if not token:
                    break
            print("YT UPLOADS", ch_id, len(out))
        except Exception as e:
            print("YOUTUBE ERROR", ch_id, e)
        _uploads[key] = out
    return _uploads[key]

def resolve_channels(s):
    resolve_qsport(s)
    resolve_setanta(s)
    found = s.setdefault("channels", {})
    for code, (need, handles) in LEAGUE_HANDLES.items():
        for h in handles:
            if code in found:
                break
            try:
                r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                                 params={"key": YT_KEY, "part": "snippet", "forHandle": "@" + h}, timeout=30).json()
            except Exception as e:
                print("YT CHANNEL ERROR", h, e)
                continue
            for it in r.get("items", []):
                print("YT CHANNEL", h, "->", it["id"], it["snippet"]["title"])
                if need in it["snippet"]["title"].lower():
                    found[code] = it["id"]
                    break

def resolve_qsport(s):
    """Qsport Uzbekistan (@QsportUzbekistan): rus tilida «Обзор матча» roliklari — barcha ligalar uchun qo'shimcha manba."""
    found = s.setdefault("channels", {})
    if "qsport" in found:
        return
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                         params={"key": YT_KEY, "part": "snippet", "forHandle": "@QsportUzbekistan"}, timeout=30).json()
    except Exception as e:
        print("YT CHANNEL ERROR qsport", e)
        return
    for it in r.get("items", []):
        print("YT CHANNEL qsport ->", it["id"], it["snippet"]["title"])
        if "qsport" in it["snippet"]["title"].lower():
            found["qsport"] = it["id"]

def resolve_setanta(s):
    """Setanta Sports Premier League: rus tilida «Команда VS Команда - Обзор» roliklari. Handle noma'lum bo'lsa — bir marta qidiruv (maks 3 urinish)."""
    found = s.setdefault("channels", {})
    if "setanta" in found or s.get("setanta_tries", 0) >= 3:
        return
    s["setanta_tries"] = s.get("setanta_tries", 0) + 1
    def ok(title):
        t = title.lower()
        return "setanta" in t and "premier" in t
    try:
        for h in ("SetantaSportsPremierLeague", "SetantaSportsPL"):
            r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                             params={"key": YT_KEY, "part": "snippet", "forHandle": "@" + h}, timeout=30).json()
            for it in r.get("items", []):
                print("YT CHANNEL setanta ->", it["id"], it["snippet"]["title"])
                if ok(it["snippet"]["title"]):
                    found["setanta"] = it["id"]
                    return
        r = requests.get("https://www.googleapis.com/youtube/v3/search",
                         params={"key": YT_KEY, "part": "snippet", "type": "channel", "q": "Setanta Sports Premier League",
                                 "maxResults": 5}, timeout=30).json()
        for it in r.get("items", []):
            print("YT SEARCH setanta ->", it["snippet"]["channelId"], it["snippet"]["title"])
            if ok(it["snippet"]["title"]):
                found["setanta"] = it["snippet"]["channelId"]
                return
    except Exception as e:
        print("YT CHANNEL ERROR setanta", e)

def channels_for(s, code):
    ids = [cid for cid, (_, codes) in OFFICIAL_CHANNELS.items() if code in codes]
    if s.get("channels", {}).get(code):
        ids.append(s["channels"][code])
    for extra in ("qsport", "setanta"):
        if s.get("channels", {}).get(extra):
            ids.append(s["channels"][extra])
    return ids

_RU = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                ["a","b","v","g","d","e","e","zh","z","i","i","k","l","m","n","o","p","r","s","t","u","f","kh","ts","ch","sh","sch","","y","","e","yu","ya"]))
# Rus nomlari qisqa -> lotin kalit (translit mos kelmaydigan klublar uchun)
RU_ALIASES = {"бавария": "bayern", "псж": "psg", "псв": "psv", "боруссия дортмунд": "dortmund", "боруссия д": "dortmund",
              "боруссия м": "gladbach", "байер": "leverkusen", "тоттенхэм": "tottenham", "тоттенхем": "tottenham",
              "ювентус": "juventus", "атлетико": "atletico", "атлетик": "athletic", "интер": "inter", "милан": "milan",
              "рома": "roma", "лацио": "lazio", "зальцбург": "salzburg", "црвена звезда": "crvena", "црвена звезда": "red star",
              "ньюкасл": "newcastle", "эвертон": "everton", "вест хэм": "west ham", "брюгге": "brugge", "бенфика": "benfica",
              "спортинг": "sporting", "порту": "porto", "аякс": "ajax", "фейеноорд": "feyenoord", "олимпиакос": "olympiacos",
              "галатасарай": "galatasaray", "фенербахче": "fenerbahce", "бешикташ": "besiktas", "базель": "basel",
              "шахтер": "shakhtar", "динамо киев": "dynamo kyiv", "лейпциг": "leipzig", "айнтрахт": "frankfurt",
              "лилль": "lille", "ницца": "nice", "марсель": "marseille", "лион": "lyon", "монако": "monaco", "ланс": "lens",
              "селтик": "celtic", "рейнджерс": "rangers", "кайрат": "kairat", "бодо глимт": "bodo", "вильярреал": "villarreal",
              "севилья": "sevilla", "валенсия": "valencia", "реал сосьедад": "real sociedad", "реал мадрид": "real madrid",
              "барселона": "barcelona", "ливерпуль": "liverpool", "арсенал": "arsenal", "челси": "chelsea",
              "манчестер сити": "manchester city", "манчестер юнайтед": "manchester united", "наполи": "napoli",
              "аталанта": "atalanta", "фулхэм": "fulham", "фулхем": "fulham", "вулверхэмптон": "wolverhampton",
              "вулверхемптон": "wolverhampton", "борнмут": "bournemouth", "брайтон": "brighton", "брентфорд": "brentford",
              "кристал пэлас": "crystal palace", "лидс": "leeds", "лестер": "leicester", "ноттингем форест": "nottingham",
              "ноттингем": "nottingham", "саутгемптон": "southampton", "сандерленд": "sunderland", "бернли": "burnley",
              "ипсвич": "ipswich", "вест хэм": "west ham", "вест хем": "west ham", "астон вилла": "aston villa",
              "ньюкасл юнайтед": "newcastle", "манчестер юнайтед": "manchester united", "ман сити": "manchester city",
              "ман юнайтед": "manchester united", "болонья": "bologna", "фиорентина": "fiorentina", "штутгарт": "stuttgart"}

def _translit(txt):
    return "".join(_RU.get(ch, ch) for ch in norm(txt))

def _ru_team_ok(ru_name, en_name):
    """Rus nomi ("Реал Мадрид") inglizcha nomga ("Real Madrid") mos keladimi."""
    from difflib import SequenceMatcher
    ru = " ".join(norm(ru_name).replace("-", " ").split())
    keys = set(team_keys(en_name)) | {norm(en_name)}
    for k, v in RU_ALIASES.items():
        k = norm(k)  # norm() "й"→"и", "ё"→"е" qiladi — kalitlarni ham shunday qilamiz
        if ru == k or ru.startswith(k):  # nom jadvalda bor — faqat shunga qarab hal qilamiz (City/United adashmasligi uchun)
            return any(v in key for key in keys)
    tr = _translit(ru)
    return any(tr == key or SequenceMatcher(None, tr, key).ratio() >= 0.85 for key in keys)

def ru_title_match(title, m):
    """Qsport: «Реал Мадрид – ПСВ. Обзор матча Лиги чемпионов. 24.11.2026»."""
    t = norm(title)
    if "обзор" not in t:
        return False
    head = re.split(r"\s+[–—-]\s+(?=обзор)|\.\s", title, maxsplit=1, flags=re.I)[0]
    parts = re.split(r"\s+(?:vs\.?|[–—-])\s+", head, flags=re.I)
    if len(parts) != 2:
        return False
    a, b = parts
    return ((_ru_team_ok(a, m["home"]) and _ru_team_ok(b, m["away"])) or
            (_ru_team_ok(a, m["away"]) and _ru_team_ok(b, m["home"])))

_play = {}
def playable(vid, country="UZ"):
    """Ролик должен реально играть у зрителей: можно встраивать и не заблокирован в Узбекистане
    (иначе в Telegram кнопка ▶ есть, а видео пишет «владелец запретил просмотр в вашей стране»)."""
    if vid in _play:
        return _play[vid]
    ok = True
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                         params={"key": YT_KEY, "part": "status,contentDetails", "id": vid}).json()
        it = (r.get("items") or [None])[0]
        if it is not None:
            if not it.get("status", {}).get("embeddable", True) or it.get("status", {}).get("privacyStatus") not in (None, "public"):
                ok = False
            rr = it.get("contentDetails", {}).get("regionRestriction") or {}
            if country in rr.get("blocked", []) or ("allowed" in rr and country not in rr["allowed"]):
                ok = False
        if not ok:
            print("VIDEO NOT PLAYABLE in", country, vid)
    except Exception as e:
        print("PLAYABLE CHECK xato:", e)
    _play[vid] = ok
    return ok

def find_video(m, s):
    """Ищет обзор только на официальных каналах: в названии обе команды (с учётом сокращений),
    ролик опубликован после конца матча, это не превью/пресс-конференция."""
    after = m["end"] - timedelta(hours=1)
    hk, ak = team_keys(m["home"]), team_keys(m["away"])
    for ch_id in channels_for(s, m["code"]):
        for title, pub, vid in uploads(ch_id, pages=4):
            try:
                when = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            except ValueError:
                continue
            t = norm(title)
            if when < after or any(w in t for w in SKIP_WORDS):
                continue
            if ru_title_match(title, m):
                if playable(vid):
                    return f"https://www.youtube.com/watch?v={vid}"
                continue
            if not ("highlight" in t or re.search(r"\d\s*[-–:]\s*\d", t)):
                continue
            if any(k in t for k in hk) and any(k in t for k in ak):
                if playable(vid):
                    return f"https://www.youtube.com/watch?v={vid}"
                continue
    # Diagnostika: topilmasa, kanaldagi so'nggi sarlavhalarni holatga yozamiz (nima uchun mos kelmaganini ko'rish uchun)
    try:
        recent = []
        for ch_id in channels_for(s, m["code"]):
            recent += [f"{pub[5:16]} {title}" for title, pub, _ in uploads(ch_id, pages=1)[:12]]
        dbg = s.setdefault("debug_miss", {})
        dbg[m["id"]] = {"match": f"{m['home']} - {m['away']}", "keys": [hk, ak], "recent": recent[:12]}
        for k in list(dbg)[:-4]:
            dbg.pop(k)
    except Exception as e:
        print("DEBUG MISS xato:", e)
    return None

def text(m, url):
    """Video Telegramning o'zida tepada o'ynaydi (link_preview_options), pastda — matn va kanal logotipi/havolasi."""
    return (f"🎬 <b>{html.escape(m['home'])} {m['hg']}:{m['ag']} {html.escape(m['away'])}</b>\n"
            f"🏆 {m['league']}\n"
            f"▶️ O'yin sharhi\n\n{_channel_footer()}")

WELCOME = ("👋 Salom! Bu <b>FUTBOL OLAMI</b> kanalining boti.\n\n"
           "Reklama, hamkorlik yoki savollar bo'yicha xabaringizni shu yerga yozing — admin javob beradi.")


FOOTER = "👉 FUTBOL OLAMI 👈"

def _u16(t):
    return len(t.encode("utf-16-le")) // 2

def _templ_payload(msg):
    """Admin yuborgan rasm/video/matn -> tayyor shablon: pastiga 👉 FUTBOL OLAMI 👈 (kanal havolasi bilan)."""
    body = msg.get("caption") if (msg.get("photo") or msg.get("video") or msg.get("animation")) else msg.get("text")
    body = (body or "").rstrip()
    ents = list((msg.get("caption_entities") if msg.get("caption") is not None else msg.get("entities")) or [])
    try:
        from post_results import channel_info
        link, _ = channel_info()
    except Exception as e:
        print("CHANNEL INFO xato:", e)
        link = ""
    sep = "\n\n" if body else ""
    off = _u16(body + sep)
    full = body + sep + FOOTER
    if link:
        ents.append({"type": "text_link", "offset": off, "length": _u16(FOOTER), "url": link})
    else:
        ents.append({"type": "bold", "offset": off, "length": _u16(FOOTER)})
    kind, fid = None, None
    if msg.get("photo"):
        kind, fid = "photo", msg["photo"][-1]["file_id"]
    elif msg.get("video"):
        kind, fid = "video", msg["video"]["file_id"]
    elif msg.get("animation"):
        kind, fid = "animation", msg["animation"]["file_id"]
    return {"kind": kind or "text", "file_id": fid, "text": full, "entities": ents}

def _templ_send(chat_id, pl, **extra):
    k, ents, text = pl["kind"], pl["entities"], pl["text"]
    if k == "text":
        return tg("sendMessage", chat_id=chat_id, text=text, entities=ents, link_preview_options={"is_disabled": True}, **extra)
    method = {"photo": "sendPhoto", "video": "sendVideo", "animation": "sendAnimation"}[k]
    if len(text) <= 1000:
        return tg(method, chat_id=chat_id, **{k: pl["file_id"]}, caption=text, caption_entities=ents, **extra)
    r = tg(method, chat_id=chat_id, **{k: pl["file_id"]}, **extra)  # uzun matn: avval media, keyin matn
    tg("sendMessage", chat_id=chat_id, text=text, entities=ents, link_preview_options={"is_disabled": True})
    return r

def handle_template(s, msg):
    """Admin botga rasm/video/matn yuboradi -> ko'rib chiqish + tugma -> kanalga (pastida FUTBOL OLAMI havolasi)."""
    pl = _templ_payload(msg)
    t = s.setdefault("tpl", {})
    key = str(msg["message_id"])
    t[key] = pl
    for k in list(t)[:-30]:
        t.pop(k)
    kb = {"inline_keyboard": [[{"text": "✅ Kanalga joylash", "callback_data": f"tpub:{key}"},
                               {"text": "❌ Bekor", "callback_data": f"tskip:{key}"}]]}
    r = _templ_send(ADMIN_ID, pl, reply_markup=kb)
    if not r.get("ok"):
        tg("sendMessage", chat_id=ADMIN_ID, text="❌ Не получилось сделать пост из этого сообщения")

def handle_contact(s, msg):
    """Bot orqali aloqa: foydalanuvchi yozadi -> admin shaxsiyga keladi; admin shu xabarga reply qilsa -> foydalanuvchiga botdan boradi."""
    chat = msg.get("chat", {})
    if chat.get("type") != "private" or not msg.get("from") or msg["from"].get("is_bot"):
        return
    uid, text = str(msg["from"]["id"]), msg.get("text") or ""
    c = s.setdefault("contact", {})
    cmap = c.setdefault("map", {})
    if uid == str(ADMIN_ID) and text.split("@")[0].lower().startswith("/post"):
        # /post <YouTube havola> [izoh] — havolani kanalga katta ko'rinishda (▶ tugmasi bilan) joylaydi
        parts = text.split(None, 2)
        m_ = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|live/))([\w-]{11})", parts[1]) if len(parts) > 1 else None
        if not m_:
            tg("sendMessage", chat_id=ADMIN_ID, text="Формат: /post https://youtu.be/XXXXXXXXXXX [подпись]")
            return
        url = "https://www.youtube.com/watch?v=" + m_.group(1)
        cap = parts[2].strip() if len(parts) > 2 else ""
        if not cap:
            try:
                cap = requests.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=20).json().get("title", "")
            except Exception:
                cap = ""
        t = (f"🎬 <b>{html.escape(cap)}</b>\n\n" if cap else "") + _channel_footer()
        r = send_news(CHANNEL_ID, t, url)
        if r.get("ok") and GROUP_ID:
            send_news(GROUP_ID, t, url)
        tg("sendMessage", chat_id=ADMIN_ID, text="✅ Опубликовано в канале" if r.get("ok") else "❌ Не удалось опубликовать (проверьте права бота)")
        return
    if uid == str(ADMIN_ID) and text.split("@")[0].lower().startswith("/video"):
        parts = text.split()
        kind = parts[1].lower() if len(parts) > 1 else "skills"
        import daily_videos
        ok, info = daily_videos.send_now(kind)
        tg("sendMessage", chat_id=ADMIN_ID, text=info)
        return
    if uid == str(ADMIN_ID):
        rep = msg.get("reply_to_message")
        target = cmap.get(str(rep["message_id"])) if rep else None
        if target:
            r = tg("copyMessage", chat_id=target, from_chat_id=chat["id"], message_id=msg["message_id"])
            tg("sendMessage", chat_id=ADMIN_ID, reply_to_message_id=msg["message_id"],
               text="✅ Javob yuborildi" if r.get("ok") else "❌ Yuborilmadi (foydalanuvchi botni bloklagan bo'lishi mumkin)")
        elif not text.startswith("/") and (msg.get("photo") or msg.get("video") or msg.get("animation") or text.strip()):
            handle_template(s, msg)
        elif text.startswith("/start") or cmap:
            # reply qilinmagan oddiy xabar: hech kimga yuborilmaydi — qanday javob berishni eslatamiz
            tg("sendMessage", chat_id=ADMIN_ID, reply_to_message_id=msg["message_id"],
               text="↩️ Javob foydalanuvchiga ketishi uchun uning xabariga (yoki ✉️ sarlavhaga) <b>reply</b> qiling: xabarni bosib turing → «Ответить».",
               parse_mode="HTML")
        return
    if text.startswith("/start"):
        tg("sendMessage", chat_id=chat["id"], text=WELCOME, parse_mode="HTML")
        return
    u = msg["from"]
    name = html.escape(" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "—", quote=False)
    handle = f" @{html.escape(u['username'], quote=False)}" if u.get("username") else ""
    hdr = f"✉️ <b>{name}</b>{handle} (id {uid})\n↩️ Javob berish uchun shu xabarga yoki pastdagisiga <b>reply</b> qiling"
    sent_ids = []
    for r in (tg("sendMessage", chat_id=ADMIN_ID, text=hdr, parse_mode="HTML"),
              tg("forwardMessage", chat_id=ADMIN_ID, from_chat_id=chat["id"], message_id=msg["message_id"])):
        if r.get("ok"):
            cmap[str(r["result"]["message_id"])] = chat["id"]
            sent_ids.append(1)
    for k in list(cmap)[:-400]:
        cmap.pop(k)
    last = c.setdefault("ack", {})
    if sent_ids and time.time() - last.get(uid, 0) > 600:  # tasdiq xabari — har 10 daqiqada ko'pi bilan bir marta
        last[uid] = time.time()
        tg("sendMessage", chat_id=chat["id"], text="✅ Xabaringiz adminga yuborildi. Tez orada javob beramiz.")

def handle_buttons(s):
    # Vercel-бот удалён: если у бота остался webhook, getUpdates вернёт 409 и кнопки не сработают
    tg("deleteWebhook", drop_pending_updates=False)
    ups = tg("getUpdates", offset=s["offset"], timeout=0, allowed_updates=["callback_query", "message"]).get("result", [])
    for u in ups:
        s["offset"] = u["update_id"] + 1
        if u.get("message"):
            try:
                handle_contact(s, u["message"])
            except Exception as e:
                print("CONTACT xato:", e)
            continue
        q = u.get("callback_query")
        if not q or str(q["from"]["id"]) != str(ADMIN_ID):
            continue
        action, mid = q["data"].split(":", 1)
        if action in ("tpub", "tskip"):
            pl = s.get("tpl", {}).pop(mid, None)
            if action == "tpub" and pl:
                r = _templ_send(CHANNEL_ID, pl)
                if r.get("ok") and GROUP_ID:
                    _templ_send(GROUP_ID, pl)
                note = "✅ Kanalga joylandi" if r.get("ok") else "❌ Joylanmadi"
            else:
                note = "❌ Bekor qilindi" if pl else "Уже обработано"
            tg("answerCallbackQuery", callback_query_id=q["id"], text=note)
            tg("editMessageReplyMarkup", chat_id=q["message"]["chat"]["id"],
               message_id=q["message"]["message_id"], reply_markup={"inline_keyboard": []})
            continue
        item = s["offered"].get(mid)
        if action == "pub" and item and not item.get("done"):
            if item.get("tg"):
                send_tg(CHANNEL_ID, item["text"], item.get("image", ""), item.get("video_file", ""))
                if GROUP_ID:
                    send_tg(GROUP_ID, item["text"], item.get("image", ""), item.get("video_file", ""))
            elif item.get("news") or item.get("joke"):
                snd = send_news_wm if item.get("wm") else send_news
                snd(CHANNEL_ID, item["text"], item.get("image", ""))
                if GROUP_ID:
                    snd(GROUP_ID, item["text"], item.get("image", ""))
            else:
                video = item.get("video")
                if video:  # yangi format: video tepada o'ynaydi, matn pastda
                    send_news(CHANNEL_ID, item["text"], video)
                    if GROUP_ID:
                        send_news(GROUP_ID, item["text"], video)
                else:  # eski (kutib turgan) takliflar
                    tg("sendMessage", chat_id=CHANNEL_ID, text=item["text"], parse_mode="HTML")
                    if GROUP_ID:
                        tg("sendMessage", chat_id=GROUP_ID, text=item["text"], parse_mode="HTML")
            item["done"] = "published"
            note = "✅ Kanalga joylandi"
        else:
            if item: item["done"] = "skipped"
            note = "❌ O'tkazib yuborildi"
        tg("answerCallbackQuery", callback_query_id=q["id"], text=note)
        tg("editMessageReplyMarkup", chat_id=q["message"]["chat"]["id"],
           message_id=q["message"]["message_id"], reply_markup={"inline_keyboard": []})

# ---------- Kirill -> Lotin ----------
_MAP = {"а":"a","б":"b","в":"v","г":"g","ғ":"g‘","д":"d","ё":"yo","ж":"j","з":"z","и":"i",
        "й":"y","к":"k","қ":"q","л":"l","м":"m","н":"n","о":"o","п":"p","р":"r","с":"s",
        "т":"t","у":"u","ў":"o‘","ф":"f","х":"x","ҳ":"h","ц":"ts","ч":"ch","ш":"sh","щ":"sh",
        "ъ":"ʼ","ы":"i","ь":"","э":"e","ю":"yu","я":"ya"}
_VOW = set("аеёиоуўэюяaeiou")

def lotin(text):
    out = []
    for i, ch in enumerate(text):
        low = ch.lower()
        prev = text[i - 1].lower() if i else " "
        if low == "е":
            r = "ye" if (not prev.isalpha() or prev in _VOW or prev in "ъь") else "e"
        elif low in _MAP:
            r = _MAP[low]
        else:
            out.append(ch); continue
        if ch.isupper() and r:
            nxt = text[i + 1] if i + 1 < len(text) else ""
            r = r.upper() if (nxt.isupper() or (prev.isupper() and not nxt.isalpha())) else r[0].upper() + r[1:]
        out.append(r)
    return "".join(out)

# ---------- YANGILIKLAR (новости) ----------
# RSS-ленты узбекских сайтов. Если какая-то не работает, в логе будет "NEWS ... 0 ta".
FEEDS = {
    "kun.uz": "https://kun.uz/news/rss",
    "sports.uz": "https://sports.uz/rss",
    "daryo.uz": "https://daryo.uz/feed",
}
# Для общих сайтов (kun.uz, daryo.uz) берём только новости со словами про футбол
FOOTBALL_WORDS = ["futbol", "футбол", "gol", "гол", "superliga", "суперлига", "terma jamoa",
                  "терма жамоа", "murabbiy", "мураббий", "transfer", "трансфер", "paxtakor",
                  "пахтакор", "liga", "лига", "real", "barselona", "барселона", "chempionlar", "чемпионлар"]
NEWS_PER_RUN = 3

# Зарубежные сайты (английский). Новости переводятся на узбекский (латиница) и приходят тебе в личку.
FOREIGN_FEEDS = {
    "BBC Sport": "https://feeds.bbci.co.uk/sport/football/rss.xml",
    "Sky Sports": "https://www.skysports.com/rss/12040",
    "The Guardian": "https://www.theguardian.com/football/rss",
    "ESPN": "https://www.espn.com/espn/rss/soccer/news",
}
ESPN_FEEDS = {"ESPN": "https://www.espn.com/espn/rss/soccer/news"}
ESPN_ENABLED = True   # ESPN futbol yangiliklari: tarjima qilinib, senga tugma bilan keladi
ESPN_PER_RUN = 2
FOREIGN_ENABLED = False  # зарубежные новости ОТКЛЮЧЕНЫ (плохой перевод, ссылки на чужие сайты). True — включить обратно
FOREIGN_PER_RUN = 2
# Трансферные новости (англ. сайты → перевод на узбекский, фото из новости, тебе в личку с кнопкой «Kanalga»)
TRANSFERS_ENABLED = False  # ingliz saytlari o'rniga Telegram-kanaldan olamiz (TG_SOURCES)
TRANSFER_PER_RUN = 2
_TR_RE = re.compile(r"\b(transfers?|signs?(?! up)|signing|signed|loan|bids? for|medical|release clause|here we go|swoop|joins|move for|"
                    r"contract|gossip|agree[sd]? (?:a )?(?:deal|fee|terms)|set to join|close to signing)\b")
_TR_BAD = re.compile(r"\b(women|women's|netflix|broadcast|tv deal|ticket|newsletter|sign up|var|papers|wag)\b")
_TR_OFFICIAL = ["confirm", "announce", "officially", "completes", "completed", "unveil", "signs", "agrees new"]
FOREIGN_PER_RUN_OLD = FOREIGN_PER_RUN  # сколько зарубежных новостей присылать за один раз (каждые 30 минут)

def tarjima(t):
    """Перевод на узбекский (латиница) через бесплатный Google Translate. При ошибке — оригинал."""
    if not t:
        return t
    for attempt in range(3):
        try:
            r = requests.get("https://translate.googleapis.com/translate_a/single",
                             params={"client": "gtx", "sl": "auto", "tl": "uz", "dt": "t", "q": t[:1500]},
                             timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            out = "".join(p[0] for p in r.json()[0] if p and p[0])
            return out or t
        except Exception as e:
            print("TARJIMA xato:", e)
            time.sleep(2 * (attempt + 1))
    return t

def clean(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()

def read_feed(name, url):
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 FutbolOlamiBot"})
        root = ET.fromstring(r.content)
    except Exception as e:
        print("NEWS", name, "xato:", e)
        return []
    items = []
    for it in root.iter("item"):
        title = clean(it.findtext("title"))
        link = (it.findtext("link") or "").strip()
        desc = clean(it.findtext("description"))
        full = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
        img = ""
        for tag in ("enclosure", "{http://search.yahoo.com/mrss/}content", "{http://search.yahoo.com/mrss/}thumbnail"):
            el = it.find(tag)
            if el is not None and el.get("url") and (el.get("type", "image").startswith("image")):
                img = el.get("url"); break
        if not img:
            m_ = re.search(r'<img[^>]+src=["\']([^"\']+)', (full or it.findtext("description") or ""))
            img = m_.group(1) if m_ else ""
        try:
            dt = parsedate_to_datetime(it.findtext("pubDate"))
        except Exception:
            dt = None
        if title and link:
            items.append({"source": name, "title": lotin(title), "link": link, "desc": lotin(desc), "dt": dt,
                          "full": lotin(_paras(full)) if full else "", "image": img})
    print("NEWS", name, len(items), "ta")
    return items

def is_football(n):
    if n["source"] == "sports.uz" or n["source"] in FOREIGN_FEEDS or n["source"] in ESPN_FEEDS:
        return True
    text_ = (n["title"] + " " + n["desc"]).lower()
    # so'z boshidan mos kelsin (ichida "gol"/"real"/"liga" bo'lgan begona so'zlar o'tib ketmasin: siyosat va h.k.)
    return any(re.search(r"(?<!\w)" + re.escape(w), text_) for w in FOOTBALL_WORDS)

_SKIP_TAGS = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "figure", "button"}

class _ArticleParser(HTMLParser):
    """Sahifadan <article> (bo'lmasa butun sahifa) ichidagi abzatslar va og:image."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.image, self.skip, self.in_article, self.in_p = "", 0, 0, False
        self.art, self.allp, self.cur = [], [], []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("property") == "og:image" and not self.image:
            self.image = a.get("content", "")
        if tag in _SKIP_TAGS:
            self.skip += 1
        if tag == "article":
            self.in_article += 1
        if tag == "p" and not self.skip:
            self.in_p, self.cur = True, []
    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self.skip:
            self.skip -= 1
        if tag == "article" and self.in_article:
            self.in_article -= 1
        if tag == "p" and self.in_p:
            self.in_p = False
            t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if t:
                self.allp.append(t)
                if self.in_article:
                    self.art.append(t)
    def handle_data(self, data):
        if self.in_p and not self.skip:
            self.cur.append(data)

_JUNK = ("cookie", "obuna bo", "obuna bo‘l", "подпис", "реклама", "reklama", "©", "barcha huquqlar", "telegram kanal")

def _paras(htm):
    """HTML (RSS content:encoded) -> abzatslar, har biri alohida qatorda."""
    parts = re.findall(r"<p[^>]*>(.*?)</p>", htm, flags=re.S | re.I) or [htm]
    return "\n\n".join(t for t in (clean(x) for x in parts) if len(t) > 3)

def fetch_article(link):
    """(matn, rasm) — maqola sahifasidan to'liq matn. Xato bo'lsa ("", "")."""
    try:
        r = requests.get(link, timeout=30, headers={"User-Agent": "Mozilla/5.0 FutbolOlamiBot"})
        r.encoding = r.encoding or "utf-8"
        p = _ArticleParser()
        p.feed(r.text)
    except Exception as e:
        print("ARTICLE xato:", link, e)
        return "", ""
    paras = [t for t in (p.art or p.allp) if len(t) > 40 and not any(j in t.lower() for j in _JUNK)]
    return "\n\n".join(paras), p.image

def _channel_footer():
    try:
        from post_results import channel_info
        link, _ = channel_info()
    except Exception as e:
        print("CHANNEL INFO xato:", e)
        link = ""
    return f'👉 <a href="{html.escape(link)}">FUTBOL OLAMI</a> 👈' if link else "<b>FUTBOL OLAMI</b>"

MAX_BODY = 450  # shundan uzun yangiliklar umuman yuborilmaydi

def news_text(n):
    """Butun yangilik matni Telegramning o'zida (saytga havolasiz). Qaytaradi: (matn, rasm_url)."""
    body, image = n.get("full") or "", n.get("image") or ""
    if len(body) < 80:  # RSS'da qisqa — sahifadan to'liq matnni olamiz
        page, pimg = fetch_article(n["link"])
        if len(page) > len(body):
            body = lotin(page) if re.search(r"[А-Яа-яЎўҚқҒғҲҳ]", page) else page
        image = image or pimg
    if len(body) < 80:
        body = n["desc"] or body
    paras = [x.strip() for x in body.split("\n\n") if x.strip()]
    if paras and paras[0].strip().lower() == n["title"].strip().lower():
        paras = paras[1:]
    lead = "\n\n".join(paras).strip()
    if len(lead) > MAX_BODY:  # uzun yangilik — o'tkazib yuboriladi (kesilmaydi)
        return None, ""
    paras = [lead] if lead else []
    text = f"{n.get('tag') or '📰'} <b>{html.escape(n['title'], quote=False)}</b>\n\n"
    if paras:
        text += "\n\n".join(html.escape(x, quote=False) for x in paras) + "\n\n"
    text += _channel_footer()
    if image:  # rasm — xabar tepasida katta ko'rinadi (ko'rinmas havola orqali)
        text = f'<a href="{html.escape(image)}">&#8203;</a>' + text
    return text, image

def send_news(chat_id, text, image, small=False, **extra):
    opts = {"url": image, "prefer_large_media": True, "show_above_text": True} if image else {"is_disabled": True}
    if image and not small and "youtu" in image and image not in text:
        # havola matnda (ko'rinmas) bo'lsin: aks holda Telegram ba'zan video kartochkasini qurmay, faqat matn qoldiradi
        text = f'<a href="{html.escape(image)}">&#8203;</a>' + text
    if image and small:  # YouTube-sharh: ixcham ko'rinish (kichik rasm yonida), joy kam egallanadi
        opts = {"url": image, "prefer_small_media": True, "show_above_text": True}
        if image not in text:  # havola matnda bo'lsin (ko'rinmas), shunda Telegram oldindan ko'rinishni aniq quradi
            text = f'<a href="{html.escape(image)}">&#8203;</a>' + text
    return tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", link_preview_options=opts, **extra)

def is_transfer(n):
    t = (n["title"] + " " + n["desc"]).lower()
    ok = bool(_TR_RE.search(t)) and not _TR_BAD.search(t)
    if ok:
        official = any(w in n["title"].lower() for w in _TR_OFFICIAL)
        n["tag"] = "⚡️ RASMAN" if official else "🚨"
    return ok

# ---------- Rasmga kanal emblemasi (tepada, kichik) ----------
LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "logo.png")

def watermark(img_bytes):
    """Rasm yuqori o'ng burchagiga kichik kanal emblemasi qo'yadi. JPEG baytlarini qaytaradi."""
    from io import BytesIO
    from PIL import Image
    im = Image.open(BytesIO(img_bytes)).convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, int(im.height * 1600 / im.width)))
    logo = Image.open(LOGO_PATH).convert("RGBA")
    size = max(48, int(im.width * 0.09))
    logo = logo.resize((size, size), Image.LANCZOS)
    m = max(10, int(im.width * 0.02))
    im.paste(logo, (im.width - size - m, m), logo)
    out = BytesIO(); im.save(out, "JPEG", quality=90)
    return out.getvalue()

def send_news_wm(chat_id, text, image, **extra):
    """Rasm (emblema bilan) + matn sarlavha ostida. Muvaffaqiyatsiz bo'lsa — oddiy send_news."""
    try:
        plain = re.sub(r'^<a href="[^"]*">&#8203;</a>', "", text)
        r = None
        for _try in range(4):  # vaqtincha "Connection reset" bo'lsa rasmsiz matn yubormaymiz — qayta urinamiz
            try:
                r = requests.get(image, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
                r.raise_for_status()
                break
            except Exception as e:
                print("rasm yuklash xato:", repr(e)[:100])
                r = None
                time.sleep(2 + _try * 2)
        if r is None:
            raise RuntimeError("rasm yuklanmadi")
        data = {"chat_id": chat_id, "caption": plain[:1024], "parse_mode": "HTML"}
        if "reply_markup" in extra:
            data["reply_markup"] = json.dumps(extra["reply_markup"])
        resp = requests.post(TG + "sendPhoto", data=data, files={"photo": ("n.jpg", watermark(r.content))}, timeout=60)
        print("sendPhoto(wm)", resp.status_code, resp.text[:100])
        if resp.ok:
            return resp.json()
    except Exception as e:
        print("WM xato:", repr(e)[:150])
    return send_news(chat_id, text, image, **extra)

# ---------- Telegram-kanallardan (t.me/s/...) qisqa yangiliklar: tarjima + rasm + "Kanalga" ----------
TG_SOURCES = ["fabrizio_transfery", "seredniaki_epl", "eseredniaki", "seredniaki_seriea"]
TG_DIRECT = {"fabrizio_transfery"}  # bu kanaldan postlar tarjima qilinib TO'G'RIDAN-TO'G'RI kanalga chiqadi (tasdiqsiz)
TG_PER_RUN = 3   # har bir kanaldan bir yurishda nechta
TG_MAX_TOTAL = 6  # barcha kanallardan jami
_TG_AD = re.compile(r"roobet|ставк|реклам|промокод|казино|бонус|подписывайтесь|подпишись|подписаться|подписывайся|t\.me/|@\w+|1xbet|melbet|1win|букмекер|фрибет|betting|casino|мостбет|pin-?up|👉|👇|⬇|середняк|фабрицио \||[a-zа-яё0-9]+_[a-zа-яё0-9_]+|наш чат|в чате|чат канала|наш канал|играть на|фриспин|бездеп|mellstroy|веб-сайт|регистрац|депозит|\\bbet\\b|\\d+\\s*%\\s*(?:бонус|кэшбэк)", re.I)

def read_tg_channel(name):
    try:
        r = requests.get(f"https://t.me/s/{name}", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
    except Exception as e:
        print("TG", name, "xato:", e)
        return []
    out = []
    for p in r.text.split("tgme_widget_message_wrap js-widget_message_wrap")[1:]:
        post = re.search(r'data-post="([^"]+)"', p)
        txt = re.search(r'tgme_widget_message_text js-message_text[^>]*>(.*?)</div>', p, re.S)
        if not post or not txt:
            continue
        photo = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", p)
        dt = re.search(r'<time datetime="([^"]+)"', p)
        t = re.sub(r"<br\s*/?>", "\n", txt.group(1))
        t = html.unescape(re.sub(r"<[^>]+>", "", t))
        lines = [ln.strip() for ln in t.split("\n")]
        lines = [ln for ln in lines if not _TG_AD.search(ln)]
        t = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        vid = re.search(r'<video[^>]+src="([^"]+)"', p)
        has_media = bool(photo or vid)
        if len(t) < (4 if has_media else 15):
            continue
        try:
            d = datetime.fromisoformat(dt.group(1)) if dt else None
        except Exception:
            d = None
        out.append({"key": "t" + hashlib.md5(post.group(1).encode()).hexdigest()[:10], "text": t,
                    "image": photo.group(1) if photo else "", "video": vid.group(1) if vid else "", "dt": d, "src": name})
    out.sort(key=lambda x: x["dt"] or datetime.min.replace(tzinfo=ZoneInfo("UTC")))
    return out

def send_tg(chat_id, text, image, video="", **extra):
    """Telegram-kanal posti: video bo'lsa video, rasm bo'lsa emblemali rasm, aks holda matn."""
    if video:
        data = {"chat_id": chat_id, "video": video, "caption": re.sub(r'^<a href="[^"]*">&#8203;</a>', "", text)[:1024],
                "parse_mode": "HTML", "supports_streaming": True}
        data.update(extra)
        r = tg("sendVideo", **data)
        if r.get("ok"):
            return r
        # URL orqali olmasa — o'zimiz yuklab, qayta yuboramiz
        try:
            f = requests.get(video, timeout=90, headers={"User-Agent": "Mozilla/5.0"})
            f.raise_for_status()
            d2 = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if k != "video"}
            resp = requests.post(TG + "sendVideo", data=d2, files={"video": ("v.mp4", f.content)}, timeout=180)
            print("sendVideo(upload)", resp.status_code, resp.text[:100])
            if resp.ok:
                return resp.json()
        except Exception as e:
            print("VIDEO xato:", repr(e)[:150])
    if image:
        return send_news_wm(chat_id, text, image, **extra)
    return send_news(chat_id, text, "", **extra)

def offer_tg(s):
    seen = s.setdefault("tg_seen", [])
    first = not s.get("tg_init")
    first_src = set(s.get("tg_init_src", []))
    total = 0
    for name in TG_SOURCES:
        posts = read_tg_channel(name)
        new = [x for x in posts if x["key"] not in seen]
        if name not in first_src:  # bu kanalda birinchi marta: oxirgi 2 tasini yuboramiz, qolganini eslab qolamiz
            seen += [x["key"] for x in new[:-2]]
            new = new[-2:]
            first_src.add(name)
        for x in new[:TG_PER_RUN]:
            if total >= TG_MAX_TOTAL:
                break
            total += 1
            tr = tarjima(x["text"])
            lines = tr.split("\n")
            body = f"<b>{html.escape(lines[0], quote=False)}</b>"
            if len(lines) > 1:
                body += "\n" + html.escape("\n".join(lines[1:]).strip(), quote=False)
            text = body.strip() + "\n\n" + _channel_footer()
            if name in TG_DIRECT and len(x["text"]) >= 40 and len(lines) > 1:  # matni to'liq bo'lsa — to'g'ridan-to'g'ri
                ok = send_tg(CHANNEL_ID, text, x["image"], x["video"])
                if ok and not (isinstance(ok, dict) and ok.get("ok") is False):
                    if GROUP_ID:
                        send_tg(GROUP_ID, text, x["image"], x["video"])
                    seen.append(x["key"])
                    print("TG DIRECT:", name, x["key"])
                    continue
            send_tg(ADMIN_ID, text, x["image"], x["video"],
                reply_markup={"inline_keyboard": [[{"text": "✅ Kanalga", "callback_data": f"pub:{x['key']}"},
                                                   {"text": "❌ Kerak emas", "callback_data": f"skip:{x['key']}"}]]})
            s["offered"][x["key"]] = {"text": text, "image": x["image"], "video_file": x["video"], "news": True, "tg": True}
            seen.append(x["key"])
    s["tg_init"] = True
    s["tg_init_src"] = sorted(first_src)
    s["tg_seen"] = seen[-1500:]

ESPNFC_ENABLED = True       # ESPN FC (YouTube): faqat yangi (24 soat) qisqa roliklar, senga tugma bilan keladi
ESPNFC_MAX_AGE_H = 24
ESPNFC_MAX_SEC = 300        # 5 daqiqadan uzun dasturlar/podkastlar kerak emas
ESPNFC_PER_RUN = 2

def _iso_sec(d):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", d or "")
    if not m:
        return 10**9
    h, mi, se = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + se

def offer_espnfc(s):
    if not ESPNFC_ENABLED:
        return
    cid = s.get("espnfc_id")
    if not cid:
        try:
            r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                             params={"key": YT_KEY, "part": "snippet", "forHandle": "@ESPNFC"}, timeout=30).json()
            its = r.get("items", [])
            cid = its[0]["id"] if its else None
            print("YT CHANNEL ESPNFC ->", cid)
        except Exception as e:
            print("ESPNFC kanal xato:", e)
        if not cid:
            return
        s["espnfc_id"] = cid
    seen = s.setdefault("espnfc_seen", [])
    now = datetime.now(timezone.utc)
    fresh = []
    for title, pub, vid in uploads(cid):
        try:
            age = (now - datetime.fromisoformat(pub.replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:
            continue
        if age > ESPNFC_MAX_AGE_H or vid in seen:
            continue
        fresh.append((title, vid))
    if not fresh:
        return
    try:  # davomiylik bo'yicha filtr (faqat qisqa roliklar)
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                         params={"key": YT_KEY, "part": "contentDetails", "id": ",".join(v for _, v in fresh[:50])}).json()
        dur = {it["id"]: _iso_sec(it["contentDetails"].get("duration")) for it in r.get("items", [])}
    except Exception as e:
        print("ESPNFC davomiylik xato:", e)
        return
    sent_n = 0
    for title, vid in fresh:
        if sent_n >= ESPNFC_PER_RUN:
            break
        if dur.get(vid, 10**9) > ESPNFC_MAX_SEC:
            seen.append(vid)
            continue
        key = "y" + hashlib.md5(vid.encode()).hexdigest()[:10]
        url = f"https://youtu.be/{vid}"
        t = f"🎬 <b>{html.escape(tarjima(title), quote=False)}</b>\n\n{_channel_footer()}"
        r = send_news(ADMIN_ID, t, url,
                      reply_markup={"inline_keyboard": [[{"text": "✅ Kanalga", "callback_data": f"pub:{key}"},
                                                         {"text": "❌ Kerak emas", "callback_data": f"skip:{key}"}]]})
        s["offered"][key] = {"text": t, "image": url, "news": True, "wm": False}
        seen.append(vid)
        sent_n += 1
    s["espnfc_seen"] = seen[-300:]

def offer_news(s):
    _offer(s, FEEDS, "news_init", NEWS_PER_RUN, foreign=False)
    if FOREIGN_ENABLED:
        _offer(s, FOREIGN_FEEDS, "foreign_init", FOREIGN_PER_RUN, foreign=True)
    offer_espnfc(s)
    if ESPN_ENABLED:
        s.setdefault("espn_init", True)  # birinchi marta eski yangiliklarni "eslab qolish" emas — bugungilari darrov keladi
        _offer(s, ESPN_FEEDS, "espn_init", ESPN_PER_RUN, foreign=True)
    offer_tg(s)
    if TRANSFERS_ENABLED:
        _offer(s, FOREIGN_FEEDS, "transfer_init", TRANSFER_PER_RUN, foreign=True, flt=is_transfer)

def _offer(s, feeds, init_key, per_run, foreign, flt=None):
    seen = s.setdefault("news_seen", [])
    first_run = not s.get(init_key)
    all_news = []
    for name, url in feeds.items():
        all_news += [n for n in read_feed(name, url) if (flt(n) if flt else is_football(n))]
    now = datetime.now(TASHKENT)
    fresh = []
    for n in all_news:
        key = "n" + hashlib.md5(n["link"].encode()).hexdigest()[:10]
        if key in seen or any(f["key"] == key for f in fresh):
            continue
        if not n["dt"]:
            continue  # sanasi noma'lum — eski bo'lishi mumkin
        if TEST:
            if now - n["dt"] > timedelta(days=7):
                continue
        elif n["dt"].astimezone(TASHKENT).date() != now.date():
            continue  # faqat bugungi yangiliklar
        n["key"] = key
        fresh.append(n)
    if first_run and not TEST:
        # Birinchi ishga tushishda eski yangiliklarni yubormaymiz, faqat eslab qolamiz
        seen += [n["key"] for n in fresh]
        s[init_key] = True
        print("NEWS: birinchi ishga tushish,", len(fresh), "ta yangilik eslab qolindi")
        return
    for n in fresh[:2 if TEST else per_run]:
        if foreign:
            n["title"], n["desc"] = tarjima(n["title"]), tarjima(n["desc"])
            n["full"] = n["desc"]  # qisqa matn: sahifadan ingliz tilidagi to'liq matnni olmaymiz
        t, image = news_text(n)
        if t is None:  # uzun — tashlamaymiz, o'tkazib yuboramiz
            seen.append(n["key"])
            continue
        wm = bool(image) and "youtu" not in image
        (send_news_wm if wm else send_news)(ADMIN_ID, t, image,
                  reply_markup={"inline_keyboard": [[{"text": "✅ Kanalga", "callback_data": f"pub:{n['key']}"},
                                                     {"text": "❌ Kerak emas", "callback_data": f"skip:{n['key']}"}]]})
        s["offered"][n["key"]] = {"text": t, "image": image, "news": True, "wm": wm}
        seen.append(n["key"])
    s[init_key] = True
    s["news_seen"] = seen[-2000:]

_chan_user = {}
def _channel_username():
    """Kanal @username (t.me orqali oldindan ko'rinishni tekshirish uchun)."""
    if "u" not in _chan_user:
        u = ""
        try:
            u = (tg("getChat", chat_id=CHANNEL_ID).get("result") or {}).get("username", "") or ""
        except Exception as e:
            print("getChat xato:", e)
        _chan_user["u"] = u
    return _chan_user["u"]

def _has_preview(mid):
    """Kanal ommaviy bo'lsa — t.me orqali xabarda havola kartochkasi (video) bor-yo'qligini tekshiradi.
    Tekshirib bo'lmasa True qaytaradi (keraksiz qayta yuborishlar bo'lmasin)."""
    u = _channel_username()
    if not u:
        return True
    try:
        r = requests.get(f"https://t.me/{u}/{mid}?embed=1&mode=tme", timeout=20)
        if r.status_code != 200 or "tgme_widget_message" not in r.text:
            return True
        return "link_preview" in r.text
    except Exception as e:
        print("PREVIEW CHECK xato:", e)
        return True

def alt_url(url):
    """Telegram muvaffaqiyatsiz YouTube natijasini URL bo'yicha eslab qoladi (negativ kesh).
    Boshqa ko'rinishdagi havola (youtu.be + noyob parametr) yangi so'rov qildiradi."""
    m = re.search(r"(?:[?&]v=|youtu\.be/)([\w-]{11})", url)
    if not m:
        return url
    return f"https://youtu.be/{m.group(1)}?si={hashlib.md5((url + str(time.time())).encode()).hexdigest()[:12]}"

def _post_review(m_id, t, url, s):
    """Sharhni kanalga yuboradi va video kartochkasi chiqqanini tekshiradi: chiqmasa xabarni o'chirib,
    boshqa ko'rinishdagi havola bilan qayta yuboradi (3 martagacha). Keyin guruhga."""
    cur = url
    mid = None
    ok_prev = False
    for attempt in range(3):
        r = send_news(CHANNEL_ID, t, cur)
        if not r.get("ok"):
            return None
        mid = r["result"]["message_id"]
        time.sleep(12)
        if _has_preview(mid):
            ok_prev = True
            break
        print("PREVIEW YO'Q, qayta uriniladi:", m_id, attempt + 1)
        tg("deleteMessage", chat_id=CHANNEL_ID, message_id=mid)  # videosiz (faqat matn) post kanalda qolmasin
        mid = None
        if attempt < 2:
            cur = alt_url(url)
            time.sleep(5)
    if not mid:
        return None  # keyingi ishga tushirishda yana uriniladi
    posted = [(CHANNEL_ID, mid)]
    if GROUP_ID:
        g = send_news(GROUP_ID, t, cur)
        if g.get("ok"):
            posted.append((GROUP_ID, g["result"]["message_id"]))
    return posted

def offer_new(s):
    now = datetime.now(TASHKENT)
    resolve_channels(s)
    videos = s.setdefault("videos", {})
    sent = 0
    # Qo'lda o'chirish: state["delete_msgs"] = [message_id, ...] — oldindan ko'rinishi chiqmagan eski postlar
    for mid_ in list(s.pop("delete_msgs", []) or []):
        tg("deleteMessage", chat_id=CHANNEL_ID, message_id=mid_)
    # Qo'lda qayta yuborish: state["repost"] = [match_id, ...] — oldindan ko'rinishi chiqmay qolgan sharhlar
    for mid_ in list(s.pop("repost", []) or []):
        o = s["offered"].get(mid_)
        if not o or not o.get("video"):
            continue
        url = o["video"]
        t = text_from_offer(o["text"])
        posted = _post_review(mid_, t, url, s)
        if posted:
            time.sleep(8)
    for m in finished_matches():
        if TEST and sent >= 2:
            break
        if (m["id"] in videos or m["id"] in s["offered"]) and not TEST:
            continue
        if now - m["end"] > timedelta(days=8 if TEST else 1):
            continue
        if not channels_for(s, m["code"]):
            continue
        tries = s.setdefault("tries", {})
        if tries.get(m["id"], 0) >= MAX_TRIES and not TEST:
            continue
        tries[m["id"]] = tries.get(m["id"], 0) + 1
        url = find_video(m, s)
        if not url:
            continue
        t = text(m, url)
        # Tasdiqsiz: sharh to'g'ridan-to'g'ri kanalga (va guruhga) chiqadi, video Telegramning o'zida o'ynaydi
        posted = _post_review(m["id"], t, url, s)
        if not posted:
            continue  # keyingi ishga tushirishda qayta uriniladi
        videos[m["id"]] = url  # jadvallarda "Obzor" havolasi sifatida ham ishlatiladi
        s["offered"][m["id"]] = {"text": t, "video": url, "done": "published"}
        sent += 1
        time.sleep(8)  # sharhlar orasida pauza: hammasi bir soniyada chiqmasin

def text_from_offer(t):
    """Saqlangan matndan ko'rinmas havolani olib tashlaydi (send_news uni o'zi qo'shadi)."""
    return re.sub(r'^<a href="[^"]*">(?:&#8203;|&#8288;)</a>', "", t)

def send_news_text(t, url):
    """send_news yuboradigan aniq matn (ko'rinmas havola bilan)."""
    return f'<a href="{html.escape(url)}">&#8203;</a>' + t if url not in t else t

if __name__ == "__main__":
    import traceback
    s = load()
    # ONLY_BUTTONS=1 — только обработать нажатия кнопок (быстро, без YouTube и новостей)
    if os.environ.get("ONLY_BUTTONS") == "1":
        # tugmalar har daqiqa; Telegram-kanallar (Fabrizio va b.) — har 5 daqiqada (yengil), 30 daqiqani kutmasdan
        steps = (handle_buttons, offer_tg) if datetime.now(TASHKENT).minute % 5 == 0 else (handle_buttons,)
    else:
        steps = (handle_buttons, offer_new, offer_news)
    for step in steps:
        try:
            step(s)
        except Exception:
            # Одна ошибка не должна останавливать остальные этапы и сохранение состояния
            print("STEP FAILED:", step.__name__)
            traceback.print_exc()
    save(s)
