import csv
import ctypes
from ctypes import wintypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk

user32 = ctypes.windll.user32

STANDARD_INPUT_NAMES = {
    1: "VGA 1",
    2: "VGA 2",
    3: "DVI 1",
    4: "DVI 2",
    5: "HDMI 1",
    6: "HDMI 2",
    7: "HDMI 3",
    15: "DisplayPort 1",
    16: "DisplayPort 2",
    17: "HDMI 1",
    18: "HDMI 2",
    19: "HDMI 3",
    27: "USB-C / Thunderbolt",
}

# Стандартные имена для VCP 14 (Color Preset) и VCP DC (Display Application)
COLOR_PRESET_NAMES = {
    1: "sRGB",
    2: "Native",
    4: "4000K",
    5: "5000K (Warm)",
    6: "6500K (Normal)",
    7: "7500K",
    8: "8200K (Cool)",
    9: "9300K",
    10: "10000K",
    11: "User 1",
    12: "User 2",
}

DISPLAY_MODE_NAMES = {
    0: "Standard",
    1: "Productivity",
    2: "Movie / Cinema",
    3: "Game Mode",
    4: "Photo",
    5: "Text / Eye Saver",
    6: "Dynamic",
}

ACCENT_THEMES = {
    "Neutral": "#4DA3FF",
    "Graphite": "#E2E8F0",
    "Crimson": "#FF4D6D",
    "Emerald": "#10B981",
    "Amber": "#F59E0B",
}

TEXTS = {
    "ru": {
        "tab_source": "Входы",
        "tab_picture": "Экран",
        "tab_color": "Цвет RGB",
        "sec_inputs": "ИСТОЧНИКИ СИГНАЛА",
        "sec_power": "ПИТАНИЕ ДИСПЛЕЯ (VCP D6)",
        "sec_hw_modes": "РЕЖИМЫ МАТРИЦЫ (VCP DC)",
        "sec_presets": "БЫСТРЫЕ ПРОФИЛИ",
        "sec_color_temp": "ЦВЕТОВАЯ ТЕМПЕРАТУРА (VCP 14)",
        "active": "АКТИВЕН",
        "brightness": "Яркость",
        "contrast": "Контрастность",
        "sharpness": "Чёткость",
        "volume": "Громкость",
        "red": "Красный (R)",
        "green": "Зелёный (G)",
        "blue": "Синий (B)",
        "preset_day": "☀ День",
        "preset_night": "🌙 Ночь",
        "preset_work": "💼 Работа",
        "pwr_sleep": "💤 Спящий режим",
        "pwr_off": "⏻ Выключить экран",
        "no_kmm": "Движок КММ не найден",
        "no_mon": "Монитор не ответил",
        "hint_hk": "Ctrl+Alt+1..3 — входы",
    },
    "en": {
        "tab_source": "Inputs",
        "tab_picture": "Display",
        "tab_color": "RGB Color",
        "sec_inputs": "INPUT SOURCES",
        "sec_power": "DISPLAY POWER (VCP D6)",
        "sec_hw_modes": "HARDWARE MODES (VCP DC)",
        "sec_presets": "QUICK PROFILES",
        "sec_color_temp": "COLOR TEMPERATURE (VCP 14)",
        "active": "ACTIVE",
        "brightness": "Brightness",
        "contrast": "Contrast",
        "sharpness": "Sharpness",
        "volume": "Volume",
        "red": "Red Gain (R)",
        "green": "Green Gain (G)",
        "blue": "Blue Gain (B)",
        "preset_day": "☀ Day",
        "preset_night": "🌙 Night",
        "preset_work": "💼 Work",
        "pwr_sleep": "💤 Sleep Mode",
        "pwr_off": "⏻ Power Off",
        "no_kmm": "KMM engine missing",
        "no_mon": "Display not responding",
        "hint_hk": "Ctrl+Alt+1..3 — inputs",
    },
}


# ==========================================
# 1. НАДЁЖНЫЙ DDC/CI ДРАЙВЕР НА БАЗЕ КММ
# ==========================================

class UniversalDDC:
    def __init__(self):
        self.app_dir = os.path.join(os.environ.get("APPDATA", tempfile.gettempdir()), "UniversalOSD")
        os.makedirs(self.app_dir, exist_ok=True)
        self.kmm_path = self._prepare_kmm()
        self.monitors = []
        self.current_idx = 0
        self.lock = threading.Lock()
        if self.kmm_path:
            self.scan_monitors()

    def _prepare_kmm(self):
        target_exe = os.path.join(self.app_dir, "ControlMyMonitor.exe")
        if os.path.isfile(target_exe) and os.path.getsize(target_exe) > 10000:
            return target_exe

        sources = []
        if getattr(sys, "_MEIPASS", None):
            sources.append(os.path.join(sys._MEIPASS, "ControlMyMonitor.exe"))
        if getattr(sys, "frozen", False):
            sources.append(os.path.join(os.path.dirname(sys.executable), "ControlMyMonitor.exe"))
        sources.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ControlMyMonitor.exe"))
        sources.append(os.path.join(os.getcwd(), "ControlMyMonitor.exe"))

        for src in sources:
            if os.path.isfile(src):
                try:
                    shutil.copy2(src, target_exe)
                    return target_exe
                except Exception:
                    return src
        return None

    def _run_hidden(self, args):
        if not self.kmm_path:
            return False
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        try:
            subprocess.run(
                [self.kmm_path] + args,
                startupinfo=si,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=4,
                check=False,
            )
            return True
        except Exception:
            return False

    def _read_file_text(self, path):
        if not os.path.isfile(path):
            return ""
        for enc in ("utf-16", "utf-8-sig", "cp1251", "latin-1"):
            try:
                with open(path, "r", encoding=enc) as f:
                    return f.read()
            except Exception:
                continue
        return ""

    def _normalize_input_code(self, code):
        if code == 17:
            return 5
        if code == 18:
            return 6
        return code

    def _parse_possible_list(self, raw_str, normalize_input=False):
        items = []
        for token in raw_str.replace(";", ",").split(","):
            token = token.strip()
            if token.isdigit():
                val = int(token)
                if normalize_input:
                    val = self._normalize_input_code(val)
                if val not in items:
                    items.append(val)
        return items

    def _parse_vcp_csv(self, text):
        vcp_map = {}
        possible_map = {}
        if not text.strip():
            return vcp_map, possible_map

        for row in csv.reader(text.splitlines()):
            if len(row) >= 4:
                code = row[0].strip().upper()
                val_str = row[3].strip()
                if val_str.isdigit():
                    val = int(val_str)
                    if code == "60":
                        val = self._normalize_input_code(val)
                    vcp_map[code] = val
                if len(row) >= 6 and row[5].strip():
                    poss = self._parse_possible_list(row[5], normalize_input=(code == "60"))
                    if poss:
                        possible_map[code] = poss
        return vcp_map, possible_map

    def _probe_target(self, target_id, label):
        tmp_vcp = os.path.join(self.app_dir, "probe_vcp.csv")
        if os.path.exists(tmp_vcp):
            try:
                os.remove(tmp_vcp)
            except OSError:
                pass

        self._run_hidden(["/scomma", tmp_vcp, target_id])
        vcp_text = self._read_file_text(tmp_vcp)
        vcp_map, possible_map = self._parse_vcp_csv(vcp_text)

        if os.path.exists(tmp_vcp):
            try:
                os.remove(tmp_vcp)
            except OSError:
                pass

        if len(vcp_map) >= 2:
            clean_inputs = possible_map.get("60", [])
            if not clean_inputs and "60" in vcp_map:
                clean_inputs = [vcp_map["60"]]

            order_weight = {15: 1, 16: 2, 27: 3, 5: 4, 6: 5, 7: 6}
            clean_inputs.sort(key=lambda c: order_weight.get(c, 50 + c))

            return {
                "id": target_id,
                "name": label,
                "vcp": vcp_map,
                "possible": possible_map,
                "inputs": clean_inputs if clean_inputs else [15, 5, 6],
            }
        return None

    def scan_monitors(self):
        self.monitors.clear()

        primary_mon = self._probe_target("Primary", "Primary Display")
        if primary_mon:
            self.monitors.append(primary_mon)

        for i in range(1, 13):
            dev = rf"\\.\DISPLAY{i}\Monitor0"
            mon = self._probe_target(dev, f"Display {i}")
            if mon:
                if primary_mon and (
                    mon["vcp"].get("10") == primary_mon["vcp"].get("10")
                    and mon["vcp"].get("12") == primary_mon["vcp"].get("12")
                    and mon["vcp"].get("60") == primary_mon["vcp"].get("60")
                ):
                    continue
                self.monitors.append(mon)

        self.current_idx = 0

    @property
    def active_monitor(self):
        if not self.monitors:
            return None
        return self.monitors[self.current_idx]

    def cycle_monitor(self):
        if len(self.monitors) > 1:
            self.current_idx = (self.current_idx + 1) % len(self.monitors)
            return True
        return False

    def set_vcp(self, code_hex, value):
        mon = self.active_monitor
        if not self.kmm_path or not mon:
            return False
        val = int(value)
        with self.lock:
            mon["vcp"][code_hex.upper()] = val
            return self._run_hidden(["/SetValue", mon["id"], str(code_hex), str(val)])


# ==========================================
# 2. УНИВЕРСАЛЬНЫЙ СОВРЕМЕННЫЙ ПОЛЗУНОК
# ==========================================

class ModernSlider(tk.Canvas):
    def __init__(self, parent, label, vcp_code, ddc, accent="#4DA3FF", initial=50, max_val=100, **kwargs):
        super().__init__(parent, height=44, bg="#171B24", highlightthickness=0, **kwargs)
        self.label = label
        self.vcp_code = vcp_code
        self.ddc = ddc
        self.accent = accent
        self.max_val = max_val if max_val > 0 else 100
        self.value = min(max(initial, 0), self.max_val)
        self._last_sent = 0

        self.bind("<Configure>", self._draw)
        self.bind("<Button-1>", self._on_mouse)
        self.bind("<B1-Motion>", self._on_mouse)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    def set_value_ui(self, val):
        self.value = min(max(int(val), 0), self.max_val)
        self._draw()

    def _draw(self, event=None):
        self.delete("all")
        w = self.winfo_width()
        if w < 50:
            return

        self.create_text(2, 10, text=self.label, anchor="w", fill="#D6DCE8", font=("Segoe UI", 9))
        self.create_text(w - 2, 10, text=str(self.value), anchor="e", fill=self.accent, font=("Segoe UI Semibold", 9))

        pad = 6
        y = 30
        track_w = w - pad * 2
        ratio = self.value / self.max_val
        fill_x = pad + track_w * ratio

        self.create_line(pad, y, w - pad, y, fill="#262C3A", width=4, capstyle="round")
        if fill_x > pad:
            self.create_line(pad, y, fill_x, y, fill=self.accent, width=4, capstyle="round")

        r = 6
        self.create_oval(fill_x - r, y - r, fill_x + r, y + r, fill="#FFFFFF", outline=self.accent, width=2)

    def _on_mouse(self, event):
        w = self.winfo_width()
        pad = 6
        track_w = max(w - pad * 2, 1)
        ratio = min(max((event.x - pad) / track_w, 0.0), 1.0)
        new_val = round(ratio * self.max_val)
        if new_val != self.value:
            self.value = new_val
            self._draw()
            self._schedule_send(new_val)

    def _on_release(self, event):
        threading.Thread(target=self._worker, args=(self.value,), daemon=True).start()

    def _on_wheel(self, event):
        step = 2 if event.delta > 0 else -2
        new_val = min(max(self.value + step, 0), self.max_val)
        if new_val != self.value:
            self.value = new_val
            self._draw()
            self._schedule_send(new_val)

    def _schedule_send(self, val):
        now = time.time()
        if now - self._last_sent > 0.12:
            self._last_sent = now
            threading.Thread(target=self._worker, args=(val,), daemon=True).start()

    def _worker(self, val):
        self.ddc.set_vcp(self.vcp_code, val)


# ==========================================
# 3. ГЛАВНОЕ ОКНО (UNIVERSAL OSD)
# ==========================================

class UniversalOSDApp:
    def __init__(self):
        self.ddc = UniversalDDC()
        self.config_path = os.path.join(self.ddc.app_dir, "config.json")
        self.cfg = self._load_config()
        self.lang = self.cfg.get("lang", "ru")
        self.theme_name = self.cfg.get("theme", "Neutral")
        self.accent = ACCENT_THEMES.get(self.theme_name, "#4DA3FF")

        self.root = tk.Tk()
        self.root.title("Universal Display OSD")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.96)
        self.root.configure(bg="#111318")

        self.width = 370
        self.height = 485
        self._position_bottom_right()

        self._drag_x = 0
        self._drag_y = 0
        self.active_tab = "source"
        self.source_cards = {}
        self.mode_buttons = {}
        self.ctemp_buttons = {}
        self.sliders = {}

        self._build_ui()
        self._populate_active_monitor()
        self._start_hotkey_listener()

        self.root.bind("<Escape>", lambda e: self.root.iconify())
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _load_config(self):
        if os.path.isfile(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"lang": "ru", "theme": "Neutral"}

    def _save_config(self):
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def t(self, key):
        return TEXTS.get(self.lang, TEXTS["en"]).get(key, key)

    def _position_bottom_right(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = sw - self.width - 24
        y = sh - self.height - 64
        self.root.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def _build_ui(self):
        for w in self.root.winfo_children():
            w.destroy()

        outer = tk.Frame(self.root, bg="#111318", highlightbackground="#282E3D", highlightthickness=1)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg="#151821", height=44)
        header.pack(fill="x")
        header.pack_propagate(False)
        header.bind("<Button-1>", self._start_drag)
        header.bind("<B1-Motion>", self._do_drag)

        self.accent_bar = tk.Frame(header, bg=self.accent, width=4)
        self.accent_bar.pack(side="left", fill="y")

        mon = self.ddc.active_monitor
        title_text = mon["name"] if mon else "UNIVERSAL OSD"

        title_lbl = tk.Label(header, text=title_text, bg="#151821", fg="#F8FAFC", font=("Segoe UI Bold", 10))
        title_lbl.pack(side="left", padx=(10, 4))
        title_lbl.bind("<Button-1>", self._start_drag)
        title_lbl.bind("<B1-Motion>", self._do_drag)

        if len(self.ddc.monitors) > 1:
            sw_btn = tk.Label(
                header, text=f"⇄ {self.ddc.current_idx + 1}/{len(self.ddc.monitors)}",
                bg="#1E2330", fg=self.accent, font=("Segoe UI Bold", 8), cursor="hand2", padx=6, pady=2
            )
            sw_btn.pack(side="left", padx=4, pady=10)
            sw_btn.bind("<Button-1>", lambda e: self._switch_monitor())

        close_btn = tk.Label(header, text="✕", bg="#151821", fg="#8B95A5", font=("Segoe UI", 10), cursor="hand2", width=3)
        close_btn.pack(side="right", fill="y")
        close_btn.bind("<Button-1>", lambda e: self.on_close())
        close_btn.bind("<Enter>", lambda e: close_btn.config(fg="#FFFFFF", bg="#C62828"))
        close_btn.bind("<Leave>", lambda e: close_btn.config(fg="#8B95A5", bg="#151821"))

        min_btn = tk.Label(header, text="—", bg="#151821", fg="#8B95A5", font=("Segoe UI", 10), cursor="hand2", width=3)
        min_btn.pack(side="right", fill="y")
        min_btn.bind("<Button-1>", lambda e: self.root.iconify())

        lang_btn = tk.Label(
            header, text=self.lang.upper(), bg="#1E2330", fg="#CBD5E1",
            font=("Segoe UI Bold", 8), cursor="hand2", padx=6, pady=2
        )
        lang_btn.pack(side="right", padx=4, pady=10)
        lang_btn.bind("<Button-1>", lambda e: self._toggle_lang())

        theme_btn = tk.Label(header, text="●", bg="#151821", fg=self.accent, font=("Segoe UI", 12), cursor="hand2", padx=4)
        theme_btn.pack(side="right")
        theme_btn.bind("<Button-1>", lambda e: self._cycle_theme())

        tabs_frame = tk.Frame(outer, bg="#111318", height=36)
        tabs_frame.pack(fill="x", padx=14, pady=(10, 6))

        self.tab_buttons = {}
        for key, label_key in [("source", "tab_source"), ("picture", "tab_picture"), ("color", "tab_color")]:
            btn = tk.Label(
                tabs_frame, text=self.t(label_key), bg="#181C26", fg="#94A3B8",
                font=("Segoe UI Semibold", 9), cursor="hand2", pady=6
            )
            btn.pack(side="left", fill="x", expand=True, padx=3)
            btn.bind("<Button-1>", lambda e, k=key: self.switch_tab(k))
            self.tab_buttons[key] = btn

        self.content = tk.Frame(outer, bg="#171B24", highlightbackground="#232836", highlightthickness=1)
        self.content.pack(fill="both", expand=True, padx=14, pady=(4, 8))

        self.pages = {
            "source": tk.Frame(self.content, bg="#171B24"),
            "picture": tk.Frame(self.content, bg="#171B24"),
            "color": tk.Frame(self.content, bg="#171B24"),
        }

        footer = tk.Frame(outer, bg="#111318", height=26)
        footer.pack(fill="x", padx=14, pady=(0, 8))

        if not self.ddc.kmm_path:
            st_text, st_col = f"● {self.t('no_kmm')}", "#EF4444"
        elif not mon:
            st_text, st_col = f"● {self.t('no_mon')}", "#F59E0B"
        else:
            st_text, st_col = f"● {mon['id']}", self.accent

        tk.Label(footer, text=st_text, bg="#111318", fg=st_col, font=("Segoe UI", 8)).pack(side="left")
        tk.Label(footer, text=self.t("hint_hk"), bg="#111318", fg="#64748B", font=("Segoe UI", 8)).pack(side="right")

        self.switch_tab(self.active_tab)

    def _populate_active_monitor(self):
        mon = self.ddc.active_monitor
        vcp = mon["vcp"] if mon else {}
        possible = mon["possible"] if mon else {}
        inputs = mon["inputs"] if (mon and mon["inputs"]) else [15, 5, 6]
        cur_inp = vcp.get("60", inputs[0] if inputs else 15)

        # --- ВКЛАДКА 1: ВХОДЫ И ПИТАНИЕ (D6) ---
        p_src = self.pages["source"]
        for w in p_src.winfo_children():
            w.destroy()
        self.source_cards.clear()

        tk.Label(p_src, text=self.t("sec_inputs"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
            anchor="w", padx=14, pady=(12, 6)
        )

        for code in inputs:
            port_name = STANDARD_INPUT_NAMES.get(code, f"Input #{code}")
            card = tk.Frame(p_src, bg="#1E2330", highlightbackground="#2A3142", highlightthickness=1, cursor="hand2")
            card.pack(fill="x", padx=14, pady=4)

            ind = tk.Frame(card, bg="#2A3142", width=4)
            ind.pack(side="left", fill="y")

            inner = tk.Frame(card, bg="#1E2330")
            inner.pack(side="left", fill="both", expand=True, padx=12, pady=9)

            lbl_name = tk.Label(inner, text=port_name, bg="#1E2330", fg="#F8FAFC", font=("Segoe UI Bold", 10))
            lbl_name.pack(anchor="w")

            lbl_badge = tk.Label(card, text=f"VCP {code}", bg="#1E2330", fg="#64748B", font=("Segoe UI", 8))
            lbl_badge.pack(side="right", padx=12)

            self.source_cards[code] = (card, ind, inner, lbl_name, lbl_badge)
            for w in (card, ind, inner, lbl_name, lbl_badge):
                w.bind("<Button-1>", lambda e, c=code: self.select_input(c))

        self._highlight_input(cur_inp)

        # Управление питанием монитора (VCP D6), если поддерживается
        if "D6" in vcp:
            tk.Label(p_src, text=self.t("sec_power"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
                anchor="w", padx=14, pady=(12, 6)
            )
            pwr_row = tk.Frame(p_src, bg="#171B24")
            pwr_row.pack(fill="x", padx=14)

            pwr_modes = possible.get("D6", [1, 4, 5])
            if 4 in pwr_modes:
                btn_sleep = tk.Label(
                    pwr_row, text=self.t("pwr_sleep"), bg="#1E2330", fg="#E2E8F0",
                    font=("Segoe UI Semibold", 9), pady=7, cursor="hand2",
                    highlightbackground="#2A3142", highlightthickness=1
                )
                btn_sleep.pack(side="left", fill="x", expand=True, padx=(0, 4))
                btn_sleep.bind("<Button-1>", lambda e: self.set_power_mode(4))

            if 5 in pwr_modes:
                btn_off = tk.Label(
                    pwr_row, text=self.t("pwr_off"), bg="#2A1920", fg="#FCA5A5",
                    font=("Segoe UI Semibold", 9), pady=7, cursor="hand2",
                    highlightbackground="#5C232E", highlightthickness=1
                )
                btn_off.pack(side="left", fill="x", expand=True, padx=(4, 0))
                btn_off.bind("<Button-1>", lambda e: self.set_power_mode(5))

        # --- ВКЛАДКА 2: ЭКРАН + ЗАВОДСКИЕ РЕЖИМЫ (DC) ---
        p_pic = self.pages["picture"]
        for w in p_pic.winfo_children():
            w.destroy()
        self.sliders.clear()
        self.mode_buttons.clear()

        box = tk.Frame(p_pic, bg="#171B24")
        box.pack(fill="x", padx=14, pady=(10, 2))

        pic_specs = [
            ("brightness", "10", self.t("brightness"), 70),
            ("contrast", "12", self.t("contrast"), 75),
            ("sharpness", "87", self.t("sharpness"), 50),
            ("volume", "62", self.t("volume"), 50),
        ]
        for key, code, title, default_v in pic_specs:
            if not vcp or code in vcp:
                val = vcp.get(code, default_v)
                s = ModernSlider(box, title, code, self.ddc, accent=self.accent, initial=val)
                s.pack(fill="x", pady=2)
                self.sliders[key] = s

        # Быстрые программные профили
        tk.Label(p_pic, text=self.t("sec_presets"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
            anchor="w", padx=14, pady=(8, 4)
        )
        prow = tk.Frame(p_pic, bg="#171B24")
        prow.pack(fill="x", padx=14)

        for label_key, br, ct in [("preset_day", 85, 80), ("preset_night", 25, 70), ("preset_work", 55, 75)]:
            btn = tk.Label(
                prow, text=self.t(label_key), bg="#1E2330", fg="#E2E8F0",
                font=("Segoe UI Semibold", 9), pady=6, cursor="hand2",
                highlightbackground="#2A3142", highlightthickness=1
            )
            btn.pack(side="left", fill="x", expand=True, padx=3)
            btn.bind("<Button-1>", lambda e, b=br, c=ct: self.apply_preset(b, c))

        # Заводские режимы матрицы (VCP DC — Display Application)
        dc_modes = possible.get("DC", [])
        if "DC" in vcp and dc_modes:
            tk.Label(p_pic, text=self.t("sec_hw_modes"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
                anchor="w", padx=14, pady=(10, 4)
            )
            dc_row = tk.Frame(p_pic, bg="#171B24")
            dc_row.pack(fill="x", padx=14)

            cur_dc = vcp.get("DC")
            for m_val in dc_modes[:4]:
                m_title = DISPLAY_MODE_NAMES.get(m_val, f"Mode {m_val}")
                is_cur = (m_val == cur_dc)
                mbtn = tk.Label(
                    dc_row, text=m_title,
                    bg="#222938" if is_cur else "#1E2330",
                    fg=self.accent if is_cur else "#CBD5E1",
                    font=("Segoe UI Semibold", 8), pady=6, cursor="hand2",
                    highlightbackground=self.accent if is_cur else "#2A3142",
                    highlightthickness=1
                )
                mbtn.pack(side="left", fill="x", expand=True, padx=2)
                mbtn.bind("<Button-1>", lambda e, v=m_val: self.select_hw_mode(v))
                self.mode_buttons[m_val] = mbtn

        # --- ВКЛАДКА 3: RGB + ЦВЕТОВАЯ ТЕМПЕРАТУРА (14) ---
        p_col = self.pages["color"]
        for w in p_col.winfo_children():
            w.destroy()
        self.ctemp_buttons.clear()

        cbox = tk.Frame(p_col, bg="#171B24")
        cbox.pack(fill="x", padx=14, pady=(12, 4))

        for key, code, title in [("red", "16", self.t("red")), ("green", "18", self.t("green")), ("blue", "1A", self.t("blue"))]:
            val = vcp.get(code, 50)
            s = ModernSlider(cbox, title, code, self.ddc, accent=self.accent, initial=val)
            s.pack(fill="x", pady=4)
            self.sliders[key] = s

        # Цветовые профили (VCP 14 — Select Color Preset)
        c14_modes = possible.get("14", [])
        if "14" in vcp and c14_modes:
            tk.Label(p_col, text=self.t("sec_color_temp"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
                anchor="w", padx=14, pady=(10, 4)
            )
            c14_row = tk.Frame(p_col, bg="#171B24")
            c14_row.pack(fill="x", padx=14)

            cur_14 = vcp.get("14")
            for c_val in c14_modes[:4]:
                c_title = COLOR_PRESET_NAMES.get(c_val, f"Preset {c_val}")
                is_cur = (c_val == cur_14)
                cbtn = tk.Label(
                    c14_row, text=c_title,
                    bg="#222938" if is_cur else "#1E2330",
                    fg=self.accent if is_cur else "#CBD5E1",
                    font=("Segoe UI Semibold", 8), pady=6, cursor="hand2",
                    highlightbackground=self.accent if is_cur else "#2A3142",
                    highlightthickness=1
                )
                cbtn.pack(side="left", fill="x", expand=True, padx=2)
                cbtn.bind("<Button-1>", lambda e, v=c_val: self.select_color_temp(v))
                self.ctemp_buttons[c_val] = cbtn

    def switch_tab(self, key):
        self.active_tab = key
        for k, page in self.pages.items():
            if k == key:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for k, btn in self.tab_buttons.items():
            if k == key:
                btn.config(bg=self.accent, fg="#0F172A" if self.theme_name == "Graphite" else "#FFFFFF")
            else:
                btn.config(bg="#181C26", fg="#94A3B8")

    def _highlight_input(self, active_code):
        for code, (card, ind, inner, lbl_name, lbl_badge) in self.source_cards.items():
            if code == active_code:
                card.config(bg="#222938", highlightbackground=self.accent)
                ind.config(bg=self.accent)
                inner.config(bg="#222938")
                lbl_name.config(bg="#222938", fg=self.accent)
                lbl_badge.config(bg="#222938", fg=self.accent, text=self.t("active"))
            else:
                card.config(bg="#1E2330", highlightbackground="#2A3142")
                ind.config(bg="#2A3142")
                inner.config(bg="#1E2330")
                lbl_name.config(bg="#1E2330", fg="#F8FAFC")
                lbl_badge.config(bg="#1E2330", fg="#64748B", text=f"VCP {code}")

    def select_input(self, code):
        self._highlight_input(code)
        threading.Thread(target=self.ddc.set_vcp, args=("60", code), daemon=True).start()

    def set_power_mode(self, mode_val):
        threading.Thread(target=self.ddc.set_vcp, args=("D6", mode_val), daemon=True).start()

    def select_hw_mode(self, mode_val):
        for val, btn in self.mode_buttons.items():
            is_cur = (val == mode_val)
            btn.config(
                bg="#222938" if is_cur else "#1E2330",
                fg=self.accent if is_cur else "#CBD5E1",
                highlightbackground=self.accent if is_cur else "#2A3142",
            )
        threading.Thread(target=self.ddc.set_vcp, args=("DC", mode_val), daemon=True).start()

    def select_color_temp(self, c_val):
        for val, btn in self.ctemp_buttons.items():
            is_cur = (val == c_val)
            btn.config(
                bg="#222938" if is_cur else "#1E2330",
                fg=self.accent if is_cur else "#CBD5E1",
                highlightbackground=self.accent if is_cur else "#2A3142",
            )
        threading.Thread(target=self.ddc.set_vcp, args=("14", c_val), daemon=True).start()

    def apply_preset(self, br, ct):
        if "brightness" in self.sliders:
            self.sliders["brightness"].set_value_ui(br)
        if "contrast" in self.sliders:
            self.sliders["contrast"].set_value_ui(ct)
        def worker():
            self.ddc.set_vcp("10", br)
            self.ddc.set_vcp("12", ct)
        threading.Thread(target=worker, daemon=True).start()

    def _switch_monitor(self):
        if self.ddc.cycle_monitor():
            self._build_ui()
            self._populate_active_monitor()

    def _toggle_lang(self):
        self.lang = "en" if self.lang == "ru" else "ru"
        self.cfg["lang"] = self.lang
        self._save_config()
        self._build_ui()
        self._populate_active_monitor()

    def _cycle_theme(self):
        keys = list(ACCENT_THEMES.keys())
        next_idx = (keys.index(self.theme_name) + 1) % len(keys)
        self.theme_name = keys[next_idx]
        self.accent = ACCENT_THEMES[self.theme_name]
        self.cfg["theme"] = self.theme_name
        self._save_config()
        self._build_ui()
        self._populate_active_monitor()

    def _start_hotkey_listener(self):
        def listener():
            MOD_ALT = 0x0001
            MOD_CONTROL = 0x0002
            for idx in range(1, 4):
                user32.RegisterHotKey(None, idx, MOD_CONTROL | MOD_ALT, 0x30 + idx)
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == 0x0312:
                    mon = self.ddc.active_monitor
                    if mon and 1 <= msg.wParam <= len(mon["inputs"]):
                        target_code = mon["inputs"][msg.wParam - 1]
                        self.root.after(0, lambda c=target_code: self.select_input(c))
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

        threading.Thread(target=listener, daemon=True).start()

    def _start_drag(self, event):
        self._drag_x = event.x
        self._drag_y = event.y

    def _do_drag(self, event):
        x = self.root.winfo_x() + (event.x - self._drag_x)
        y = self.root.winfo_y() + (event.y - self._drag_y)
        self.root.geometry(f"+{x}+{y}")

    def on_close(self):
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = UniversalOSDApp()
    app.run()
