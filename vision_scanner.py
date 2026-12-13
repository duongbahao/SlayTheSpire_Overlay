import re
import time
import difflib
import cv2
import numpy as np
from asset_extractor import RELIC_ICONS_DIR
from vision_base import StSVisionBase


class StSVisionScanner(StSVisionBase):
    def __init__(self, screen_w: int, screen_h: int):
        super().__init__(screen_w, screen_h)
        self._last_slow_scan = 0.0
        self._cached_slow = {
            "relics": ["Scanning..."],
            "potions": "Scanning...",
        }

    def is_combat_mode(self, sct) -> tuple:
        energy_text = self._ocr_region_cached(sct, self._box(835, 130, 125, 85), "energy", scale=2.0)
        en_m = re.search(r"(\d+)\s*/\s*(\d+)", energy_text)
        if en_m:
            self._no_energy_frames = 0
            if not self.in_combat:
                self.in_combat = True
                if self.turn_text == "--":
                    self.turn_text = "1st turn"
            return True, f"{en_m.group(1)}/{en_m.group(2)}"

        self._no_energy_frames += 1
        if self._no_energy_frames >= 5:
            self.in_combat = False
            self.turn_text = "--"
            return False, "--"

        return self.in_combat, "--"

    def scan_relics_realtime(self, sct) -> list:
        """Use .autosave relic list + on-demand icon loading to read stack counters"""
        autosave_relics = self._cached_save.get("relics", [])
        if not autosave_relics:
            return ["None"]

        bar_box = self._box(58, 12, 1860, 68)
        bar_bgr = cv2.cvtColor(np.array(sct.grab(bar_box)), cv2.COLOR_BGRA2BGR)
        slot_w = int(64 * self.sx)
        results = []

        for idx, relic_name in enumerate(autosave_relics):
            x0 = idx * slot_w
            x1 = x0 + int(68 * self.sx)
            if x1 > bar_bgr.shape[1]:
                results.append(relic_name)
                continue

            # Load single icon on-demand (cached after first encounter)
            _ = self._get_template_on_demand(self.relic_templates, RELIC_ICONS_DIR, relic_name, size=68, margin=12)

            slot_img = bar_bgr[:, x0:x1]
            h_s, w_s, _ = slot_img.shape
            counter_crop = slot_img[int(h_s * 0.48):, int(w_s * 0.40):]

            # Skip OCR if bottom-right corner has no bright white counter digits
            gray_c = cv2.cvtColor(counter_crop, cv2.COLOR_BGR2GRAY)
            if np.max(gray_c) < 190:
                results.append(relic_name)
                continue

            counter_up = cv2.resize(counter_crop, None, fx=3.5, fy=3.5, interpolation=cv2.INTER_CUBIC)
            c_res, _ = self.ocr(counter_up)
            counter_str = ""
            if c_res:
                digits = re.findall(r"\d+", "".join([line[1] for line in c_res]))
                if digits:
                    counter_str = f" ({digits[0]})"

            results.append(f"{relic_name}{counter_str}")

        return results

    def scan_enemies_individual(self, sct) -> list:
        intent_items = self._ocr_with_boxes(sct, self._box(420, 960, 880, 210), "enemy_intent", scale=2.0)
        ehp_items = self._ocr_with_boxes(sct, self._box(650, 960, 880, 150), "enemy_hp", scale=2.0)

        ehp_sorted = sorted(ehp_items, key=lambda x: x[0])
        enemies = []
        for cx, _, txt in ehp_sorted:
            m = re.search(r"\d+/\d+", txt)
            if m:
                enemies.append({"cx": cx, "hp": m.group(0), "intent": "Buff/Debuff"})

        for icx, _, txt in intent_items:
            m = re.search(r"\d+(?:x\d+)?", txt)
            if m and enemies:
                nearest = min(enemies, key=lambda e: abs(e["cx"] - icx))
                nearest["intent"] = f"Attack {m.group(0)}"

        return enemies

    def scan_hand_cards(self, sct, valid_names: list) -> list:
        """Scan hand area including hovered/enlarged cards (Y=550..965)"""
        if not self.in_combat:
            return []

        hand_box = self._box(550, 310, 1300, 415)
        text_blocks = self._ocr_with_boxes(sct, hand_box, "hand_cards", scale=2.0)
        if not text_blocks:
            return []

        lookup = valid_names if valid_names else [
            "Strike", "Strike+", "Defend", "Defend+", "Bash", "Bash+",
            "Neutralize", "Survivor", "Zap", "Dualcast", "Eruption", "Vigilance"
        ]

        # Sort top-to-bottom first so card titles are matched before description lines underneath
        sorted_y = sorted(text_blocks, key=lambda item: item[1])
        matched_cards = []
        for cx, cy, raw_txt in sorted_y:
            cleaned = re.sub(r"[^A-Za-z+\s]", "", raw_txt).strip()
            if len(cleaned) < 3:
                continue

            is_description = any(
                abs(cx - m_cx) < (110 * self.sx * 2.0) and (cy - m_cy) > (45 * self.sy * 2.0)
                for m_cx, m_cy, _ in matched_cards
            )
            if is_description:
                continue

            matches = difflib.get_close_matches(cleaned, lookup, n=1, cutoff=0.45)
            if matches:
                matched_cards.append((cx, cy, matches[0]))

        matched_cards.sort(key=lambda item: item[0])
        return [card[2] for card in matched_cards[:10]]

    def scan_combat_frame(self, sct, state: dict, on_update=None) -> dict:
        """Progressive streaming scan: pushes each data group to UI immediately as soon as ready"""
        if not self.models_ready:
            return state

        self._sync_game_bounds()

        # Priority 1: Combat check & Energy/Turn -> push immediately
        in_combat, energy = self.is_combat_mode(sct)
        state["in_combat"] = in_combat
        state["energy"] = energy
        state["turn"] = self.turn_text if in_combat else "--"
        if on_update:
            on_update(state)

        if not in_combat:
            return state

        # Priority 2: Draw/Discard & Player Stats -> push immediately
        draw_t = self._ocr_region_cached(sct, self._box(980, 65, 80, 75), "draw", scale=2.0)
        disc_t = self._ocr_region_cached(sct, self._box(980, 1765, 80, 75), "discard", scale=2.0)
        state["draw"] = re.search(r"\d+", draw_t).group(0) if re.search(r"\d+", draw_t) else state["draw"]
        state["discard"] = re.search(r"\d+", disc_t).group(0) if re.search(r"\d+", disc_t) else state["discard"]

        p_stat_t = self._ocr_region_cached(sct, self._box(680, 250, 370, 115), "player_status", scale=2.0)
        state["player_stats"] = " | ".join(re.findall(r"-?\d+(?:/\d+)?", p_stat_t)) or state["player_stats"]
        if on_update:
            on_update(state)

        time.sleep(0.01)  # Yield brief slice to OS/Game

        # Priority 3: Enemies -> push immediately
        state["enemies"] = self.scan_enemies_individual(sct)
        if on_update:
            on_update(state)

        time.sleep(0.01)

        # Priority 4: Hand Cards -> push immediately
        state["hand"] = self.scan_hand_cards(sct, self._cached_save.get("valid_names", []))
        if on_update:
            on_update(state)

        # Priority 5 (Every 0.8s): Top Bar HP/Gold/Floor, Relics + Counters & Potions
        now = time.time()
        if now - self._last_slow_scan >= 0.8:
            self._refresh_autosave_cache()

            top_text = self._ocr_region_cached(sct, self._box(12, 140, 580, 46), "top_bar", scale=2.0)
            hp_m = re.search(r"\d+/\d+", top_text)
            if hp_m:
                state["hp"] = hp_m.group(0)
            rem_top = top_text.replace(state["hp"], "") if hp_m else top_text
            gold_m = re.search(r"\b\d+\b", rem_top)
            if gold_m:
                state["gold"] = gold_m.group(0)

            floor_t = self._ocr_region_cached(sct, self._box(12, 860, 220, 46), "floor", scale=2.0)
            floor_m = re.search(r"\d+", floor_t)
            if floor_m:
                state["floor"] = floor_m.group(0)

            self._cached_slow = {
                "relics": self.scan_relics_realtime(sct),
                "potions": self._cached_save.get("potions", "Empty"),
            }
            state["relics"] = self._cached_slow["relics"]
            state["potions"] = self._cached_slow["potions"]
            self._last_slow_scan = now
            if on_update:
                on_update(state)

        if self.save_debug:
            self.save_debug = False

        return state
