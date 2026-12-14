#!/usr/bin/env python3
"""Авторазметка комментариев и директа для разделов «Голос аудитории» и «Спрос».

Размечает только новые сообщения, поэтому прогон без новых бесплатный. Нужен ANTHROPIC_API_KEY в .env.
VOICE_ABOUT в .env: одна-две фразы, кто автор и о чем канал. Без этого разметка хуже.
Тексты сообщений уходят в API Anthropic.
"""
import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from conf import DATA

OUT = DATA / "voice-tags.json"
MODEL = os.environ.get("VOICE_MODEL", "claude-haiku-4-5")
BATCH = 40
MAX_PER_RUN = 700  # предохранитель от счета: больше за прогон не шлем, остальное в следующий
DEADLINE = 240  # секунд на разметку за прогон: служба не должна упереться в свои 600 и не дойти до сборки
TRIES = 3  # сообщение, которое модель не взяла трижды, считаем пустым с пометкой err
STATUS = OUT.with_name("voice-status.json")

MOODS = {
    "support": "Поддержка и похвала автору, пожелания удачи",
    "story": "Своя история зрителя: «у меня так же», рассказ о своей работе и решениях",
    "confused": "Не понял, о чем ролик или что от него требуется",
    "about": "Спрашивает про самого автора: чем занят, сколько лет, как пришел к теме",
    "objection": "Возражение или скепсис по сути: «у меня так не работает», «легко говорить»",
    "troll": "Негатив, троллинг, издевка, «это реклама/ГПТ/неправда»",
    "delivery": "Хвалит подачу, голос, внешность, юмор",
    "advice": "Дает автору совет, что делать дальше",
    "request": "Предложение или просьба к автору: сотрудничество, консультация, работа",
    "empty": "Эмодзи, одно слово, отметка друга, смысла нет",
}
DEMAND = {
    "help": "Зритель хочет помощи ДЛЯ СЕБЯ от автора: консультация, совет по его ситуации, наставник, курс, цена, «как к вам попасть»",
    "how": "Зритель спрашивает, как ЕМУ самому что-то сделать: с чего начать, как решиться",
    "fear": "Тревога или сомнение самого зрителя, которое мешает начать: возраст, деньги, семья, «а вдруг не выйдет»",
    "habit": "Что держит самого зрителя на месте: стабильность, зарплата, ипотека, привычка, «жалко бросать», «вернулся обратно»",
    "tried": "Зритель рассказывает, что уже сделал или меняет САМ по теме канала: попробовал, сменил, запустил, начал заново",
    "offer": "Конкретное деловое предложение автору или просьба взять в дело: работа, партнерство, проект, подкаст, встреча, «возьми в команду»",
    "none": "Ничего из перечисленного. Вопросы про самого автора («чем занят») и советы автору — сюда",
}
VERSION = 1  # поменял определения: старая разметка переразмечается

PROMPT = """Ты размечаешь комментарии и сообщения в директ под роликами автора.
Об авторе и канале: {about}

Каждому сообщению поставь:
- mood: одно из {moods}
- demand: одно из {demand}
- pain: если зритель пишет о своей боли, страхе или желании про собственную жизнь, скопируй ОДИН непрерывный кусок
  его текста символ в символ (до 20 слов, ничего не сокращай, не склеивай и не меняй); иначе пустая строка.

Значения mood:
{mood_list}

Значения demand:
{demand_list}

Строгие правила demand:
- Комплимент, пожелание удачи, шутка, ирония, совет автору — всегда none, даже если обращаются к автору лично.
- help только при явной просьбе о помощи, консультации или совете по СВОЕЙ ситуации. Реплика без смысла («поясните», «а дальше?») — none.
- fear только при явном страхе или сомнении зрителя насчет СВОЕЙ перемены. Воодушевление («захотелось попробовать!») — none.
- tried ставь всегда, когда зритель рассказывает о своем собственном шаге или перемене, даже коротко и даже
  если это одновременно история (mood story) или поддержка. Это главный сигнал, не пропускай его.
- habit: зритель называет, что его держит или вернуло назад (зарплата, стабильность, семья, «вернулась обратно»).
- Сообщение по делу не бывает empty: empty только для эмодзи, одного слова, отметки друга.
- offer только когда есть конкретное предложение или просьба взять в дело. «Все лучшее впереди» — none.

Ответь только JSON-массивом без пояснений: [{{"id": "...", "mood": "...", "demand": "...", "pain": "..."}}, ...].
Сообщения:
{items}"""


def collect(snap):
    """Все сообщения зрителей из снимка: комментарии и входящие в директ."""
    me = (snap.get("profile") or {}).get("username")
    items = []
    for m in snap.get("media", []):
        code = m["permalink"].rstrip("/").split("/")[-1]
        for c in m.get("comments") or []:
            if c.get("username") == me:  # свои ответы автора не считаем
                continue
            items.append({"id": "c" + c["id"], "kind": "comment", "text": c.get("text") or "",
                          "user": c.get("username"), "ts": c.get("timestamp"), "reel": code,
                          "likes": c.get("like_count", 0)})
    for conv in snap.get("conversations", []):
        for msg in conv.get("messages", {}).get("data", []):
            who = msg.get("from", {}).get("username")
            if who == me or not (msg.get("message") or "").strip():
                continue  # свои и вложения без текста (ролик, фото, голос, сторис) не размечаем
            items.append({"id": "d" + msg["id"], "kind": "dm", "text": msg.get("message") or "",
                          "user": who, "ts": msg.get("created_time"), "reel": None, "likes": 0})
    return items


def attachments(snap):
    """Сколько входящих в директ без текста: пересланные ролики, фото, голосовые, ответы на сторис."""
    me = (snap.get("profile") or {}).get("username")
    return sum(1 for conv in snap.get("conversations", []) for msg in conv.get("messages", {}).get("data", [])
               if msg.get("from", {}).get("username") != me and not (msg.get("message") or "").strip())


def ask(key, batch):
    lines = "\n".join(json.dumps({"id": str(n), "где": "директ" if it["kind"] == "dm" else "комментарий",
                                  "текст": it["text"][:1200]}, ensure_ascii=False) for n, it in enumerate(batch))
    body = {
        "model": MODEL, "max_tokens": 6000,
        "messages": [{"role": "user", "content": PROMPT.format(
            about=os.environ.get("VOICE_ABOUT", "не указано"),
            moods=", ".join(MOODS), demand=", ".join(DEMAND),
            mood_list="\n".join(f"- {k}: {v}" for k, v in MOODS.items()),
            demand_list="\n".join(f"- {k}: {v}" for k, v in DEMAND.items()),
            items=lines)}],
    }
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.loads(r.read())
    text = "".join(b.get("text", "") for b in resp["content"])
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ValueError("ответ без JSON: " + text[:150])
    res = json.loads(m.group(0))
    for r in res:  # номер в пачке обратно в настоящий id
        n = str(r.get("id", ""))
        r["id"] = batch[int(n)]["id"] if n.isdigit() and int(n) < len(batch) else None
    return res, resp.get("usage", {})


def norm(t):
    return re.sub(r"\s+", " ", t).strip().lower()


def run(key, batch, tags, usage, st, t0):
    """Пачку целиком; не вышло — делим пополам. Сбой не записываем в разметку: сообщение повторится в следующем
    прогоне, и только после TRIES неудач оно становится пустым с пометкой err (страница их считает)."""
    if time.time() - t0 > DEADLINE:
        return
    try:
        res, u = ask(key, batch)
    except urllib.error.HTTPError as e:  # ключ, деньги, лимит: делить пачку бессмысленно, ждем следующий прогон
        st["error"] = f"API {e.code}: {e.read()[:150].decode('utf-8', 'replace')}"
        return
    except Exception as e:
        if len(batch) == 1:
            i = batch[0]["id"]
            st["fails"][i] = st["fails"].get(i, 0) + 1
            st["error"] = f"{e.__class__.__name__}: {str(e)[:150]}"
            if st["fails"][i] >= TRIES:
                tags[i] = {"mood": "empty", "demand": "none", "pain": "", "v": VERSION, "err": True}
            return
        h = len(batch) // 2
        run(key, batch[:h], tags, usage, st, t0)
        run(key, batch[h:], tags, usage, st, t0)
        return
    usage[0] += u.get("input_tokens", 0)
    usage[1] += u.get("output_tokens", 0)
    text = {it["id"]: it["text"] for it in batch}
    for r in res:
        if r.get("id") not in text:
            continue
        pain = (r.get("pain") or "").strip()
        if pain and norm(pain) not in norm(text[r["id"]]):
            pain = ""  # модель пересказала, а нужна дословная фраза
        tags[r["id"]] = {"mood": r.get("mood") if r.get("mood") in MOODS else "empty",
                         "demand": r.get("demand") if r.get("demand") in DEMAND else "none",
                         "pain": pain[:200], "v": VERSION}


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)  # целиком или никак: сборка не прочитает полфайла


def main():
    t0 = time.time()
    snap = json.load(open(sorted(glob.glob(str(DATA / "20*.json")))[-1]))
    tags = json.loads(OUT.read_text()) if OUT.exists() else {}
    st = {"fails": (json.loads(STATUS.read_text()).get("fails", {}) if STATUS.exists() else {}), "error": None}
    items = collect(snap)
    new = [it for it in items if tags.get(it["id"], {}).get("v") != VERSION]
    # без букв и цифр (эмодзи, пустое) модель не нужна
    for it in [x for x in new if not re.search(r"\w", x["text"])]:
        tags[it["id"]] = {"mood": "empty", "demand": "none", "pain": "", "v": VERSION}
    new = [it for it in new if tags.get(it["id"], {}).get("v") != VERSION][:MAX_PER_RUN]
    usage = [0, 0]
    if new:
        key = os.environ["ANTHROPIC_API_KEY"]
        for i in range(0, len(new), BATCH):
            run(key, new[i:i + BATCH], tags, usage, st, t0)
            save(OUT, tags)
            if st["error"] and st["error"].startswith("API"):
                break
    save(OUT, tags)
    ids = {it["id"] for it in items}
    left = sum(1 for it in items if tags.get(it["id"], {}).get("v") != VERSION)
    save(STATUS, {"at": time.strftime("%Y-%m-%dT%H:%M"), "left": left, "error": st["error"],
                  "err": sum(1 for k, v in tags.items() if k in ids and v.get("err")),
                  "fails": {k: v for k, v in st["fails"].items() if k in ids and k not in tags}})
    print(f"voice_tag: новых {len(new)}, не размечено {left}, токены {usage[0]}/{usage[1]}"
          + (f", ошибка: {st['error']}" if st["error"] else ""))


if __name__ == "__main__":
    main()
