#!/usr/bin/env python3
"""Снимок Инстаграма: профиль, ролики со статистикой, комментарии, по желанию директ.

Запуск: python3 ig_stats.py (обычно его зовет app.py). Ключ в .env: IG_TOKEN, IG_USER_ID.
Снимок пишется в data/ГГГГ-ММ-ДД.json, в git не попадает.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from conf import DATA as OUT, TZ

API = "https://graph.facebook.com/v24.0"
FRESH_N = 30  # статистику заново берем у 30 последних роликов, у старых из прошлого снимка: иначе прогон растет с каждым роликом
MEDIA_METRICS = ["views", "reach", "saved", "shares", "likes", "comments",
                 "total_interactions", "ig_reels_avg_watch_time", "reels_skip_rate",
                 "reposts", "ig_reels_video_view_total_time", "viewers"]


TOKEN, USER = os.environ.get("IG_TOKEN"), os.environ.get("IG_USER_ID")
if not TOKEN or not USER:
    sys.exit("Нет ключа: впиши IG_TOKEN и IG_USER_ID в dashboard/.env")


def get(path, **params):
    params["access_token"] = TOKEN
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    # Meta иногда не отвечает (чаще всего на тяжелый запрос директа):
    # три попытки по 60 секунд, потом ошибка в снимок, а не падение всего сбора
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = json.load(e).get("error", {})
            return {"error": f"{err.get('code')}: {err.get('message')}"}
        except (TimeoutError, urllib.error.URLError, OSError) as e:
            last = type(e).__name__
            time.sleep(5)
    return {"error": f"нет ответа от Meta после трех попыток ({last})"}


def get_all(path, **params):
    """Все страницы списка. Ссылку next не храним: в ней ключ."""
    items, after = [], None
    while True:
        p = dict(params, limit=100)
        if after:
            p["after"] = after
        r = get(path, **p)
        if "error" in r:
            return items, r["error"]
        items += r.get("data", [])
        after = r.get("paging", {}).get("cursors", {}).get("after")
        if not after or "next" not in r.get("paging", {}):
            return items, None


def media_insights(mid):
    """Метрики по одной, чтобы неподдерживаемая не валила остальные."""
    out = {}
    for m in MEDIA_METRICS:
        r = get(f"{mid}/insights", metric=m)
        if "error" in r:
            out.setdefault("_errors", {})[m] = r["error"]
        elif r.get("data"):
            out[m] = r["data"][0]["values"][0]["value"]
    return out


def account_split():
    """Просмотры рилсов всего аккаунта: новые и подписчики, накопленно за текущие и прошлые сутки Инстаграма.
    Его сутки начинаются в полночь по Калифорнии, произвольный отрезок API не режет:
    в ответ попадают сутки, начавшиеся внутри отрезка. Поэтому каждые полчаса пишем накопленное по суткам
    ("days"), а любой отрезок считается разницей записей в views-history.jsonl.
    По отдельному ролику API этого не дает, см. bs_split.py."""
    la = ZoneInfo("America/Los_Angeles")
    now = datetime.now(la)
    days = {}
    for back in (0, 1):
        a = (now - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)
        r = get(f"{USER}/insights", metric="views", period="day", metric_type="total_value",
                breakdown="media_product_type,follow_type",
                since=int(a.timestamp()), until=min(int(a.timestamp()) + 82800, int(now.timestamp())))
        v = [0, 0]  # новые, подписчики
        try:
            for x in r["data"][0]["total_value"]["breakdowns"][0]["results"]:
                kind, who = x["dimension_values"]
                if kind == "REEL" and who in ("NON_FOLLOWER", "FOLLOWER"):
                    v[who == "FOLLOWER"] += x["value"]
        except (KeyError, IndexError):
            continue
        days[f"{a:%Y-%m-%d}"] = v
    if not days:
        return None  # дашборд просто не покажет деление
    return {"new": sum(v[0] for v in days.values()), "fol": sum(v[1] for v in days.values()), "days": days}


def save_thumb(m):
    """Обложка ролика для дашборда, уменьшенная. Ссылка Инстаграма через дни протухает,
    поэтому храним файл у себя (data/th/<код>.jpg). Нужен ffmpeg; без него страница работает без обложек.
    Обложку в Инстаграме меняют и после выхода ролика, поэтому файл старше 6 часов скачиваем заново."""
    url = m.pop("thumbnail_url", None)
    if not url or m.get("media_type") != "VIDEO":
        return
    code = m["permalink"].rstrip("/").split("/")[-1]
    path = OUT / "th" / f"{code}.jpg"
    if path.exists() and datetime.now().timestamp() - path.stat().st_mtime < 6 * 3600:
        return
    path.parent.mkdir(exist_ok=True)
    try:
        raw = path.with_suffix(".src")
        with urllib.request.urlopen(url, timeout=30) as r:
            raw.write_bytes(r.read())
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-vf", "scale=240:-2", "-q:v", "4",
                        str(path)], check=True, timeout=60)
        raw.unlink()
    except Exception as e:  # без обложки страница покажет пустое место, снимок важнее
        print(f"Обложка {code} не скачана: {e.__class__.__name__}")


def snapshot(prev=None):
    snap = {"taken_at": datetime.now(TZ).replace(tzinfo=None).isoformat(timespec="seconds")}
    snap["profile"] = get(USER, fields="username,followers_count,follows_count,media_count")
    snap["split"] = account_split()
    media, err = get_all(f"{USER}/media",
                         fields="id,caption,media_type,timestamp,permalink,like_count,comments_count,thumbnail_url,is_shared_to_feed")
    snap["media_error"] = err
    old = {x["id"]: x.get("insights", {}) for x in (prev or {}).get("media", [])}
    for n, m in enumerate(media):
        # статистику берем только у роликов: у фото половины метрик нет, а запросы съедают лимит
        if m.get("media_type") != "VIDEO":
            m["insights"] = {}
        elif n >= FRESH_N and "reach" in old.get(m["id"], {}):
            m["insights"] = old[m["id"]]
        else:
            m["insights"] = media_insights(m["id"])
        # ответы в ветках приходят вложенными: кладем их в общий список, помечая, на что ответ
        top, _ = get_all(f"{m['id']}/comments",
                         fields="id,text,username,timestamp,like_count,replies{id,text,username,timestamp,like_count}")
        m["comments"] = []
        for c in top:
            reps = (c.pop("replies", None) or {}).get("data", [])
            m["comments"].append(c)
            m["comments"] += [dict(x, parent=c["id"]) for x in reps]
        save_thumb(m)
    snap["media"] = media
    if os.environ.get("IG_DM") != "1":
        return snap
    convs, err = get_all(f"{USER}/conversations", platform="instagram",
                         fields="id,updated_time,participants,messages.limit(100){message,from,created_time}")
    snap["dm_error"] = err
    snap["conversations"] = convs
    return snap


def summary(snap, prev):
    p = snap["profile"]
    lines = [f"@{p.get('username')}: подписчиков {p.get('followers_count')}, публикаций {p.get('media_count')}"]
    if prev:
        d = (p.get("followers_count") or 0) - (prev["profile"].get("followers_count") or 0)
        lines.append(f"подписчики с прошлого снимка ({prev['taken_at'][:16]}): {d:+d}")
    old = {m["id"]: m for m in (prev or {}).get("media", [])}
    lines.append("\nПоследние ролики (просмотры / охват / сохранения / репосты / комментарии):")
    for m in snap["media"][:10]:
        i = m["insights"]
        cap = (m.get("caption") or "").split("\n")[0][:50]
        dv = ""
        if m["id"] in old and "views" in i and "views" in old[m["id"]]["insights"]:
            dv = f" ({i['views'] - old[m['id']]['insights']['views']:+d})"
        lines.append(f"  {m['timestamp'][:10]}  {i.get('views', '—')}{dv} / {i.get('reach', '—')} / "
                     f"{i.get('saved', '—')} / {i.get('shares', '—')} / {m.get('comments_count')}  {cap}")
    old_c = {c["id"] for m in old.values() for c in m.get("comments", [])}
    new_c = [c for m in snap["media"] for c in m["comments"] if c["id"] not in old_c]
    lines.append(f"\nКомментариев всего: {sum(len(m['comments']) for m in snap['media'])}, "
                 f"новых с прошлого снимка: {len(new_c) if prev else '—'}")
    if "conversations" in snap:
        lines.append(f"Переписок в директе: {len(snap['conversations'])}")
    errs = [snap.get("media_error"), snap.get("dm_error")]
    # Ошибки по отдельным метрикам (у фото нет досмотров и т.п.) показываем, только если статистики нет вовсе
    has_views = any("views" in m["insights"] for m in snap["media"] if m.get("media_type") == "VIDEO")
    ins_err = set() if has_views else {e for m in snap["media"] for e in m["insights"].get("_errors", {}).values()}
    for e in [x for x in errs if x] + sorted(ins_err)[:2]:
        lines.append(f"! ошибка API: {e}")
    return "\n".join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    prev_files = sorted(p for p in OUT.glob("20*.json") if p.stem != f"{datetime.now(TZ):%Y-%m-%d}")
    prev = json.loads(prev_files[-1].read_text()) if prev_files else None
    snap = snapshot(prev)
    if "error" in snap["profile"]:
        sys.exit(f"Ключ не работает: {snap['profile']['error']}")
    # неполный ответ не затирает хороший снимок: дашборд останется на прошлом, а служба упадет и это видно
    videos = [m for m in snap["media"] if m.get("media_type") == "VIDEO"]
    no_stats = [m for m in videos if "reach" not in m["insights"]]
    if snap.get("media_error") or not videos or len(no_stats) > len(videos) // 5:
        sys.exit(f"Неполный ответ API, снимок не записан: роликов {len(videos)}, "
                 f"без статистики {len(no_stats)}, ошибка списка: {snap.get('media_error')}")
    path = OUT / f"{datetime.now(TZ):%Y-%m-%d}.json"
    path.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    print(summary(snap, prev))
    print(f"\nСнимок: {path}")


if __name__ == "__main__":
    main()
