import os
import json
import time
import zipfile

DEFAULT_STEAM_JAR = r"C:\Program Files (x86)\Steam\steamapps\common\SlayTheSpire\desktop-1.0.jar"
DATA_DIR = "overlay_data"
RELIC_ICONS_DIR = os.path.join(DATA_DIR, "relic_icons")
POTION_ICONS_DIR = os.path.join(DATA_DIR, "potion_icons")
DEBUG_CROPS_DIR = os.path.join(DATA_DIR, "debug_crops")
VERSION_FILE = os.path.join(DATA_DIR, "asset_version.json")

def _get_jar_signature(jar_path: str) -> str:
    if not os.path.exists(jar_path):
        return ""
    stat = os.stat(jar_path)
    return f"{stat.st_size}_{int(stat.st_mtime)}"

def ensure_game_assets(jar_path=DEFAULT_STEAM_JAR) -> tuple:
    """Extract relic & potion icons into overlay_data/ only if game version has changed"""
    os.makedirs(RELIC_ICONS_DIR, exist_ok=True)
    os.makedirs(POTION_ICONS_DIR, exist_ok=True)

    current_sig = _get_jar_signature(jar_path)
    saved_sig = ""
    if os.path.exists(VERSION_FILE):
        try:
            with open(VERSION_FILE, "r", encoding="utf-8") as f:
                saved_sig = json.load(f).get("jar_signature", "")
        except Exception:
            pass

    relic_count = len([f for f in os.listdir(RELIC_ICONS_DIR) if f.endswith(".png")])
    potion_count = len([f for f in os.listdir(POTION_ICONS_DIR) if f.endswith(".png")])

    # Skip extraction if desktop-1.0.jar has not changed
    if current_sig and current_sig == saved_sig and relic_count > 100 and potion_count > 25:
        return relic_count, potion_count

    if not os.path.exists(jar_path):
        return relic_count, potion_count

    with zipfile.ZipFile(jar_path, "r") as zf:
        for item in zf.namelist():
            if not item.endswith(".png") or "/outline/" in item:
                continue
            filename = os.path.basename(item)
            if not filename:
                continue

            if item.startswith("images/relics/"):
                target = os.path.join(RELIC_ICONS_DIR, filename)
                with open(target, "wb") as f:
                    f.write(zf.read(item))
            elif item.startswith("images/potions/"):
                target = os.path.join(POTION_ICONS_DIR, filename)
                with open(target, "wb") as f:
                    f.write(zf.read(item))

    # Record signature & timestamp of extraction
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "jar_signature": current_sig,
                "last_extracted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "jar_path": jar_path,
            },
            f,
            indent=2,
        )

    relic_count = len([f for f in os.listdir(RELIC_ICONS_DIR) if f.endswith(".png")])
    potion_count = len([f for f in os.listdir(POTION_ICONS_DIR) if f.endswith(".png")])
    return relic_count, potion_count
