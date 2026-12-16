#!/usr/bin/env python3
"""Возраст и пол всей аудитории аккаунта из Instagram API: кто видел ролики в этом месяце и подписчики.

Пишет audience.json в папку данных, его подхватывает build.py (блок «Аудитория» на странице).
Данные меняются медленно: ходим в API не чаще раза в 6 часов. Ключ IG_TOKEN и IG_USER_ID в dashboard/.env.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from conf import DATA, TZ

OUT = DATA / "audience.json"
API = "https://graph.facebook.com/v24.0"
EVERY = 6 * 3600
# подписи в ключах — как на дашборде; this_month: Инстаграм больше не отдает 30 дней для охвата
METRICS = {"reached": "reached_audience_demographics", "followers": "follower_demographics"}


def fetch(token, user, metric):
    q = urllib.parse.urlencode({"metric": metric, "period": "lifetime", "timeframe": "this_month",
                                "breakdown": "age,gender", "metric_type": "total_value", "access_token": token})
    with urllib.request.urlopen(f"{API}/{user}/insights?{q}", timeout=30) as r:
        d = json.load(r)
    res = d["data"][0]["total_value"]["breakdowns"][0]["results"]
    return [[x["dimension_values"][0], x["dimension_values"][1], x["value"]] for x in res]


def main():
    if OUT.exists() and time.time() - OUT.stat().st_mtime < EVERY:
        return
    out = {"at": datetime.now(TZ).strftime("%Y-%m-%dT%H:%M")}
    for key, metric in METRICS.items():
        try:
            out[key] = fetch(os.environ["IG_TOKEN"], os.environ["IG_USER_ID"], metric)
        except (urllib.error.URLError, KeyError, IndexError, ValueError) as err:
            # токен в тексте ошибки не печатаем
            print(f"audience: {metric} не получен: {type(err).__name__}", file=sys.stderr)
            return
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False))
    tmp.replace(OUT)
    print("audience:", {k: sum(v for *_, v in out[k]) for k in METRICS})


if __name__ == "__main__":
    main()
