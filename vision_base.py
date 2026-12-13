import os
import re
import glob
import json
import time
import base64
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR
from asset_extractor import DATA_DIR, DEBUG_CROPS_DIR
from win32_utils import get_game_client_rect

STEAM_SAVES_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\SlayTheSpire\saves"


class StSVisionBase:
    def __init__(self, screen_w: int, screen_h: int):
        self.base_x = 0
        self.base_y = 0
        self.w = screen_w
        self.h = screen_h
        self.sx = screen_w / 1920.0
        self.sy = screen_h / 1080.0

        # Lazy-loaded models & on-demand template caches
        self.ocr = None
        self.banner_ocr = None
        self.relic_templates = {}
        self.potion_templates = {}
        self.models_ready = False

        self.save_debug = False
        self.turn_text = "--"
        self.in_combat = False
        self._no_energy_frames = 0
        self._last_banner_seen = 0.0
        self._end_turn_cooldown = 0.0

        # Frame diff & OCR result caches to avoid redundant AI calls
        self._prev_frames = {}
        self._cached_ocr = {}

        # Autosave cache (only re-read when .autosave mtime changes)
        self._last_save_mtime = 0.0
        self._cached_save = {"relics": [], "potions": "Empty", "valid_names": []}

    def lazy_load_models(self, status_callback=None):
        """Load lightweight ONNX OCR models in background with capped CPU threads"""
        if status_callback:
            status_callback("Loading OCR engine...")
        self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        self.banner_ocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
        self.models_ready = True

    def _sync_game_bounds(self):
        bounds = get_game_client_rect()
        if bounds:
            self.base_x, self.base_y, self.w, self.h = bounds
            self.sx = self.w / 1920.0
            self.sy = self.h / 1080.0

    def _box(self, top, left, width, height):
        return {
            "top": self.base_y + int(top * self.sy),
            "left": self.base_x + int(left * self.sx),
            "width": int(width * self.sx),
            "height": int(height * self.sy),
        }

    def _has_region_changed(self, key: str, img_bgr, threshold: float = 2.0) -> bool:
        small = cv2.resize(img_bgr, (64, 32), interpolation=cv2.INTER_AREA)
        prev = self._prev_frames.get(key)
        self._prev_frames[key] = small
        if prev is None or prev.shape != small.shape:
            return True
        diff = float(np.mean(cv2.absdiff(prev, small)))
        return diff >= threshold

    def _get_template_on_demand(self, cache_dict: dict, folder: str, clean_name: str, size: int, margin: int):
        """Load and resize a single icon PNG only when first encountered, then cache it"""
        if clean_name in cache_dict:
            return cache_dict[clean_name]

        fname = clean_name.lower().replace(" ", "_").replace("'", "") + ".png"
        path = os.path.join(folder, fname)
        if not os.path.exists(path):
            cache_dict[clean_name] = None
            return None

        img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
        if img is None:
            cache_dict[clean_name] = None
            return None

        if len(img.shape) == 3 and img.shape[2] == 4:
            alpha = img[:, :, 3] / 255.0
            bgr = img[:, :, :3]
            bg = np.full_like(bgr, (35, 30, 30))
            img = (bgr * alpha[:, :, None] + bg * (1 - alpha[:, :, None])).astype(np.uint8)

        target_size = max(16, int(size * self.sy))
        crop_m = max(2, int(margin * self.sy))
        resized = cv2.resize(img, (target_size, target_size), interpolation=cv2.INTER_AREA)
        core = resized[crop_m:-crop_m, crop_m:-crop_m]

        cache_dict[clean_name] = core
        return core

    def _refresh_autosave_cache(self):
        try:
            files = glob.glob(os.path.join(STEAM_SAVES_DIR, "*.autosave"))
            if not files:
                return
            latest = max(files, key=os.path.getmtime)
            mtime = os.path.getmtime(latest)
            if mtime == self._last_save_mtime:
                return

            with open(latest, "r", encoding="utf-8") as f:
                raw = f.read().strip()
            decoded = base64.b64decode(raw)
            key = b"key"
            decrypted = bytes([decoded[i] ^ key[i % len(key)] for i in range(len(decoded))])
            data = json.loads(decrypted.decode("utf-8"))

            names = set()
            for c in data.get("cards", []):
                cid = c.get("id", "")
                if cid:
                    clean = re.sub(r"_[RGBP]$", "", cid)
                    names.add(clean)
                    names.add(clean + "+")

            pots = [p for p in data.get("potions", []) if p != "Potion Slot"]
            self._cached_save = {
                "relics": data.get("relics", []),
                "potions": ", ".join(pots) if pots else "Empty",
                "valid_names": list(names),
            }
            self._last_save_mtime = mtime
        except Exception:
            pass

    def register_end_turn(self):
        now = time.time()
        if self.in_combat and (now - self._end_turn_cooldown > 1.2):
            self._end_turn_cooldown = now

    def is_point_in_end_turn_btn(self, screen_x: int, screen_y: int) -> bool:
        btn = self._box(790, 1580, 280, 85)
        return (
            btn["left"] <= screen_x <= btn["left"] + btn["width"]
            and btn["top"] <= screen_y <= btn["top"] + btn["height"]
        )

    def check_turn_banner_fast(self, sct) -> bool:
        """Fast (~30Hz) watcher: triggers ONLY in combat when gold 'Player Turn' + white subtitle appear"""
        if not self.models_ready or not self.in_combat:
            return False

        now = time.time()
        if now - self._last_banner_seen < 1.2:
            return False

        self._sync_game_bounds()

        banner_box = self._box(475, 640, 640, 160)
        bgr = cv2.cvtColor(np.array(sct.grab(banner_box)), cv2.COLOR_BGRA2BGR)

        # 1. Fast color filter (~0.3ms): check for wide gold pixels of 'Player Turn'
        top_half = bgr[10:95, :]
        gold_mask = (top_half[:, :, 0] < 95) & (top_half[:, :, 1] > 165) & (top_half[:, :, 2] > 205)
        if int(np.count_nonzero(gold_mask)) < int(1800 * self.sx * self.sy):
            return False

        gold_cols = np.where(np.any(gold_mask, axis=0))[0]
        if len(gold_cols) == 0 or (gold_cols[-1] - gold_cols[0]) < int(360 * self.sx):
            return False

        # 2. Subtitle strip below 'Player Turn' (Y=74..152) must contain white pixels ('8th turn')
        y1, y2 = int(74 * self.sy), int(152 * self.sy)
        x1, x2 = int(120 * self.sx), int(520 * self.sx)
        sub_strip = bgr[y1:y2, x1:x2]

        white_mask = (sub_strip[:, :, 0] > 175) & (sub_strip[:, :, 1] > 175) & (sub_strip[:, :, 2] > 175)
        if int(np.count_nonzero(white_mask)) < int(180 * self.sx * self.sy):
            return False

        up = cv2.resize(sub_strip, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        result, _ = self.banner_ocr(up)
        texts = [line[1].strip() for line in result if line[1].strip()] if result else []
        full_txt = " ".join(texts)

        # --- DEBUG LOG & SNAPSHOT (Uncomment lines below when debugging Turn detection) ---
        # os.makedirs(DEBUG_CROPS_DIR, exist_ok=True)
        # snap_name = f"turn_sub_{time.strftime('%H%M%S')}.png"
        # cv2.imwrite(os.path.join(DEBUG_CROPS_DIR, snap_name), up)
        # log_line = f"[{time.strftime('%H:%M:%S')}] SubOCR: {texts}"
        # print(log_line)
        # with open(os.path.join(DATA_DIR, "turn_debug.log"), "a", encoding="utf-8") as lf:
        #     lf.write(log_line + "\n")

        m = re.search(r"(\d+\s*(?:st|nd|rd|th)?\s*t[uv]rn)", full_txt, re.IGNORECASE)
        if m:
            self.turn_text = m.group(1)
        elif texts:
            self.turn_text = texts[0]

        self._last_banner_seen = now
        return True

    def _ocr_region_cached(self, sct, region, name: str, scale: float = 2.2) -> str:
        bgr = cv2.cvtColor(np.array(sct.grab(region)), cv2.COLOR_BGRA2BGR)
        if not self.save_debug and not self._has_region_changed(name, bgr, threshold=1.8):
            return self._cached_ocr.get(name, "")

        up = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        if self.save_debug:
            os.makedirs(DEBUG_CROPS_DIR, exist_ok=True)
            cv2.imwrite(os.path.join(DEBUG_CROPS_DIR, f"{name}.png"), up)

        result, _ = self.ocr(up)
        txt = " ".join([line[1] for line in result]).strip() if result else ""
        self._cached_ocr[name] = txt
        return txt

    def _ocr_with_boxes(self, sct, region, name: str, scale: float = 2.2) -> list:
        bgr = cv2.cvtColor(np.array(sct.grab(region)), cv2.COLOR_BGRA2BGR)
        if not self.save_debug and not self._has_region_changed(name, bgr, threshold=1.8):
            return self._cached_ocr.get(name, [])

        up = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        if self.save_debug:
            os.makedirs(DEBUG_CROPS_DIR, exist_ok=True)
            cv2.imwrite(os.path.join(DEBUG_CROPS_DIR, f"{name}.png"), up)

        result, _ = self.ocr(up)
        if not result:
            self._cached_ocr[name] = []
            return []

        items = []
        for box, text, _ in result:
            cx = sum(pt[0] for pt in box) / 4.0
            cy = sum(pt[1] for pt in box) / 4.0
            items.append((cx, cy, text.strip()))
        self._cached_ocr[name] = items
        return items
