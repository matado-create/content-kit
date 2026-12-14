"""Выдуманные данные, чтобы посмотреть страницу без ключей. Пишет в data-demo/. Зовет app.py --demo."""
import json
import math
import random
from datetime import datetime, timedelta, timezone

from conf import DATA, TZ

random.seed(7)
now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
# название, подача, цель, тема, длина, возраст в часах, потолок просмотров, пропуск %, досмотр %, пересылки %
REELS = [
    ("Письмо шефу", "польза", "охват", "работа", 38, 8, 5200, 24, 51, .8),
    ("Три вкладки", "мысли", "подписки", "привычки", 44, 39, 9100, 22, 49, .4),
    ("Суббота пропала", "истории", "охват", "время", 52, 70, 31000, 18, 58, 1.3),
    ("Курс за 30 тысяч", "польза", "подписки", "деньги", 41, 98, 7400, 31, 42, .6),
    ("Спасибо, но нет", "истории", "охват, подписки", "работа", 57, 150, 14500, 26, 47, .9),
    ("Пятый раз переписал", "мысли", "охват", "привычки", 29, 200, 3900, 44, 33, .5),
    ("Таблица на ночь", "польза", "подписки", "работа", 47, 260, 6100, 29, 40, .7),
]
media, tags, follows = [], {}, {}


def views(cap, h):
    return round(cap * (1 - math.exp(-h / 30))) if h > 0 else 0


for n, (name, topic, goal, about, dur, age, cap, skip, hold, share) in enumerate(REELS):
    code, v = f"demo{n:04d}", views(cap, age)
    reach = round(v * .85)
    media.append({
        "id": str(n), "caption": name, "media_type": "VIDEO", "permalink": f"https://www.instagram.com/reel/{code}/",
        "timestamp": (now - timedelta(hours=age)).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        "comments_count": round(reach * random.uniform(.001, .005)), "comments": [],
        "insights": {"views": v, "reach": reach, "likes": round(reach * .03), "shares": round(reach * share / 100),
                     "saved": round(reach * random.uniform(.004, .011)), "reels_skip_rate": skip,
                     "ig_reels_avg_watch_time": dur * hold * 10}})
    tags[code] = {"name": name, "topic": topic, "goal": goal, "about": about, "dur": dur}
    follows[code] = {"follows": round(reach * random.uniform(.004, .02)), "reach": reach}


def put(name, obj):
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def local(t):
    return t.astimezone(TZ).replace(tzinfo=None).isoformat(timespec="minutes")


for old in DATA.glob("20*.json"):
    old.unlink()
for back, fol in ((24, 1180), (0, 1240)):
    t = now - timedelta(hours=back)
    snap = []
    for m, r in zip(media, REELS):
        if r[5] > back:
            k = views(r[6], r[5] - back) / max(1, views(r[6], r[5]))
            ins = {a: round(b * k) if a in ("views", "reach", "likes", "shares", "saved") else b
                   for a, b in m["insights"].items()}
            snap.append({**m, "insights": ins})
    put(f"{t.astimezone(TZ):%Y-%m-%d}.json", {"taken_at": local(t), "media": snap,
        "profile": {"username": "demo_author", "followers_count": fol, "media_count": len(snap)}})
with open(DATA / "views-history.jsonl", "w", encoding="utf-8") as f:
    for i in range(2 * 270, -1, -1):
        h = i / 2
        row = {f"demo{n:04d}": [views(r[6], r[5] - h)] for n, r in enumerate(REELS) if r[5] - h >= 0}
        if row:
            f.write(json.dumps({"t": local(now - timedelta(hours=h)), "r": row}) + "\n")
put("tags-edit.json", tags)
put("follows.json", {"taken_at": now.isoformat(), "rows": follows})
