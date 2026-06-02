"""
MHub EXS Unit Release Monitor
Hosted on Render.com — runs 24/7 for free
"""

import json
import time
import logging
import threading
import requests
from datetime import datetime
from pathlib import Path
from flask import Flask, jsonify

# ─────────────────────────────────────────────
#  CONFIGURATION
# ─────────────────────────────────────────────
import os
DISCORD_WEBHOOK_URL   = os.environ.get("DISCORD_WEBHOOK_URL", "YOUR_WEBHOOK_HERE")
CHECK_INTERVAL_SECONDS = int(os.environ.get("CHECK_INTERVAL", 3600))
BASE_URL  = "https://exs.mhub.my"
DATA_FILE = "known_units.json"

# ─────────────────────────────────────────────
#  LOGGING
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)

# ─────────────────────────────────────────────
#  FLASK WEB SERVER (keeps Render alive)
# ─────────────────────────────────────────────
app = Flask(__name__)

# Track bot status for the dashboard
bot_status = {
    "started_at": None,
    "last_check": None,
    "total_checks": 0,
    "total_new_units": 0,
    "projects_monitored": 0,
    "status": "starting"
}

@app.route("/")
def home():
    return f"""
    <html>
    <head>
        <title>MHub Monitor Bot</title>
        <meta http-equiv="refresh" content="60">
        <style>
            body {{ font-family: Arial, sans-serif; background: #1a1a2e; color: #eee; padding: 40px; }}
            h1 {{ color: #00C853; }}
            .card {{ background: #16213e; padding: 20px; border-radius: 10px; margin: 10px 0; }}
            .green {{ color: #00C853; }} .blue {{ color: #2196F3; }}
        </style>
    </head>
    <body>
        <h1>🏠 MHub EXS Unit Monitor</h1>
        <div class="card">
            <p>📡 Status: <span class="green"><b>{bot_status['status'].upper()}</b></span></p>
            <p>🕐 Started: {bot_status['started_at'] or 'N/A'}</p>
            <p>🔄 Last Check: {bot_status['last_check'] or 'Not yet'}</p>
            <p>📊 Total Checks: <span class="blue"><b>{bot_status['total_checks']}</b></span></p>
            <p>🏢 Projects Monitored: <span class="blue"><b>{bot_status['projects_monitored']}</b></span></p>
            <p>🔔 New Units Found: <span class="green"><b>{bot_status['total_new_units']}</b></span></p>
        </div>
        <p style="color:#888; font-size:12px;">Page auto-refreshes every 60 seconds</p>
    </body>
    </html>
    """

@app.route("/status")
def status():
    return jsonify(bot_status)

@app.route("/ping")
def ping():
    return jsonify({"ok": True, "time": datetime.now().isoformat()})

# ─────────────────────────────────────────────
#  MHUB API
# ─────────────────────────────────────────────
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/projects",
})

def fetch_projects() -> list:
    for url in [f"{BASE_URL}/api/v1/projects", f"{BASE_URL}/api/projects", f"{BASE_URL}/v1/projects"]:
        try:
            r = SESSION.get(url, timeout=15)
            if r.status_code == 200:
                data = r.json()
                return data if isinstance(data, list) else data.get("data", [])
        except Exception:
            continue
    return _scrape_projects_from_html()

def _scrape_projects_from_html() -> list:
    import re
    try:
        r = SESSION.get(f"{BASE_URL}/projects", timeout=15)
        r.raise_for_status()
        slugs = re.findall(r'href=["\']\/projects\/([a-z0-9\-]+)["\']', r.text)
        return [{"slug": s, "name": s.replace("-", " ").title()} for s in set(slugs)]
    except Exception as e:
        log.error(f"Scrape failed: {e}")
        return []

def fetch_units_for_project(slug: str) -> list:
    for url in [f"{BASE_URL}/api/v1/projects/{slug}/units", f"{BASE_URL}/api/projects/{slug}/units"]:
        try:
            r = SESSION.get(url, timeout=15)
            if r.status_code == 200:
                data = r.json()
                return data if isinstance(data, list) else data.get("data", [])
        except Exception:
            continue
    return []

def unit_is_available(unit: dict) -> bool:
    status = str(unit.get("status", "")).lower()
    return any(s in status for s in {"available", "released", "open", "for sale", "new"})

def make_unit_key(slug: str, unit: dict) -> str:
    uid = unit.get("id") or unit.get("unit_id") or unit.get("unit_no") or str(unit)
    return f"{slug}::{uid}"

# ─────────────────────────────────────────────
#  LOCAL STATE
# ─────────────────────────────────────────────
def load_known_units() -> dict:
    path = Path(DATA_FILE)
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return {}

def save_known_units(data: dict):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

# ─────────────────────────────────────────────
#  DISCORD
# ─────────────────────────────────────────────
def send_startup_message():
    payload = {
        "username": "MHub Unit Monitor",
        "embeds": [{
            "title": "✅ MHub Monitor Bot is Online!",
            "description": "Running **24/7 on Render.com** — watching all projects on [MHub EXS](https://exs.mhub.my/projects) for new unit releases.",
            "color": 0x2196F3,
            "fields": [
                {"name": "⏱️ Check Interval", "value": f"Every {CHECK_INTERVAL_SECONDS // 60} minute(s)", "inline": True},
                {"name": "☁️ Hosted On", "value": "Render.com (24/7)", "inline": True},
            ],
            "footer": {"text": f"Started at {datetime.now().strftime('%d %b %Y, %I:%M %p')}"}
        }]
    }
    try:
        r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
        r.raise_for_status()
        log.info("✅ Startup message sent to Discord!")
    except Exception as e:
        log.error(f"Startup Discord message failed: {e}")

def format_unit_embed(project_name: str, project_slug: str, unit: dict) -> dict:
    unit_no   = unit.get("unit_no") or unit.get("unit_number") or unit.get("name") or "—"
    floor     = unit.get("floor") or unit.get("level") or unit.get("storey") or "—"
    price     = unit.get("price") or unit.get("selling_price") or "—"
    size      = unit.get("built_up") or unit.get("size") or unit.get("area") or "—"
    status    = unit.get("status") or "Released"
    unit_type = unit.get("type") or unit.get("layout") or ""
    project_url = f"{BASE_URL}/projects/{project_slug}"

    price_str = f"RM {price:,.0f}" if isinstance(price, (int, float)) and price > 0 else (str(price) if price != "—" else "TBA")
    size_str  = f"{size:,.0f} sq ft" if isinstance(size, (int, float)) and size > 0 else (str(size) if size != "—" else "—")

    fields = [
        {"name": "🏢 Unit",         "value": f"`{unit_no}`",       "inline": True},
        {"name": "🏗️ Floor",        "value": str(floor),           "inline": True},
        {"name": "💰 Price",        "value": price_str,            "inline": True},
        {"name": "📐 Size",         "value": size_str,             "inline": True},
        {"name": "📊 Status",       "value": str(status).upper(),  "inline": True},
    ]
    if unit_type:
        fields.append({"name": "🏠 Type", "value": str(unit_type), "inline": True})

    return {
        "title": f"🔔 New Unit Released — {project_name}",
        "description": f"A unit is now available at **{project_name}**!\n[View on MHub EXS]({project_url})",
        "color": 0x00C853,
        "fields": fields,
        "footer": {"text": f"MHub EXS Monitor • {datetime.now().strftime('%d %b %Y, %I:%M %p')}"},
        "url": project_url,
    }

def send_discord_notification(project_name: str, project_slug: str, new_units: list):
    payload = {
        "username": "MHub Unit Monitor",
        "content": f"🏠 **{len(new_units)} new unit(s) released** for **{project_name}**!",
        "embeds": [format_unit_embed(project_name, project_slug, u) for u in new_units[:10]],
    }
    try:
        r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
        r.raise_for_status()
        log.info(f"Discord notified: {len(new_units)} unit(s) for {project_name}")
    except Exception as e:
        log.error(f"Discord failed: {e}")

# ─────────────────────────────────────────────
#  MONITOR LOOP (runs in background thread)
# ─────────────────────────────────────────────
def run_check():
    global bot_status
    log.info("▶ Running unit check...")
    bot_status["last_check"] = datetime.now().strftime("%d %b %Y, %I:%M %p")
    bot_status["total_checks"] += 1
    bot_status["status"] = "checking"

    known = load_known_units()
    changed = False

    projects = fetch_projects()
    if not projects:
        log.warning("No projects found.")
        bot_status["status"] = "monitoring"
        return

    bot_status["projects_monitored"] = len(projects)
    log.info(f"Found {len(projects)} project(s)")

    for project in projects:
        slug = project.get("slug") or project.get("id") or project.get("project_id")
        name = project.get("name") or project.get("title") or slug or "Unknown"
        if not slug:
            continue

        units = fetch_units_for_project(slug)
        if not units:
            continue

        new_released = []
        for unit in units:
            key = make_unit_key(slug, unit)
            if unit_is_available(unit) and key not in known:
                new_released.append(unit)
                log.info(f"NEW unit: {key}")
            known[key] = {"status": unit.get("status", ""), "seen_at": datetime.now().isoformat()}
            changed = True

        if new_released:
            bot_status["total_new_units"] += len(new_released)
            send_discord_notification(name, slug, new_released)

    if changed:
        save_known_units(known)

    bot_status["status"] = "monitoring"
    log.info("✅ Check complete.")

def monitor_loop():
    """Runs forever in a background thread."""
    global bot_status
    bot_status["started_at"] = datetime.now().strftime("%d %b %Y, %I:%M %p")
    bot_status["status"] = "monitoring"

    log.info("🚀 Monitor thread started.")
    send_startup_message()

    while True:
        try:
            run_check()
        except Exception as e:
            log.error(f"Check error: {e}", exc_info=True)
            bot_status["status"] = "error"

        log.info(f"💤 Next check in {CHECK_INTERVAL_SECONDS // 60} minute(s)...")
        time.sleep(CHECK_INTERVAL_SECONDS)

# ─────────────────────────────────────────────
#  STARTUP
# ─────────────────────────────────────────────
# Start the monitor in a background thread
thread = threading.Thread(target=monitor_loop, daemon=True)
thread.start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
