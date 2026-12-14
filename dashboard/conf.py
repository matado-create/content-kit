"""Общие настройки: читает .env рядом со скриптами, знает папку данных и часовой пояс."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
if (HERE / ".env").exists():
    for _l in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in _l and not _l.lstrip().startswith("#"):
            _k, _v = _l.split("=", 1)
            if _v.strip():
                os.environ.setdefault(_k.strip(), _v.strip().strip('"'))
DATA = Path(os.environ.get("IG_DATA", HERE / "data"))
DATA.mkdir(parents=True, exist_ok=True)
TZ = ZoneInfo(os.environ.get("DASH_TZ", "Europe/Moscow"))
