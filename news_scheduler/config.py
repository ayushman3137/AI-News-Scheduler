import json
import tomllib
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "news.sqlite3"

def load(folder=ROOT / "config"):
    cfg = tomllib.loads((folder / "settings.toml").read_text(encoding="utf-8-sig"))
    feeds = json.loads((folder / "feeds.json").read_text(encoding="utf-8-sig"))
    ZoneInfo(cfg["timezone"])
    if cfg["interval_hours"] != 2 or cfg["lookback_hours"] != 24:
        raise ValueError("Expected two-hour slots and 24-hour window")
    if cfg["delivery_enabled"] != cfg["schedule_enabled"] or (cfg["delivery_enabled"] and cfg.get("transport") != "gmail-self"):
        raise ValueError("Invalid scheduler configuration")
    for key in ("minimum_feeds", "timeout_seconds", "log_bytes", "log_backups"):
        if type(cfg[key]) is not int or cfg[key] < 1:
            raise ValueError(key)
    if len(set(feeds.values())) != len(feeds) or len(feeds) < cfg["minimum_feeds"]:
        raise ValueError("Insufficient unique feeds")
    for name, url in feeds.items():
        parts = urlsplit(url)
        if not name.strip() or parts.scheme != "https" or not parts.hostname or parts.username is not None:
            raise ValueError("Expected named HTTPS feed")
    return cfg, feeds

CFG, FEEDS = load()
