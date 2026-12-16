"""Выдуманные данные, чтобы посмотреть страницу без ключей. Пишет в data-demo/. Зовет app.py --demo."""
import json
import math
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from conf import DATA, TZ

random.seed(7)
now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
# название, подача, цель, тема, длина, возраст в часах, потолок просмотров, пропуск %, досмотр %, пересылки %
# и необязательно False: пробный ролик (Инстаграм не показал его подписчикам), он скрыт из таблиц
REELS = [
    ("Проба: тот же хук короче", "польза", "охват", "работа", 21, 20, 1800, 35, 44, .3, False),
    ("Письмо шефу", "польза", "охват", "работа", 38, 8, 5200, 24, 51, .8),
    ("Три вкладки", "мысли", "подписки", "привычки", 44, 39, 9100, 22, 49, .4),
    ("Суббота пропала", "истории", "охват", "время", 52, 70, 31000, 18, 58, 1.3),
    ("Курс за 30 тысяч", "польза", "подписки", "деньги", 41, 98, 7400, 31, 42, .6),
    ("Спасибо, но нет", "истории", "охват, подписки", "работа", 57, 150, 14500, 26, 47, .9),
    ("Пятый раз переписал", "мысли", "охват", "привычки", 29, 200, 3900, 44, 33, .5),
    ("Таблица на ночь", "польза", "подписки", "работа", 47, 260, 6100, 29, 40, .7),
    ("Проба: без музыки", "истории", "охват", "время", 33, 120, 2400, 38, 41, .4, False),
    ("Отпуск без ноутбука", "истории", "охват", "время", 49, 175, 11200, 21, 52, 1.1),
    ("Сначала самое скучное", "мысли", "подписки", "привычки", 36, 215, 5600, 27, 46, .6),
    ("Счет за кофе", "польза", "охват", "деньги", 31, 240, 8300, 25, 48, .9),
    ("Как я считаю неделю", "польза", "подписки", "время", 54, 266, 4700, 33, 39, .5),
]
REELS = sorted((r if len(r) == 11 else r + (True,) for r in REELS), key=lambda r: r[5])  # новые сверху, как в API
media, tags, follows = [], {}, {}


def views(cap, h):
    return round(cap * (1 - math.exp(-h / 30))) if h > 0 else 0


for n, (name, topic, goal, about, dur, age, cap, skip, hold, share, feed) in enumerate(REELS):
    code, v = f"demo{n:04d}", views(cap, age)
    reach = round(v * .85)
    media.append({
        "id": str(n), "caption": name, "media_type": "VIDEO", "permalink": f"https://www.instagram.com/reel/{code}/",
        "timestamp": (now - timedelta(hours=age)).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        "comments_count": round(reach * random.uniform(.001, .005)), "comments": [], "is_shared_to_feed": feed,
        "insights": {"views": v, "reach": reach, "likes": round(reach * .03), "shares": round(reach * share / 100),
                     "saved": round(reach * random.uniform(.004, .011)), "reels_skip_rate": skip,
                     "ig_reels_avg_watch_time": dur * hold * 10}})
    tags[code] = {"name": name, "topic": topic, "goal": goal, "about": about, "dur": dur}
    follows[code] = {"follows": round(reach * random.uniform(.004, .02)), "reach": reach}


def put(name, obj):
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def local(t):
    return t.astimezone(TZ).replace(tzinfo=None).isoformat(timespec="minutes")


LA = ZoneInfo("America/Los_Angeles")


def total(t):
    """Просмотры всех роликов на момент t."""
    return sum(views(r[6], r[5] - (now - t).total_seconds() / 3600) for r in REELS)


def split_days(t):
    """Как account_split в ig_stats.py: [новым, подписчикам] накопленно за текущие и прошлые сутки Инстаграма."""
    days = {}
    for back in (0, 1):
        a = (t.astimezone(LA) - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)
        v = total(min(t, a + timedelta(hours=24))) - total(a)
        new = round(v * (.68 if back else .61))
        days[f"{a:%Y-%m-%d}"] = [new, v - new]
    return days


def split_snap(t):
    days = split_days(t)
    return {"new": sum(v[0] for v in days.values()), "fol": sum(v[1] for v in days.values()), "days": days}


for old in DATA.glob("20*.json"):
    old.unlink()


def msg(who, text, hours_ago):
    t = now - timedelta(hours=hours_ago)
    return {"message": text, "from": {"username": who, "id": who}, "created_time": t.strftime("%Y-%m-%dT%H:%M:%S+0000")}


# директ: две переписки ждут ответа, в одной последнее слово за автором, одна без текста (репост)
CONVS = [
    {"participants": {"data": []}, "messages": {"data": [
        msg("demo_reader_1", "А где взять ту таблицу из ролика? Скинете ссылку?", 2),
        msg("demo_reader_1", "Привет! Смотрю ваши ролики про неделю", 2.2)]}},
    {"participants": {"data": []}, "messages": {"data": [
        msg("demo_reader_2", "Спасибо, попробую с понедельника", 20),
        msg("demo_author", "Начни с одного дела в день, не с пяти", 21),
        msg("demo_reader_2", "Не получается выкроить утро, все съедает почта", 22)]}},
    {"participants": {"data": []}, "messages": {"data": [
        msg("demo_author", "Рад, что пригодилось", 5), msg("demo_reader_3", "Отличный ролик про кофе", 6)]}},
    {"participants": {"data": []}, "messages": {"data": [msg("demo_reader_4", "", 9)]}},
]

for back, fol in ((24, 1180), (0, 1240)):
    t = now - timedelta(hours=back)
    snap = []
    for m, r in zip(media, REELS):
        if r[5] > back:
            k = views(r[6], r[5] - back) / max(1, views(r[6], r[5]))
            ins = {a: round(b * k) if a in ("views", "reach", "likes", "shares", "saved") else b
                   for a, b in m["insights"].items()}
            snap.append({**m, "insights": ins})
    put(f"{t.astimezone(TZ):%Y-%m-%d}.json", {"taken_at": local(t), "media": snap, "split": split_snap(t),
        "conversations": CONVS if back == 0 else [],
        "profile": {"username": "demo_author", "followers_count": fol, "media_count": len(snap)}})
with open(DATA / "views-history.jsonl", "w", encoding="utf-8") as f:
    for i in range(2 * 270, -1, -1):
        h = i / 2
        row = {f"demo{n:04d}": [views(r[6], r[5] - h)] for n, r in enumerate(REELS) if r[5] - h >= 0}
        if row:
            t = now - timedelta(hours=h)
            f.write(json.dumps({"t": local(t), "r": row, "s": split_days(t)}) + "\n")
# деление по роликам из карточек Business Suite (bs_split.py): два снимка в сутки, отстает от API
with open(DATA / "split-history.jsonl", "w", encoding="utf-8") as f:
    for h in (51, 39, 27, 15, 3):
        row = {}
        for n, r in enumerate(REELS):
            if r[5] - h > 6 and n % 5 != 4:  # у части роликов деления нет: в таблице прочерк
                v = round(views(r[6], r[5] - h - 3))
                new = round(v * (.35 + .1 * (n % 6)))
                row[f"demo{n:04d}"] = [new, v - new]
        f.write(json.dumps({"t": local(now - timedelta(hours=h)), "r": row}) + "\n")
put("tags-edit.json", tags)
# возраст и пол (audience.py): кто видел ролики за месяц и подписчики
AGES = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
put("audience.json", {"at": local(now), **{k: [[a, g, round(n * w * (m if g == "M" else 1 - m if g == "F" else .3))]
    for a, w in zip(AGES, ws) for g in "MFU"] for k, n, m, ws in (
    ("reached", 48000, .62, (.14, .34, .28, .14, .07, .03)), ("followers", 1240, .55, (.08, .26, .33, .2, .09, .04)))}})
put("follows.json", {"taken_at": now.isoformat(), "rows": follows})
