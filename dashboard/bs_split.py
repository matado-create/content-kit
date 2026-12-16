#!/usr/bin/env python3
"""Необязательно. Просмотры роликов «новым / подписчикам» из карточек Meta Business Suite -> data/split-history.jsonl.

API по отдельному ролику этого деления не отдает, оно есть только в карточке ролика (Views > Audience).
Без этого шага столбец «Из них новым» и полоска в карточке ролика пустые; доля новых по всему аккаунту
в плитке наверху считается из API и работает и так.

Список карточек, что снять:  python3 bs_split.py --list
Запись (строка на ролик):    echo "НОМЕР_РОЛИКА 2296 2265" | python3 bs_split.py
Порядок чисел: номер ролика (из --list), просмотры новых (Non-follower), просмотры подписчиков (Follower).
Ссылки на карточки собираются из BS_ASSET_ID и BS_BUSINESS_ID в .env; без них --list печатает только номера.
"""
import json
import os
import subprocess
import sys
from datetime import datetime

from conf import DATA, HERE, TZ

OUT = DATA / "split-history.jsonl"
ASSET, BUSINESS = os.environ.get("BS_ASSET_ID"), os.environ.get("BS_BUSINESS_ID")
CARD = (f"https://business.facebook.com/latest/insights/object_insights/?asset_id={ASSET}"
        f"&business_id={BUSINESS}&content_id=") if ASSET and BUSINESS else ""

try:
    reels = {r["mid"]: r for r in json.loads((DATA / "data.json").read_text(encoding="utf-8"))["reels"]}
except (FileNotFoundError, KeyError, ValueError):
    sys.exit("Нет data/data.json с номерами роликов: сначала запусти app.py, чтобы прошел хотя бы один сбор.")

if "--list" in sys.argv:
    # старше трех недель почти не растут; пробные снимаем только первые трое суток
    for mid, r in reels.items():
        if r["age_h"] <= (72 if r["off"] else 21 * 24):
            print(CARD + mid, r["nm"])
    sys.exit()

row, bad = {}, []
for line in sys.stdin.read().splitlines():
    p = line.split()
    if not p:
        continue
    r = reels.get(p[0])
    if not r or len(p) != 3 or not (p[1] + p[2]).isdigit():
        bad.append(f"{line}: нет такого ролика или числа не разобрать")
        continue
    new, fol = int(p[1]), int(p[2])
    # сумма должна сходиться с просмотрами ролика, иначе снята чужая карточка; у Meta бывает отставание
    if r["views"] and r["views"] > 300 and not 0.6 < (new + fol) / r["views"] < 1.5:
        bad.append(f"{r['nm']}: {new}+{fol} не сходится с просмотрами {r['views']}, не записал")
        continue
    row[r["id"]] = [new, fol]
if not row:
    sys.exit("Ничего не записал. " + "; ".join(bad))
t = datetime.now(TZ).replace(tzinfo=None).isoformat(timespec="minutes")
with OUT.open("a", encoding="utf-8") as f:
    f.write(json.dumps({"t": t, "r": row}) + "\n")
for code, (new, fol) in row.items():
    nm = next(r["nm"] for r in reels.values() if r["id"] == code)
    print(f"  {nm}: новым {new}, подписчикам {fol} ({100 * fol / max(1, new + fol):.0f}%)")
print("\n".join(bad))
subprocess.run([sys.executable, str(HERE / "build.py")], cwd=HERE, check=True)
print("Записал и пересобрал страницу.")
