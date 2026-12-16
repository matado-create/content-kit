#!/usr/bin/env python3
"""Копит историю просмотров: после каждого снимка дописывает строку в views-history.jsonl.

Инстаграм отдает только текущий итог, поэтому без этого файла скорость набора не посчитать.
Строка: {"t": время, "r": {код: [просмотры, охват, лайки, сохранения, пересылки, комментарии]},
"x": {код: все показатели}, "f": подписчики,
"s": {сутки Инстаграма: [просмотры новым, подписчикам] накопленно по всем рилсам аккаунта}}.
Доля новых за любой отрезок считается разницей записей. Тот же снимок дважды не пишется.
"""
import glob
import json

from conf import DATA
OUT = DATA / "views-history.jsonl"

snap = json.load(open(sorted(glob.glob(str(DATA / "20*.json")))[-1]))
row = {"t": snap["taken_at"][:16], "r": {}, "x": {}, "f": (snap.get("profile") or {}).get("followers_count"),
       "s": (snap.get("split") or {}).get("days")}
for m in snap.get("media", []):
    if m.get("media_type") != "VIDEO":
        continue
    i = m.get("insights") or {}
    if i.get("views") is not None:
        code = m["permalink"].rstrip("/").split("/")[-1]
        row["x"][code] = {k: v for k, v in i.items() if k != "_errors"}
        row["r"][code] = [i["views"], i.get("reach"), i.get("likes"), i.get("saved"),
                          i.get("shares"), i.get("comments")]
lines = OUT.read_text(errors="replace").strip().splitlines() if OUT.exists() and OUT.stat().st_size else []
last_t = None
for line in reversed(lines):  # оборванная строка (сбой при записи) не должна навсегда останавливать запись
    try:
        last_t = json.loads(line)["t"]
        break
    except (ValueError, KeyError, TypeError):
        continue
# Просмотры только растут, но Инстаграм иногда часами отдает 0 по части роликов. Значение меньше уже записанного не пишем: ролик в этой строке пропускается.
top = {}
for line in lines:
    try:
        for k, v in json.loads(line)["r"].items():
            top[k] = max(top.get(k, 0), v[0] or 0)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        continue
bad = [k for k, v in row["r"].items() if v[0] < top.get(k, 0)]
for k in bad:
    del row["r"][k]
    row["x"].pop(k, None)
if bad:
    print(f"views_log: просмотры меньше записанных, пропущены: {', '.join(bad)}")
if row["r"] and last_t != row["t"]:
    tail = OUT.read_bytes()[-1:] if OUT.exists() else b""
    with open(OUT, "a") as f:
        f.write(("\n" if tail and tail != b"\n" else "") + json.dumps(row) + "\n")
    print(f"views_log: {row['t']}, роликов {len(row['r'])}")
