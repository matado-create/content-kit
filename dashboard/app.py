#!/usr/bin/env python3
"""Дашборд роликов одной командой: собирает данные каждые 30 минут и показывает страницу.

python3 app.py          боевой режим, нужен .env
python3 app.py --demo   выдуманные данные, ключи не нужны
Страница: http://localhost:8787
"""
import base64
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEMO = "--demo" in sys.argv
if DEMO:
    os.environ["IG_DATA"] = str(Path(__file__).resolve().parent / "data-demo")
from conf import DATA, HERE  # noqa: E402  (после выбора папки данных)

PORT = int(os.environ.get("DASH_PORT", 8787))
PASSWORD = os.environ.get("DASH_PASSWORD", "")
GOALS = ["охват", "подписки", "продажи"]
LOCK = threading.Lock()


def run(script):
    """Скрипт отдельным процессом: его падение не роняет страницу."""
    r = subprocess.run([sys.executable, str(HERE / script)], cwd=HERE)
    return r.returncode == 0


def build():
    with LOCK:
        return run("build.py")


def loop():
    while True:
        if run("ig_stats.py"):
            run("views_log.py")
            if os.environ.get("ANTHROPIC_API_KEY"):
                run("voice_tag.py")
            run("audience.py")
            build()
        else:
            print("Снимок не получился, страница осталась на прошлом. Повтор через 30 минут.")
        time.sleep(1800)


def save_tags(d):
    """Разметка ролика со страницы: название, подача, тема, цель, длина или отметка «не в счет»."""
    path = DATA / "tags-edit.json"
    if isinstance(d.get("pins"), dict):  # куда перетащили строки «Скорости набора»: код ролика → номер места
        pins = {str(k): v for k, v in d["pins"].items()
                if re.fullmatch(r"[A-Za-z0-9_-]{5,40}", str(k)) and isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 500}
        pins = dict(list(pins.items())[:500])
        with LOCK:
            tags = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            tags.pop("_order", None)
            tags["_pins"] = pins
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)
        return
    code = str(d.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,40}", code):
        raise ValueError("плохой код ролика")

    def clean(v):
        return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f<>]", " ", str(v or ""))).strip()[:80]
    path = DATA / "tags-edit.json"
    with LOCK:
        tags = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        was = tags.get(code, {})
        if isinstance(d.get("off"), bool):
            tags[code] = {**was, "off": d["off"]}
        else:
            goal = d.get("goal") if isinstance(d.get("goal"), list) else []
            rec = {"name": clean(d.get("name")), "topic": clean(d.get("topic")).lower(),
                   "about": clean(d.get("about")).lower(), "goal": ", ".join(g for g in GOALS if g in goal)}
            try:
                dur = float(str(d.get("dur") or 0).replace(",", "."))
            except ValueError:
                dur = 0
            if 0 < dur <= 3600:
                rec["dur"] = dur
            if isinstance(was.get("off"), bool):  # пометка «не в счет» или возврат пробного переживает правку
                rec["off"] = was["off"]
            tags[code] = {k: v for k, v in rec.items() if v or k == "off"}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)


class Page(BaseHTTPRequestHandler):
    def allowed(self):
        host = re.sub(r":\d+$", "", self.headers.get("Host", ""))
        if not PASSWORD:  # без пароля отвечаем только этому компьютеру
            if host in ("localhost", "127.0.0.1"):
                return True
            self.send_error(403)
            return False
        try:
            kind, _, val = self.headers.get("Authorization", "").partition(" ")
            got = base64.b64decode(val).partition(b":")[2] if kind == "Basic" else b""
        except ValueError:
            got = b""
        if hmac.compare_digest(got, PASSWORD.encode()):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="dashboard"')
        self.end_headers()
        return False

    def send(self, body, kind, code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return
        path = self.path.split("?")[0]
        # отдаем только три вида файлов: .env и снимки наружу не попадут
        thumb = re.fullmatch(r"/th/([A-Za-z0-9_-]+\.jpg)", path)
        if path == "/":
            f, kind = HERE / "index.html", "text/html; charset=utf-8"
        elif path == "/data.json":
            f, kind = DATA / "data.json", "application/json; charset=utf-8"
        elif thumb:
            f, kind = DATA / "th" / thumb[1], "image/jpeg"
        else:
            return self.send_error(404)
        if not f.exists():
            return self.send_error(404)
        self.send(f.read_bytes(), kind)

    do_HEAD = do_GET

    def do_POST(self):
        if not self.allowed():
            return
        origin = self.headers.get("Origin", "").split("://")[-1]
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != "/ig-tags" or origin != self.headers.get("Host") or not 0 < size <= 16000:
            return self.send_error(403)
        try:
            save_tags(json.loads(self.rfile.read(size)))
        except (ValueError, AttributeError):
            return self.send_error(400)
        build()
        self.send(b'{"ok":true}', "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    if DEMO:
        run("demo.py")
        build()
    else:
        threading.Thread(target=loop, daemon=True).start()
    print(f"Страница: http://localhost:{PORT}", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Page).serve_forever()
    except KeyboardInterrupt:
        pass
