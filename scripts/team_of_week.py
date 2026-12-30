"""Tur terma jamoasi (4-3-3): ESPN o'yin statistikasidan O'ZIMIZ hisoblagan ball bo'yicha.
Hech qanday tashqi reyting nusxalanmaydi: ball = gol, assist, seyv, quruq darvoza, kartochkalar va h.k."""
import html
import requests
from datetime import datetime, timedelta

from PIL import Image, ImageDraw

from post_results import (LEAGUE_STYLE, TASHKENT, DAYS, F, W, get_events, fit_text, channel_info, league_title,
                          paste_logo, send_photo, TEST_MODE)
from standings import TITLES, _paste_player

SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/summary?event={ev}"
FORMATION = {"G": 1, "D": 4, "M": 3, "F": 3}


def _group(abbr):
    a = (abbr or "").upper()
    if a.startswith("G"):
        return "G"
    if a.startswith(("CD", "LB", "RB", "SW", "D", "LWB", "RWB")):
        return "D"
    if a.startswith(("CM", "DM", "AM", "LM", "RM", "M")):
        return "M"
    return "F"


def _score(grp, st, started, won, clean, conceded):
    """Ball: ESPN bergan HAMMA harakatlar — gol, assist, zarba, aniqlik, seyv, faul, ofsayd, kartochka, natija."""
    g = lambda k: float(st.get(k) or 0)
    s = 5.0 + (0.3 if started else 0.0)
    shots, sot = g("totalShots"), g("shotsOnTarget")
    s += g("totalGoals") * 1.6 + g("goalAssists") * 1.0
    s += sot * 0.25 + max(0.0, shots - sot) * 0.05          # zarbalar (o'z darvozasiga yo'nalgani muhimroq)
    s += g("foulsSuffered") * 0.08 - g("foulsCommitted") * 0.08 - g("offsides") * 0.05
    s -= g("ownGoals") * 1.5 + g("redCards") * 2.0 + g("yellowCards") * 0.3
    if grp == "G":
        faced = g("shotsFaced")
        s += g("saves") * 0.35 - g("goalsConceded") * 0.4 + (1.5 if clean else 0)
        if faced >= 3:
            s += (g("saves") / faced - 0.6) * 1.0           # seyvlar foizi
    elif grp == "D":
        s += (1.0 if clean else 0) - 0.15 * conceded
    elif grp == "M" and clean:
        s += 0.3
    if won:
        s += 0.4
    return round(max(0.0, min(10.0, s)), 1)


def round_players(code, now, days=4):
    """So'nggi `days` kundagi tugagan o'yinlar bo'yicha futbolchilar ro'yxati (ball bilan)."""
    out = []
    for i in range(days + 1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        for ev in get_events(code, d):
            try:
                if ev["status"]["type"]["state"] != "post":
                    continue
                comp = ev["competitions"][0]
                cs = {c["homeAway"]: c for c in comp["competitors"]}
                score = {k: int(float(v.get("score") or 0)) for k, v in cs.items()}
                r = requests.get(SUMMARY.format(code=code, ev=ev["id"]), timeout=30)
                r.raise_for_status()
                rosters = r.json().get("rosters", [])
            except Exception as e:
                print("TOTW EVENT ERROR", ev.get("id"), e)
                continue
            for ro in rosters:
                side = ro.get("homeAway")
                if side not in score:
                    continue
                opp = "away" if side == "home" else "home"
                conceded = score[opp]
                won, clean = score[side] > conceded, conceded == 0
                tm = ro.get("team") or {}
                tid = tm.get("id")
                for p in ro.get("roster", []):
                    st = {s["name"]: s.get("value") for s in p.get("stats", [])}
                    started = bool(p.get("starter"))
                    if not started and not (st.get("subIns") or 0):
                        continue
                    a = p.get("athlete") or {}
                    pos = (p.get("position") or {}).get("abbreviation")
                    grp = _group(pos)
                    if (pos or "").upper() == "SUB":          # o'rinbosar: o'rni noma'lum — faqat gol/assist bo'lsa hujumchi
                        if not (st.get("totalGoals") or st.get("goalAssists")):
                            continue
                        grp = "F"
                    out.append({"name": a.get("shortName") or a.get("displayName") or "?", "group": grp,
                                "team": tm.get("displayName") or "", "logo": f"https://a.espncdn.com/i/teamlogos/soccer/500/{tid}.png",
                                "score": _score(grp, st, started, won, clean, conceded),
                                "goals": int(st.get("totalGoals") or 0), "assists": int(st.get("goalAssists") or 0),
                                "saves": int(st.get("saves") or 0), "ev": ev["id"], "id": a.get("id")})
    return out


def pick_xi(players):
    best = {}
    for p in players:  # bitta futbolchi bir nechta o'yin o'ynasa — eng yaxshisi
        k = p["id"] or p["name"]
        if k not in best or p["score"] > best[k]["score"]:
            best[k] = p
    pool = sorted(best.values(), key=lambda p: -p["score"])
    xi, used = [], set()
    for grp, n in FORMATION.items():
        pick = [p for p in pool if p["group"] == grp][:n]
        if len(pick) < n:
            return []
        xi += pick
    return xi


def make_totw_image(code, xi, now):
    height = 1500
    dark, accent = LEAGUE_STYLE.get(code, ((10, 40, 70), (75, 150, 220)))
    img = Image.new("RGBA", (W, height), dark + (255,))
    d = ImageDraw.Draw(img, "RGBA")
    for yy in range(height):
        k = yy / (height - 1)
        d.line((0, yy, W, yy), fill=(int(dark[0] * (1 - 0.55 * k)), int(dark[1] * (1 - 0.55 * k)),
                                      int(dark[2] * (1 - 0.55 * k)), 255))
    if not paste_logo(img, 105, 92, 104):
        d.ellipse((55, 42, 155, 142), fill=(10, 72, 112, 130), outline=(70, 185, 240, 230), width=3)
    d.text((185, 55), "FUTBOL OLAMI", font=F(48, True), fill=(245, 250, 255, 255))
    d.text((188, 112), "Futbol haqida hammasi!", font=F(26), fill=(150, 215, 250, 255))
    title, tf = fit_text(d, league_title(TITLES[code]), W - 110, 40, 26)
    d.text((55, 190), title, font=tf, fill=(255, 255, 255, 255))
    d.text((55, 250), "TUR TERMA JAMOASI", font=F(34, True), fill=accent + (255,))
    d.text((W - 55, 262), f"{now.strftime('%d.%m.%Y')} · {DAYS[now.weekday()]}", font=F(24),
           fill=(200, 225, 240, 255), anchor="rm")
    # maydon
    top, bot = 320, 1290
    d.rounded_rectangle((60, top, W - 60, bot), 18, fill=(20, 110, 60, 120), outline=(255, 255, 255, 120), width=3)
    d.line((60, (top + bot) // 2, W - 60, (top + bot) // 2), fill=(255, 255, 255, 90), width=2)
    d.ellipse((W // 2 - 90, (top + bot) // 2 - 90, W // 2 + 90, (top + bot) // 2 + 90), outline=(255, 255, 255, 90), width=2)
    rows = [("F", top + 110), ("M", top + 360), ("D", top + 610), ("G", top + 850)]
    by = {g: [p for p in xi if p["group"] == g] for g in "GDMF"}
    for g, cy in rows:
        pl = by[g]
        n = len(pl)
        for i, p in enumerate(pl):
            cx = int(W * (i + 1) / (n + 1))
            _paste_player(img, p["logo"], p["name"], cx, cy, 104)
            d = ImageDraw.Draw(img, "RGBA")
            sc = f"{p['score']:.1f}"
            d.rounded_rectangle((cx + 28, cy - 62, cx + 88, cy - 30), 10, fill=(255, 190, 40, 255))
            d.text((cx + 58, cy - 46), sc, font=F(24, True), fill=(20, 20, 20, 255), anchor="mm")
            nm, nf = fit_text(d, p["name"], 190, 26, 16)
            d.rounded_rectangle((cx - 98, cy + 58, cx + 98, cy + 92), 8, fill=(255, 255, 255, 235))
            d.text((cx, cy + 75), nm, font=nf, fill=(20, 30, 40, 255), anchor="mm")
            extra = []
            if p["goals"]:
                extra.append(f"⚽{p['goals']}" if False else f"{p['goals']} gol")
            if p["assists"]:
                extra.append(f"{p['assists']} assist")
            if p["saves"] and g == "G":
                extra.append(f"{p['saves']} seyv")
            if extra:
                d.text((cx, cy + 108), " · ".join(extra), font=F(20), fill=(235, 245, 255, 255), anchor="mm")
    fy = bot + 40
    d.text((70, fy + 30), "Ball: gol, assist, seyv, quruq darvoza (o'z hisobimiz)", font=F(24),
           fill=(190, 215, 235, 255), anchor="lm")
    _, handle = channel_info()
    tag = f"Telegram: {handle}" if handle else "Futbol olami  •  Futbol haqida hammasi!"
    d.text((70, fy + 90), tag, font=F(32, True), fill=(110, 205, 255, 255), anchor="lm")
    return img.convert("RGB")


def build(code, now=None):
    now = now or datetime.now(TASHKENT)
    xi = pick_xi(round_players(code, now))
    return (make_totw_image(code, xi, now), xi) if xi else (None, [])
