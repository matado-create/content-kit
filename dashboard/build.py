#!/usr/bin/env python3
"""Собирает data/data.json из снимков Инстаграма для страницы.

Берет из папки data: последний снимок ГГГГ-ММ-ДД.json, views-history.jsonl,
follows.json (подписки из Business Suite, руками), tags-edit.json (разметка со страницы),
voice-tags.json (разметка комментариев, если включена).
"""
import json
import os
import re
import statistics
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from conf import DATA as IG, TZ

METRICS = [  # ключ, лучше меньше?
    ("skip", True), ("view", False), ("share", False),
    ("save", False), ("com", False), ("fol", False),
]
FIX = {
    "skip": "Начало: результат или конфликт с первой секунды, без приветствия, первая фраза короче.",
    "view": "Середина провисает: найти место, где уходят, и резать то, что перед ним.",
    "share": "Нет повода переслать: нужна фраза, про которую зритель подумает «это же про Сашу».",
    "save": "Нечего сохранить: дать шаги, список или цифру, к которым хочется вернуться.",
    "com": "Нет повода ответить: закончить вопросом, на который легко ответить из своей жизни.",
    "fol": "Нет причины подписаться: сказать, что будет в следующем выпуске.",
}
GOOD = {
    "skip": "начало держит", "view": "досматривают", "share": "пересылают",
    "save": "сохраняют", "com": "обсуждают", "fol": "подписываются",
}
NAMES = {"skip": "пропуск", "view": "досмотр", "share": "пересылки",
         "save": "сохранения", "com": "комментарии", "fol": "подписки"}


WARN = []  # что сломалось при сборке: страница покажет это наверху


def load(p, default=None):
    """Битый вспомогательный файл не должен замораживать весь дашборд: берем пустое и пишем предупреждение."""
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text())
    except ValueError as e:
        WARN.append(f"Файл {p.name} не читается ({e.__class__.__name__}), собрал без него.")
        return default


def pct(a, b):
    return round(100 * a / b, 2) if b else None


def quart(vals):
    v = sorted(vals)
    if len(v) < 2:
        return v[0], v[0]
    q = statistics.quantiles(v, n=4, method="inclusive")
    return q[0], q[2]


def main():
    snaps = sorted(p for p in IG.glob("20*.json"))
    snap = json.loads(snaps[-1].read_text())
    follows = load(IG / "follows.json", {})
    tags = {}
    edits = load(IG / "tags-edit.json", {})  # разметка со страницы, пишет app.py
    for code, e in (edits or {}).items():
        if code.startswith("_") or not isinstance(e, dict):  # "_pins" — куда перетащили строки «Скорости набора», не разметка ролика
            continue
        t = dict(tags.get(code, {}))
        if e.get("name"):
            nm = e["name"].strip("«»\"' ")
            t["name"], t["short"] = f"«{nm}»", short_name(nm)
        for k in ("topic", "goal", "about", "dur"):  # topic — подача, about — тема (о чем)
            if e.get(k):
                t[k] = e[k]
        if isinstance(e.get("off"), bool):  # true: автор убрал ролик из таблиц; false: вернул пробный в таблицы
            t["off"] = e["off"]
        tags[code] = t
    now = datetime.fromisoformat(snap["taken_at"]).replace(tzinfo=TZ)
    vtags = load(IG / "voice-tags.json", None)
    voice = build_voice(snap, vtags, now, tags) if vtags else {}

    # подписки делим на охват из той же строки Business Suite: оба числа сняты в одну минуту,
    # иначе охват из API растет, а подписки стоят, и сигнал сам ползет вниз
    # просмотры новым и подписчикам по роликам: снимки карточек Business Suite (bs_split.py, необязательно)
    split = {}
    try:
        for line in (IG / "split-history.jsonl").read_text().splitlines():
            row = json.loads(line)
            for code, v in row["r"].items():
                split.setdefault(code, []).append([row["t"], *v])
    except FileNotFoundError:
        pass
    except (ValueError, KeyError) as e:
        WARN.append(f"Деление на новых и подписчиков прочиталось не целиком ({e.__class__.__name__}).")

    reels = []
    for m in snap["media"]:
        if m["media_type"] != "VIDEO":
            continue
        i = m["insights"]
        code = m["permalink"].rstrip("/").split("/")[-1]
        tg = tags.get(code, {})
        pub = datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(TZ)
        age_h = (now - pub).total_seconds() / 3600
        reach = i.get("reach") or 0
        dur = tg.get("dur")
        fr = (follows.get("rows") or {}).get(code, {})
        fol, fol_reach = fr.get("follows"), fr.get("reach")
        # пробный ролик (Инстаграм не показал его подписчикам в ленте) скрыт из таблиц и «обычно»,
        # но его просмотры идут в общие цифры; ручная пометка off в tags-edit.json важнее
        off = tg["off"] if isinstance(tg.get("off"), bool) else m.get("is_shared_to_feed") is False
        reels.append({
            "id": code, "mid": m["id"], "url": m["permalink"],
            "th": f"th/{code}.jpg" if (IG / "th" / f"{code}.jpg").exists() else None,
            "nm": tg.get("name") or f"Ролик {pub:%d.%m}, {pub:%H:%M}",
            "sh": tg.get("short") or f"{pub:%d.%m}",
            "topic": tg.get("topic") or "не размечено",
            "goal": tg.get("goal") or "не размечено",
            "about": tg.get("about") or "не размечено",
            "pub": pub.strftime("%d.%m %H:%M"), "age_h": round(age_h, 1),
            "views": i.get("views"), "reach": reach,
            "skip": i.get("reels_skip_rate"),
            "view": round(100 * i["ig_reels_avg_watch_time"] / 1000 / dur) if dur and i.get("ig_reels_avg_watch_time") else None,
            "avg_s": round(i.get("ig_reels_avg_watch_time", 0) / 1000),
            "dur": round(dur) if dur else None,
            "share": pct(i.get("shares", 0), reach),
            "save": pct(i.get("saved", 0), reach),
            "com": pct(m.get("comments_count", 0), reach),
            "fol": round(1000 * fol / fol_reach, 1) if fol is not None and fol_reach else None,
            "fol_abs": fol,
            "split": split.get(code, []),  # [[когда, новым, подписчикам], ...]
            "comments": m.get("comments_count", 0),
            "in_norm": tg.get("norm", True) and not off,
            "off": off,
        })

    # норма: ролики старше суток, последние 10
    # перезалив того же ролика в норму не идет, иначе он считается дважды
    ripe = [r for r in reels if r["age_h"] >= 24 and r["in_norm"]][:10]
    if not ripe:  # убрали все зрелые ролики: без нормы страница не откроется, считаем по всем
        ripe = [r for r in reels if r["age_h"] >= 24][:10]
    norms = {}
    for k, inv in METRICS:
        vals = [r[k] for r in ripe if r[k] is not None]
        if not vals:
            continue
        lo, hi = quart(vals)
        norms[k] = {"norm": round(statistics.median(vals), 2), "lo": round(lo, 2), "hi": round(hi, 2), "n": len(vals)}

    def status(r, k):
        n = norms.get(k)
        v = r.get(k)
        if not n or v is None:
            return None, None
        inv = dict(METRICS)[k]
        ratio = v / n["norm"] if n["norm"] else None
        if inv:
            st = "up" if v < n["lo"] else "down" if v > n["hi"] else "mid"
        else:
            st = "up" if v > n["hi"] else "down" if v < n["lo"] else "mid"
        return st, ratio

    order = ["skip", "share", "view", "fol", "com", "save"]  # по важности: начало, пересылки, досмотр, подписки
    for r in reels:
        sts = {}
        for k, _ in METRICS:
            st, ratio = status(r, k)
            sts[k] = {"st": st, "x": round(ratio, 2) if ratio else None}
        r["st"] = sts
        verdict(r, norms, order)
        if r["age_h"] < 12:
            r["fix"] = f"Рано: ролику {round(r['age_h'])} ч, первый срез через {max(1, round(12 - r['age_h']))} ч."
            continue
        bad = [k for k in order if sts[k]["st"] == "down"]
        good = [k for k, _ in METRICS if sts[k]["st"] == "up"]
        parts = []
        if good:
            parts.append("Сильно: " + ", ".join(GOOD[k] for k in good) + ".")
        if bad:
            parts.append(FIX[bad[0]])
        if not parts:
            parts.append("В пределах нормы по всем сигналам." if not r["missing"] else "Слабых сигналов нет.")
        if r["missing"]:
            parts.append("Нет данных: " + ", ".join(NAMES[k] for k in r["missing"]) + ".")
        r["fix"] = ("Предварительно, " + str(round(r["age_h"])) + " ч. " if r["age_h"] < 24 else "") + " ".join(parts)

    shown = [r for r in reels if not r["off"]] or reels
    latest = next((r for r in shown if r["age_h"] >= 12), shown[0])
    fresh = [r for r in shown if r["age_h"] < 12]
    head, edit, why, focus = latest["head"], latest["edit"], latest["why"], latest["focus"]

    prof = snap["profile"]
    prev = sorted(IG.glob("20*.json"))
    prev_f = json.loads(prev[-2].read_text())["profile"].get("followers_count") if len(prev) > 1 else None
    dms = snap.get("conversations")  # None: директ не собираем

    def totals(sn):
        """Сумма просмотров и охвата по всем роликам снимка (охват сложен по роликам, не уникальные люди)."""
        v = [m.get("insights") or {} for m in sn["media"] if m["media_type"] == "VIDEO"]
        return sum(i.get("views") or 0 for i in v), sum(i.get("reach") or 0 for i in v)
    views_t, reach_t = totals(snap)
    psnap = json.loads(prev[-2].read_text()) if len(prev) > 1 else None
    pv, pr = totals(psnap) if psnap else (None, None)
    reels_prev = sum(m["media_type"] == "VIDEO" for m in psnap["media"]) if psnap else None
    try:  # блок скорости не должен ронять весь дашборд
        speed = build_speed(snap, reels, now)
    except Exception as e:
        speed = []
        WARN.append(f"Скорость набора не посчиталась ({e.__class__.__name__}): блок скрыт, остальное обновлено.")
    try:
        day = build_day()
    except Exception as e:
        day = None
        WARN.append(f"Просмотры за сутки не посчитались ({e.__class__.__name__}).")
    try:
        split24 = build_split24()
    except Exception as e:
        split24 = None
        WARN.append(f"Доля новых за сутки не посчиталась ({e.__class__.__name__}).")
    try:
        wait = build_wait(snap, prof.get("username"))
    except Exception as e:
        wait = None
        WARN.append(f"Список «Ждут ответа» не посчитался ({e.__class__.__name__}).")
    data = {
        "updated": now.strftime("%d.%m %H:%M"),
        "updated_iso": now.isoformat(timespec="minutes"),
        "built_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "username": prof.get("username"),
        "followers": prof.get("followers_count"),
        "followers_delta": (prof.get("followers_count") - prev_f) if prev_f else None,
        "followers_prev_at": json.loads(prev[-2].read_text())["taken_at"][:16].replace("T", " ") if len(prev) > 1 else None,
        "views_total": views_t, "reach_total": reach_t,
        "views_delta": views_t - pv if pv is not None else None,
        "reach_delta": reach_t - pr if pr is not None else None,
        "reels_delta": len(reels) - reels_prev if reels_prev is not None else None,
        "dm_count": len(dms) if dms is not None else None,
        "wait": wait,
        "comments_total": sum(r["comments"] for r in reels),
        "follows_at": follows.get("taken_at", ""),
        "norms": norms,
        "reels": reels,
        "latest": latest["id"],
        "fresh": [r["id"] for r in fresh],
        "head": head, "edit": edit, "why": why, "focus": focus,
        "voice": voice,
        "audience": load(IG / "audience.json", {}),  # возраст и пол: кто видел за месяц и подписчики (audience.py)
        "speed": speed,
        "pins": (edits or {}).get("_pins") or {},  # ролик → место, куда перетащили строку
        "day": day,
        "split": snap.get("split"), "split24": split24,
        "warn": WARN,
    }
    # пишем во временный файл и подменяем: страница никогда не увидит полфайла
    tmp = IG / "data.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)  # внутри комментарии и, если включен, директ
    tmp.replace(IG / "data.json")
    print(f"data.json: {len(reels)} роликов, норма по {len(ripe)}, подписчиков {data['followers']}")
    print("Вывод:", head, "|", edit)


MOOD_UI = [  # ключ разметки, название группы, что с ней делать
    ("story", "Свои истории: «у меня так же»", "Снять выпуск по истории зрителя: цитаты ниже — готовый материал."),
    ("support", "Поддержка и похвала", "Только счет, выводов не делаем."),
    ("objection", "Возражения и скепсис", "Самое частое возражение — тема ролика-ответа."),
    ("troll", "Негатив и троллинг", "Если повторяется «не верю» — показать доказательство в кадре, без оправданий."),
    ("confused", "Не поняли, о чем ролик", "В конце ролика одна фраза: что зрителю с этого и что сделать."),
    ("advice", "Советуют, что делать дальше", "Собрать советы и ответить на них в одном выпуске."),
    ("delivery", "Хвалят подачу и внешность", "Подача работает: держать интонацию и юмор."),
    ("about", "Спрашивают про тебя", "Частый вопрос про тебя: ответить отдельным выпуском."),
    ("request", "Предложения и запросы", "Кто зовет и куда — в списке «С кем поговорить»."),
]
DEMAND_UI = [  # ключ, название, пояснение
    ("help", "Просят помощи для себя", "консультация, совет по своей ситуации, обучение"),
    ("how", "Спрашивают, как начать", "с чего начать, как найти дело, как решиться"),
    ("fear", "Боятся и сомневаются", "возраст, деньги, семья, «а вдруг не выйдет»"),
    ("habit", "Держит привычка", "стабильность, зарплата, «жалко бросать»"),
    ("tried", "Уже пробуют сами", "ушли, запустили, сейчас в переменах"),
    ("offer", "Зовут в дело", "работа, партнерство, подкаст, проект, «возьми в команду»"),
]


LINK = re.compile(r"(https?://|www\.)\S+", re.I)


def build_wait(snap, me):
    """Переписки, где последнее слово не за автором: кому надо ответить. None, если директ не собрался."""
    if snap.get("dm_error") or not me:
        return None
    items, silent = [], 0
    for c in snap.get("conversations", []):
        names = {p.get("id"): p.get("username") for p in (c.get("participants") or {}).get("data", [])}
        # API отдает от новых к старым; разворачиваем до сортировки, чтобы при равной секунде новее оставалось позже
        ms = sorted(reversed((c.get("messages") or {}).get("data", [])), key=lambda m: m["created_time"])
        for m in ms:
            f = m.get("from") or {}
            if not f.get("username") and names.get(f.get("id")):
                m["from"] = {**f, "username": names[f.get("id")]}
        if not ms or (ms[-1].get("from") or {}).get("username") == me:
            continue
        run = []
        for m in reversed(ms):
            if (m.get("from") or {}).get("username") == me:
                break
            run.append(m)
        run.reverse()
        text = " ".join((m.get("message") or "").strip() for m in run)
        text = re.sub(r"\s+", " ", LINK.sub("[ссылка]", text)).strip()
        if not text:
            silent += 1  # репост, фото, стикер: отвечать обычно не нужно
            continue
        user = (run[-1].get("from") or {}).get("username") or ""
        items.append({
            "user": user,
            "t": datetime.strptime(run[-1]["created_time"], "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ).isoformat(timespec="minutes"),
            "n": len(run),
            "reply": len(run) < len(ms),  # человек отвечает на сообщение автора (или на автоприветствие)
            "text": text[:300],
        })
    items.sort(key=lambda x: x["t"], reverse=True)
    return {"items": items, "silent": silent}


def build_voice(snap, vtags, now, tags):
    """«Голос аудитории» и «Спрос» из авторазметки voice-tags.json: считается заново при каждой сборке."""
    from voice_tag import collect
    import re
    phone = re.compile(r"(?<![\d.,])\+?[78]?[\s(-]*9\d{2}[\s)\-.]*\d{3}[\s.-]*\d{2}[\s.-]*\d{2}(?!\d)")

    def hide(t):  # чужие телефоны (российские мобильные, с 9 после кода) на странице не показываем
        return phone.sub(lambda m: (" " if m.group()[0].isspace() else "") + "[номер скрыт]", t)
    items = [dict(it, **vtags[it["id"]]) for it in collect(snap) if it["id"] in vtags]
    for it in items:
        it["text"], it["pain"] = hide(it["text"]), hide(it.get("pain") or "")
    day_ago = now - timedelta(hours=24)

    def ts(it):
        try:
            return datetime.fromisoformat(it["ts"].replace("+0000", "+00:00")).astimezone(TZ)
        except (TypeError, ValueError, AttributeError):
            return None
    for it in items:
        it["t"] = ts(it)
        it["new"] = bool(it["t"] and it["t"] >= day_ago)
    items.sort(key=lambda it: it["t"] or now, reverse=True)
    real = [it for it in items if it["mood"] != "empty"]

    def name_of(code):
        return (tags.get(code) or {}).get("name") if code else None

    def quotes(group, k=3):
        """Свежие и содержательные: сначала за сутки, внутри по лайкам; короче 300 знаков."""
        pool = [it for it in group if 8 <= len(it["text"]) <= 300]
        pool.sort(key=lambda it: (it["new"], it.get("likes", 0), it["t"] or now), reverse=True)
        return [it["text"].replace("\n", " ") for it in pool[:k]]

    groups = []
    for key, nm, act in MOOD_UI:
        g = [it for it in real if it["mood"] == key]
        if g:
            groups.append({"name": nm, "n": len(g), "d": sum(it["new"] for it in g), "quotes": quotes(g), "act": act,
                           "quiet": key in ("support", "delivery")})

    def person(it):  # noqa: E306
        return {"user": it["user"], "kind": it["kind"], "text": it["text"][:400], "type": it["demand"],
                "at": it["t"].strftime("%d.%m %H:%M") if it["t"] else "",
                "reel": name_of(it["reel"]), "new": it["new"]}
    # спрос считаем по людям, а не по сообщениям, и по всем сообщениям, а не только «содержательным»:
    # так карточка, список «С кем поговорить», вывод на обзоре и счетчик в меню дают одно и то же число
    by_type = {}
    for it in items:  # от новых к старым: у человека берем последнее сообщение со спросом
        if it["demand"] != "none" and it["user"] not in by_type.setdefault(it["demand"], {}):
            by_type[it["demand"]][it["user"]] = it
    dem = []
    for key, nm, hint in DEMAND_UI:
        g = list(by_type.get(key, {}).values())
        dem.append({"key": key, "name": nm, "hint": hint, "n": len(g), "d": sum(it["new"] for it in g),
                    "quotes": quotes(g, 4)})
    # с кем поговорить: просят помощи, спрашивают как, зовут в дело; один человек — одна строка
    seen, people = set(), []
    for key in ("help", "how", "offer"):
        for it in by_type.get(key, {}).values():
            if it["user"] not in seen:
                seen.add(it["user"])
                people.append(person(it))
    pains = []
    for it in items:
        # фраза о себе: от первого лица и не короче четырех слов, иначе это обрывок
        if (it.get("pain") and it["pain"] not in pains and len(it["pain"].split()) >= 4
                and re.search(r"\b(я|мне|меня|мной|мой|моя|мои|моё|мое|у нас|мы)\b", it["pain"], re.I)):
            pains.append(it["pain"])

    # перекос: сколько комментариев с одного ролика
    by_reel = {}
    for it in items:
        if it["reel"]:
            by_reel[it["reel"]] = by_reel.get(it["reel"], 0) + 1
    top = max(by_reel.items(), key=lambda x: x[1]) if by_reel else (None, 0)
    ncom = sum(1 for it in items if it["kind"] == "comment")
    skew = {"reel": name_of(top[0]) or "один ролик", "n": top[1], "of": ncom,
            "pct": round(100 * top[1] / ncom) if ncom else 0}

    ins = []
    help_n = sum(1 for p in people if p["type"] in ("help", "how"))
    if help_n:
        ins.append({"text": f"{help_n} {plural(help_n, 'человек', 'человека', 'человек')} в списке «С кем поговорить» "
                            f"просят помощи или спрашивают, как начать. С ними первыми говорить о продукте.", "go": "spros"})
    fear = next(d for d in dem if d["key"] == "fear")
    if fear["n"]:
        ins.append({"text": f"{fear['n']} {plural(fear['n'], 'человек пишет', 'человека пишут', 'человек пишут')} о страхе "
                            f"начать. Их фразы годятся в хуки.", "go": "spros"})
    if skew["pct"] >= 50:
        ins.append({"text": f"{skew['pct']}% комментариев с {skew['reel']}: выводы о спросе пока про аудиторию одного ролика.",
                    "go": "spros"})
    ncom_all = sum(1 for it in items if it["kind"] == "comment")
    ndm = sum(1 for it in items if it["kind"] == "dm")
    from voice_tag import attachments
    natt = attachments(snap)
    st = load(IG / "voice-status.json", {}) or {}
    if st.get("left"):
        WARN.append(f"Разметка комментариев отстает: не размечено {st['left']} "
                    f"{plural(st['left'], 'сообщение', 'сообщения', 'сообщений')}"
                    + (f", последняя ошибка: {st['error']}" if st.get("error") else "")
                    + ". «Спрос» и «Голос» показывают не всё.")
    return {
        "att": natt, "err": st.get("err", 0), "left": st.get("left", 0),
        "total": len(items), "real": len(real), "new": sum(it["new"] for it in real),
        "note": f"{ncom_all} комментариев (с ответами в ветках) и {ndm} сообщений в директ с текстом, "
                f"автоматическая разметка моделью Claude при каждом обновлении; "
                f"{natt} {plural(natt, 'вложение', 'вложения', 'вложений')} в директе без текста не размечаются",
        "groups": groups, "demand": dem, "people": people, "pains": pains[:12], "skew": skew,
        "insights": ins,
    }


def build_speed(snap, reels, now):
    """Просмотры каждого ролика по часам жизни, из записей views-history.jsonl. Таблицу считает страница."""
    hist = []
    hp = IG / "views-history.jsonl"
    if hp.exists():
        for line in hp.read_text().splitlines():
            try:
                hist.append(json.loads(line))
            except ValueError:
                continue
    pubs = {m["permalink"].rstrip("/").split("/")[-1]:
            datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(TZ)
            for m in snap["media"] if m["media_type"] == "VIDEO"}
    out = []
    for r in reels:
        pub = pubs.get(r["id"])
        if not pub:
            continue
        pts = {}
        seen = []
        for row in hist:
            try:  # кривая строка истории пропускается, а не роняет сборку
                v = row["r"][r["id"]]
                t = datetime.fromisoformat(row["t"]).replace(tzinfo=TZ)
                views = int(v[0])
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            pts[round((t - pub).total_seconds() / 3600, 2)] = views
            seen.append((t, views))
        age = (now - pub).total_seconds() / 3600
        if r["views"] is not None:
            pts[round(age, 2)] = r["views"]
        pts = sorted([h, v] for h, v in pts.items() if 0 <= h <= age + 0.01)
        if len(pts) > 2:  # старше недели точки по часам не нужны: страница считает их одним отрезком
            pts = [p for p in pts[:-1] if p[0] <= 168] + pts[-1:]
        if not pts or pts[0][0] > 0:
            pts.insert(0, [0, 0])
        ph = None  # «сейчас, в час»: две последние записи сервера не ближе 25 минут
        if len(seen) >= 2:
            t1, v1 = seen[-1]
            for t0, v0 in reversed(seen[:-1]):
                if (t1 - t0).total_seconds() >= 1500:
                    ph = round((v1 - v0) / ((t1 - t0).total_seconds() / 3600))
                    break
        ph_y = None  # тот же отрезок времени ровно сутки назад: «сейчас, в час» против вчера
        if ph is not None:
            a, b = seen_at(seen, t0 - timedelta(hours=24)), seen_at(seen, t1 - timedelta(hours=24))
            if a is not None and b is not None:
                ph_y = round((b - a) / ((t1 - t0).total_seconds() / 3600))
        o = {"id": r["id"], "nm": r["nm"], "pub": r["pub"], "th": r.get("th"), "url": r["url"],
             "age": round(age, 2), "views": r["views"], "pts": pts, "ph": ph, "ph_y": ph_y,
             "base": True, "off": r["off"]}
        out.append(o)
    return out


GAP = timedelta(hours=2)  # дыра в записях длиннее двух часов: через нее не тянем прямую


def seen_at(seen, t):
    """Просмотры на момент t по записям сервера [(время, просмотры)]; None, если t вне записей или в дыре."""
    for ts, vs in seen:  # точное попадание в запись: дыра рядом не мешает
        if ts == t:
            return vs
    for (ta, va), (tb, vb) in zip(seen, seen[1:]):
        if ta <= t <= tb:
            if tb - ta > GAP:
                return None
            return va + (vb - va) * ((t - ta).total_seconds() / ((tb - ta).total_seconds() or 1))
    return None


def build_day():
    """Просмотры всех роликов за последние сутки и за сутки до них, по записям сервера каждые 30 минут.
    Пока записи не покрывают сутки без дыр, отдает окно короче и без сравнения."""
    rows, last = [], {}  # last: ролик выпал из записи — берем его прошлую цифру
    hp = IG / "views-history.jsonl"
    for line in (hp.read_text().splitlines() if hp.exists() else []):
        try:
            row = json.loads(line)
            last.update({k: int(v[0]) for k, v in row["r"].items()})
            rows.append((datetime.fromisoformat(row["t"]).replace(tzinfo=TZ), sum(last.values())))
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    if len(rows) < 2:
        return None
    rows.sort()
    start = len(rows) - 1  # начало последнего отрезка без дыр
    while start > 0 and rows[start][0] - rows[start - 1][0] <= GAP:
        start -= 1
    seen = rows[start:]
    t1, v1 = seen[-1]
    t0 = max(t1 - timedelta(hours=24), seen[0][0])
    d = {"v": round(v1 - seen_at(seen, t0)), "h": round((t1 - t0).total_seconds() / 3600, 1), "prev": None,
         "prev_from": (seen[0][0] + timedelta(hours=48)).strftime("%d.%m %H:%M")}
    a, b = seen_at(seen, t1 - timedelta(hours=48)), seen_at(seen, t1 - timedelta(hours=24))
    if a is not None and b is not None:
        d["prev"] = round(b - a)
    return d


def build_split24():
    """Просмотры новым и подписчикам ровно за последние 24 часа: разница накопленных цифр ("s" в истории).
    None, пока нет записи суточной давности или ответ Инстаграма был неполный: страница покажет долю
    за двое суток Инстаграма из снимка."""
    rows = []
    hp = IG / "views-history.jsonl"
    for line in (hp.read_text().splitlines() if hp.exists() else []):
        try:
            row = json.loads(line)
            if row.get("s"):
                rows.append((datetime.fromisoformat(row["t"]).replace(tzinfo=TZ), row["s"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    if not rows:
        return None
    t1, now_s = rows[-1]
    t0, old_s = min(rows, key=lambda r: abs(r[0] - (t1 - timedelta(hours=24))))
    if abs(t0 - (t1 - timedelta(hours=24))) > timedelta(hours=1) or len(now_s) < 2:
        return None
    out = [0, 0]
    for day, v in now_s.items():
        began = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        if day not in old_s and began < t0 - timedelta(hours=2):
            return None  # сутки уже шли, а записи о них нет: вычитать не из чего
        was = old_s.get(day, [0, 0])
        out = [out[0] + v[0] - was[0], out[1] + v[1] - was[1]]
    return {"new": out[0], "fol": out[1]} if min(out) >= 0 and sum(out) else None


def plural(n, one, few, many):
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many


def short_name(nm):
    """Короткая подпись для графика: первые слова, не длиннее 12 знаков."""
    out = ""
    for w in nm.replace("/", " ").split():
        if len(out) + len(w) + (1 if out else 0) > 12:
            break
        out = f"{out} {w}".strip()
    return out or nm[:11] + "…"


def verdict(r, norms, order):
    """Вывод по одному ролику: заголовок, правка, почему, на каком сигнале фокус."""
    sts = r["st"]
    r["missing"] = [k for k in order if k in norms and r.get(k) is None]
    have = [k for k in order if sts[k]["st"] is not None]
    lb = [k for k in order if sts[k]["st"] == "down"]
    lg = [k for k in order if sts[k]["st"] == "up"]
    pre = f"Предварительно, {round(r['age_h'])} ч: " if r["age_h"] < 24 else ""
    r["weak"] = None
    if r["age_h"] < 12:
        r["head"] = f"Рано судить: ролику {round(r['age_h'])} ч."
        r["edit"] = f"Первый срез через {max(1, round(12 - r['age_h']))} ч, до этого цифры прыгают."
        r["why"] = ""
        r["focus"] = (lb or lg or have or ["share"])[0]
        return
    if len(have) < 3:
        r["head"] = f"Мало данных: пришло {len(have)} из {len(order)} сигналов."
        r["edit"] = "Вывода нет: Инстаграм не отдал статистику. Дождись следующего обновления."
        r["why"] = ""
        r["focus"] = (have or ["share"])[0]
        return
    if lb:
        k = lb[0]
        r["head"] = pre + (f"{GOOD[lg[0]]}, теряем на сигнале «{NAMES[k]}»." if lg
                           else f"теряем на сигнале «{NAMES[k]}».")
        r["edit"] = FIX[k]
        r["why"] = f"{NAMES[k].capitalize()} {fmt(r[k], k)} при норме {fmt(norms[k]['norm'], k)}."
        r["focus"] = r["weak"] = k
    else:
        r["head"] = pre + f"ролик в норме или лучше: {', '.join(GOOD[x] for x in lg) or 'ровно по норме'}."
        r["edit"] = "Повторить устройство этого ролика в следующем выпуске и проверить, держится ли эффект."
        r["why"] = ""
        r["focus"] = (lg or have)[0]
    r["head"] = r["head"][0].upper() + r["head"][1:]
    if r["missing"]:
        r["why"] = (r["why"] + " " if r["why"] else "") + "Нет данных: " + ", ".join(NAMES[k] for k in r["missing"]) + "."


def fmt(v, k):
    if v is None:
        return "—"
    if k == "fol":
        return f"{round(v)} на 1 000"
    d = 0 if k in ("skip", "view") else 2
    return f"{v:.{d}f}".replace(".", ",") + "%"


if __name__ == "__main__":
    main()
