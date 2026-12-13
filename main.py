import time
import ctypes
import ctypes.wintypes
import threading
import tkinter as tk
import mss
from win32_utils import (
    set_low_process_priority,
    init_overlay_window,
    set_click_through,
    enforce_topmost,
    is_alt_pressed,
    is_game_foreground,
    make_game_borderless,
)
from asset_extractor import ensure_game_assets, DEBUG_CROPS_DIR
from vision_scanner import StSVisionScanner


class StSOverlayApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("StS1 Realtime Overlay")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.88)
        self.root.overrideredirect(True)
        self.root.geometry("430x460+20+145")
        self.root.configure(bg="#1a1a2e")

        self.root.bind("<Button-1>", self._start_move)
        self.root.bind("<B1-Motion>", self._do_move)

        self.title_label = tk.Label(
            self.root,
            text="STS1 REALTIME TRACKER (Hold ALT to move)",
            fg="#e94560",
            bg="#16213e",
            font=("Consolas", 10, "bold"),
            pady=5,
        )
        self.title_label.pack(fill="x")

        self.info_var = tk.StringVar(value="Starting Overlay...")
        self.info_label = tk.Label(
            self.root,
            textvariable=self.info_var,
            justify="left",
            anchor="nw",
            fg="#ffffff",
            bg="#1a1a2e",
            font=("Consolas", 9),
            padx=10,
            pady=8,
            wraplength=410,
        )
        self.info_label.pack(fill="both", expand=True)

        # Normal Separate Control Window (NOT Always-on-Top)
        self.ctrl_win = tk.Toplevel(self.root)
        self.ctrl_win.title("StS1 Overlay Control")
        self.ctrl_win.geometry("280x175+470+145")
        self.ctrl_win.configure(bg="#16213e")

        tk.Label(
            self.ctrl_win,
            text="OVERLAY CONTROL PANEL",
            fg="#e94560",
            bg="#16213e",
            font=("Consolas", 10, "bold"),
            pady=8,
        ).pack()

        tk.Button(
            self.ctrl_win,
            text="Reset Turn Counter",
            command=self._reset_turn,
            bg="#0f3460",
            fg="white",
            font=("Consolas", 9),
        ).pack(pady=3, fill="x", padx=15)

        tk.Button(
            self.ctrl_win,
            text=f"Save Debug Crops ({DEBUG_CROPS_DIR})",
            command=self._trigger_debug,
            bg="#0f3460",
            fg="white",
            font=("Consolas", 9),
        ).pack(pady=3, fill="x", padx=15)

        tk.Button(
            self.ctrl_win,
            text="Close Overlay [X]",
            command=self._close_all,
            bg="#e94560",
            fg="white",
            font=("Consolas", 9, "bold"),
        ).pack(pady=6, fill="x", padx=15)

        self.ctrl_win.protocol("WM_DELETE_WINDOW", self._close_all)

        init_overlay_window(self.root)
        self.is_draggable = False
        self.running = True
        self.scanner = None
        self.last_data = None
        self._action_event = threading.Event()

        self._poll_win32_state()
        threading.Thread(target=self._worker_loop, daemon=True).start()

    def _start_move(self, event):
        self._drag_x = event.x
        self._drag_y = event.y

    def _do_move(self, event):
        x = self.root.winfo_x() + (event.x - self._drag_x)
        y = self.root.winfo_y() + (event.y - self._drag_y)
        self.root.geometry(f"+{x}+{y}")

    def _reset_turn(self):
        if self.scanner:
            self.scanner.turn_text = "--"

    def _trigger_debug(self):
        if self.scanner:
            self.scanner.save_debug = True

    def _close_all(self):
        self.running = False
        self.root.destroy()

    def _poll_win32_state(self):
        if not self.running:
            return
        enforce_topmost(self.root)

        alt_down = is_alt_pressed()
        if alt_down != self.is_draggable:
            self.is_draggable = alt_down
            set_click_through(self.root, not alt_down)
            if alt_down:
                self.title_label.config(text=">>> DRAG MODE: MOVE OVERLAY <<<", fg="#00ff88")
            else:
                self.title_label.config(text="STS1 REALTIME TRACKER (Hold ALT to move)", fg="#e94560")

        # Wake scanner immediately when player clicks mouse or presses card keys
        if self.scanner and is_game_foreground():
            user32 = ctypes.windll.user32
            lbutton_down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            e_key_down = bool(user32.GetAsyncKeyState(0x45) & 0x8000)
            if lbutton_down or e_key_down:
                self._action_event.set()
                if e_key_down:
                    self.scanner.register_end_turn()
                elif lbutton_down:
                    pt = ctypes.wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    if self.scanner.is_point_in_end_turn_btn(pt.x, pt.y):
                        self.scanner.register_end_turn()

        self.root.after(80, self._poll_win32_state)

    def _render_ui(self, data: dict, status_tag: str = ""):
        relics_str = ", ".join(data["relics"])
        hand_list = data.get("hand", [])
        hand_str = ", ".join(hand_list) if hand_list else "--"

        if data["enemies"]:
            enemy_lines = "\n".join(
                [f"  Enemy {i+1}: HP {e['hp']} | {e['intent']}" for i, e in enumerate(data["enemies"])]
            )
        else:
            enemy_lines = "  (No enemies detected)"

        header = f" {status_tag}" if status_tag else ""
        text = (
            f"HP / Gold / Flr : {data['hp']} | {data['gold']}g | F{data['floor']}{header}\n"
            f"Turn / Energy   : {data['turn']} | {data['energy']}\n"
            f"Player Stats    : {data['player_stats']}\n"
            f"Draw / Discard  : {data['draw']} / {data['discard']}\n"
            f"------------------------------------------\n"
            f"Hand ({len(hand_list)}/10)    : {hand_str}\n"
            f"------------------------------------------\n"
            f"Enemies:\n{enemy_lines}\n"
            f"------------------------------------------\n"
            f"Potions         : {data['potions']}\n"
            f"Relics          : {relics_str}"
        )
        self.info_var.set(text)

    def _banner_watcher_loop(self):
        """Lightweight ~30Hz thread watching ONLY for Player Turn banner during combat"""
        with mss.mss() as b_sct:
            while self.running:
                try:
                    if self.scanner and is_game_foreground():
                        if self.scanner.check_turn_banner_fast(b_sct) and self.last_data:
                            self.last_data["turn"] = self.scanner.turn_text
                            self.root.after(0, self._render_ui, dict(self.last_data))
                except Exception:
                    pass
                time.sleep(0.03)

    def _worker_loop(self):
        self.root.after(0, self.info_var.set, "Checking game icons & waiting for Slay the Spire...")
        r_cnt, p_cnt = ensure_game_assets()

        res = None
        while self.running and not res:
            res = make_game_borderless()
            if not res:
                time.sleep(0.5)

        if not self.running:
            return

        self.scanner = StSVisionScanner(res[0], res[1])
        self.scanner.lazy_load_models(
            status_callback=lambda msg: self.root.after(0, self.info_var.set, f"Assets: {r_cnt}R/{p_cnt}P\n{msg}")
        )

        threading.Thread(target=self._banner_watcher_loop, daemon=True).start()

        self.last_data = {
            "in_combat": False,
            "hp": "--",
            "gold": "--",
            "floor": "--",
            "turn": "--",
            "energy": "--",
            "player_stats": "--",
            "draw": "--",
            "discard": "--",
            "enemies": [],
            "hand": [],
            "relics": ["Scanning..."],
            "potions": "Scanning...",
        }

        def push_ui(partial_state):
            tag = "" if partial_state.get("in_combat") else "[IDLE - Out of Combat]"
            self.root.after(0, self._render_ui, dict(partial_state), tag)

        with mss.mss() as sct:
            while self.running:
                if not is_game_foreground():
                    if self.last_data:
                        self.root.after(0, self._render_ui, dict(self.last_data), "[PAUSED - Inactive]")
                    time.sleep(0.3)
                    continue

                try:
                    self.scanner.scan_combat_frame(sct, self.last_data, on_update=push_ui)
                except Exception as exc:
                    print("Scan error:", exc)

                # Wait 0.15s or wake up immediately upon player click/hotkey action
                self._action_event.wait(timeout=0.15)
                self._action_event.clear()

    def run(self):
        self.root.mainloop()
        self.running = False


if __name__ == "__main__":
    set_low_process_priority()
    app = StSOverlayApp()
    app.run()
