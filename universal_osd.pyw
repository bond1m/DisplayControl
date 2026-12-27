import csv
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk

user32 = ctypes.windll.user32

# Стандартные коды входов по спецификации VESA MCCS + Samsung/LG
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

ACCENT_THEMES = {
    "Neutral": "#4DA3FF",   # Чистый универсальный синий
    "Graphite": "#E2E8F0",  # Строгий монохром
    "Crimson": "#FF4D6D",   # Игровой красный (LG / MSI / ROG)
    "Emerald": "#10B981",   # Изумрудный
    "Amber": "#F59E0B",     # Тёплый янтарный
}

TEXTS = {
    "ru": {
        "tab_source": "Входы",
        "tab_picture": "Экран",
        "tab_color": "Цвет RGB",
        "sec_inputs": "ИСТОЧНИКИ СИГНАЛА",
        "sec_presets": "БЫСТРЫЕ ПРОФИЛИ",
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
        "no_kmm": "Встроенный движок КММ не найден",
        "no_mon": "Внешний DDC/CI монитор не обнаружен",
        "hint_hk": "Ctrl+Alt+1..3 — быстрое переключение",
    },
    "en": {
        "tab_source": "Inputs",
        "tab_picture": "Display",
        "tab_color": "RGB Color",
        "sec_inputs": "INPUT SOURCES",
        "sec_presets": "QUICK PROFILES",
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
        "no_kmm": "Embedded KMM engine missing",
        "no_mon": "No external DDC/CI display found",
        "hint_hk": "Ctrl+Alt+1..3 — quick input switch",
    },
}


# ==========================================
# 1. УНИВЕРСАЛЬНЫЙ DDC/CI ДРАЙВЕР (ЧЕРЕЗ КММ)
# ==========================================

class UniversalDDC:
    def __init__(self):
        self.kmm_path = self._find_kmm()
        self.monitors = []  # список словарей: {id, name, vcp, inputs}
        self.current_idx = 0
        self.lock = threading.Lock()
        if self.kmm_path:
            self.scan_monitors()

    def _find_kmm(self):
        base_dirs = []
        if getattr(sys, "_MEIPASS", None):
            base_dirs.append(sys._MEIPASS)
        if getattr(sys, "frozen", False):
            base_dirs.append(os.path.dirname(sys.executable))
        base_dirs.append(os.path.dirname(os.path.abspath(__file__)))
        base_dirs.append(os.getcwd())

        for d in base_dirs:
            candidate = os.path.join(d, "ControlMyMonitor.exe")
            if os.path.isfile(candidate):
                return candidate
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
                timeout=3,
                check=False,
            )
            return True
        except Exception:
            return False

    def _parse_csv(self, path):
        vcp_map = {}
        possible_inputs = []
        if not os.path.isfile(path) or os.path.getsize(path) < 10:
            return vcp_map, possible_inputs

        for enc in ("utf-8-sig", "cp1251", "latin-1"):
            try:
                with open(path, "r", encoding=enc, errors="ignore") as f:
                    reader = csv.reader(f)
                    for row in reader:
                        if len(row) >= 4:
                            code = row[0].strip().upper()
                            val_str = row[3].strip()
                            if val_str.isdigit():
                                vcp_map[code] = int(val_str)
                            # Парсим доступные значения входов из 6-й колонки (Possible Values)
                            if code == "60" and len(row) >= 6:
                                raw_poss = row[5].replace(";", ",").split(",")
                                for item in raw_poss:
                                    item = item.strip()
                                    if item.isdigit():
                                        possible_inputs.append(int(item))
                break
            except Exception:
                continue
        return vcp_map, possible_inputs

    def scan_monitors(self):
        self.monitors.clear()
        tmp = os.path.join(tempfile.gettempdir(), "uosd_scan.csv")

        for idx in range(1, 11):
            dev_id = rf"\\.\DISPLAY{idx}\Monitor0"
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            self._run_hidden(["/scomma", tmp, dev_id])
            vcp_map, poss_inputs = self._parse_csv(tmp)

            # Отбираем только реальные DDC/CI мониторы (у которых есть яркость или выбор входа)
            if "10" in vcp_map or "60" in vcp_map:
                if not poss_inputs and "60" in vcp_map:
                    poss_inputs = [vcp_map["60"]]
                # Убираем дубликаты с сохранением порядка
                seen = set()
                clean_inputs = []
                for x in poss_inputs:
                    if x not in seen:
                        seen.add(x)
                        clean_inputs.append(x)

                self.monitors.append({
                    "id": dev_id,
                    "name": f"Display {idx} (DDC/CI)",
                    "vcp": vcp_map,
                    "inputs": clean_inputs,
                })

        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass

        # Если найдено несколько экранов, ставим активным последний (внешний монитор)
        if self.monitors:
            self.current_idx = len(self.monitors) - 1

    @property
    def active_monitor(self):
        if not self.monitors:
            return None
        return self.monitors[self.current_idx]

    def set_vcp(self, code_hex, value):
        mon = self.active_monitor
        if not self.kmm_path or not mon:
            return False
        with self.lock:
            mon["vcp"][code_hex.upper()] = int(value)
            return self._run_hidden(["/SetValue", mon["id"], str(code_hex), str(int(value))])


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

    def set_accent(self, color):
        self.accent = color
        self._draw()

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
        self.config_path = self._get_config_path()
        self.cfg = self._load_config()
        self.lang = self.cfg.get("lang", "ru")
        self.theme_name = self.cfg.get("theme", "Neutral")
        self.accent = ACCENT_THEMES.get(self.theme_name, "#4DA3FF")

        self.ddc = UniversalDDC()

        self.root = tk.Tk()
        self.root.title("Universal Display OSD")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.96)
        self.root.configure(bg="#111318")

        self.width = 360
        self.height = 430
        self._position_bottom_right()

        self._drag_x = 0
        self._drag_y = 0
        self.active_tab = "source"
        self.source_cards = {}
        self.sliders = {}

        self._build_ui()
        self._populate_active_monitor()
        self._start_hotkey_listener()

        self.root.bind("<Escape>", lambda e: self.root.iconify())
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _get_config_path(self):
        base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base, "universal_osd_config.json")

    def _load_config(self):
        if os.path.isfile(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"lang": "ru", "theme": "Neutral", "custom_labels": {}}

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

        # --- Шапка ---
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
        title_lbl.pack(side="left", padx=10)
        title_lbl.bind("<Button-1>", self._start_drag)
        title_lbl.bind("<B1-Motion>", self._do_drag)

        # Кнопка закрытия
        close_btn = tk.Label(header, text="✕", bg="#151821", fg="#8B95A5", font=("Segoe UI", 10), cursor="hand2", width=3)
        close_btn.pack(side="right", fill="y")
        close_btn.bind("<Button-1>", lambda e: self.on_close())
        close_btn.bind("<Enter>", lambda e: close_btn.config(fg="#FFFFFF", bg="#C62828"))
        close_btn.bind("<Leave>", lambda e: close_btn.config(fg="#8B95A5", bg="#151821"))

        # Кнопка сворачивания
        min_btn = tk.Label(header, text="—", bg="#151821", fg="#8B95A5", font=("Segoe UI", 10), cursor="hand2", width=3)
        min_btn.pack(side="right", fill="y")
        min_btn.bind("<Button-1>", lambda e: self.root.iconify())

        # Переключатель языка (RU/EN)
        lang_btn = tk.Label(
            header, text=self.lang.upper(), bg="#1E2330", fg="#CBD5E1",
            font=("Segoe UI Bold", 8), cursor="hand2", padx=6, pady=2
        )
        lang_btn.pack(side="right", padx=4, pady=10)
        lang_btn.bind("<Button-1>", lambda e: self._toggle_lang())

        # Переключатель акцентного цвета (кружок)
        theme_btn = tk.Label(header, text="●", bg="#151821", fg=self.accent, font=("Segoe UI", 12), cursor="hand2", padx=4)
        theme_btn.pack(side="right")
        theme_btn.bind("<Button-1>", lambda e: self._cycle_theme())

        # --- Вкладки ---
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

        # --- Основная область ---
        self.content = tk.Frame(outer, bg="#171B24", highlightbackground="#232836", highlightthickness=1)
        self.content.pack(fill="both", expand=True, padx=14, pady=(4, 8))

        self.pages = {
            "source": tk.Frame(self.content, bg="#171B24"),
            "picture": tk.Frame(self.content, bg="#171B24"),
            "color": tk.Frame(self.content, bg="#171B24"),
        }

        # --- Подвал ---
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
        inputs = mon["inputs"] if mon else [15, 6, 5]
        cur_inp = vcp.get("60", inputs[0] if inputs else 15)

        # 1. Страница входов (динамическая под любой монитор)
        p_src = self.pages["source"]
        for w in p_src.winfo_children():
            w.destroy()
        self.source_cards.clear()

        tk.Label(p_src, text=self.t("sec_inputs"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
            anchor="w", padx=14, pady=(12, 8)
        )

        for code in inputs:
            port_name = STANDARD_INPUT_NAMES.get(code, f"Input #{code}")
            card = tk.Frame(p_src, bg="#1E2330", highlightbackground="#2A3142", highlightthickness=1, cursor="hand2")
            card.pack(fill="x", padx=14, pady=5)

            ind = tk.Frame(card, bg="#2A3142", width=4)
            ind.pack(side="left", fill="y")

            inner = tk.Frame(card, bg="#1E2330")
            inner.pack(side="left", fill="both", expand=True, padx=12, pady=10)

            lbl_name = tk.Label(inner, text=port_name, bg="#1E2330", fg="#F8FAFC", font=("Segoe UI Bold", 10))
            lbl_name.pack(anchor="w")

            lbl_badge = tk.Label(card, text=f"VCP {code}", bg="#1E2330", fg="#64748B", font=("Segoe UI", 8))
            lbl_badge.pack(side="right", padx=12)

            self.source_cards[code] = (card, ind, inner, lbl_name, lbl_badge)
            for w in (card, ind, inner, lbl_name, lbl_badge):
                w.bind("<Button-1>", lambda e, c=code: self.select_input(c))

        self._highlight_input(cur_inp)

        # 2. Страница экрана (только поддерживаемые ползунки)
        p_pic = self.pages["picture"]
        for w in p_pic.winfo_children():
            w.destroy()
        self.sliders.clear()

        box = tk.Frame(p_pic, bg="#171B24")
        box.pack(fill="x", padx=14, pady=(12, 4))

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
                s.pack(fill="x", pady=3)
                self.sliders[key] = s

        tk.Label(p_pic, text=self.t("sec_presets"), bg="#171B24", fg="#64748B", font=("Segoe UI Bold", 8)).pack(
            anchor="w", padx=14, pady=(10, 6)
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

        # 3. Страница RGB
        p_col = self.pages["color"]
        for w in p_col.winfo_children():
            w.destroy()

        cbox = tk.Frame(p_col, bg="#171B24")
        cbox.pack(fill="x", padx=14, pady=(14, 4))

        for key, code, title in [("red", "16", self.t("red")), ("green", "18", self.t("green")), ("blue", "1A", self.t("blue"))]:
            val = vcp.get(code, 50)
            s = ModernSlider(cbox, title, code, self.ddc, accent=self.accent, initial=val)
            s.pack(fill="x", pady=5)
            self.sliders[key] = s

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

    def apply_preset(self, br, ct):
        if "brightness" in self.sliders:
            self.sliders["brightness"].set_value_ui(br)
        if "contrast" in self.sliders:
            self.sliders["contrast"].set_value_ui(ct)
        def worker():
            self.ddc.set_vcp("10", br)
            self.ddc.set_vcp("12", ct)
        threading.Thread(target=worker, daemon=True).start()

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
