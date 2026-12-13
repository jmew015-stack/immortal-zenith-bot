import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
import time
from datetime import datetime
from typing import Dict, Optional

from config import Config
from storage import Storage
from vision import GameWindow, Region, ScreenCapture
from ocr import format_number, parse_weapon_xp, parse_mastery, parse_essence, recognize_text
from combat import CombatController, Mode
from recovery import RecoveryController


class App:
    def __init__(self):
        self.cfg = Config()
        self.db = Storage()
        self.win = GameWindow("Immortal Zenith")
        self.cap = ScreenCapture()
        self.combat: Optional[CombatController] = None
        self.recovery: Optional[RecoveryController] = None

        # Сессия
        self.wins = 0
        self.currency = 0
        self.weapon_xp = 0
        self.weapon_type = "Spear"
        self.essence: Dict[str, int] = {}
        self.manuals = 0
        self.materials = 0
        self.equipment = 0
        self.consumables = 0

        self._last_victory_ts = 0.0
        self._enemy = "Неизвестный"

        self.root = tk.Tk()
        self.root.title("⚔ Immortal Zenith Bot")
        self.root.geometry("1160x740")
        self.root.minsize(1000, 650)
        self.root.configure(bg="#1e1e2e")

        self._build()
        self._load_cfg()
        self._ui_loop()

    # ---------- UI ----------
    def _build(self):
        self._style()
        self._status_bar()

        main = tk.Frame(self.root, bg="#1e1e2e")
        main.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left = tk.Frame(main, bg="#1e1e2e")
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        right = tk.Frame(main, bg="#1e1e2e")
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))

        self._limit_block(left)
        self._focus_block(left)
        self._rotation_block(left)
        self._tech_block(right)
        self._hp_block(right)

        bot = tk.Frame(self.root, bg="#1e1e2e")
        bot.pack(fill=tk.X, padx=10, pady=(0, 5))
        self.enemy_lbl = tk.Label(bot, text=f"Противник: {self._enemy}",
                                  fg="#cdd6f4", bg="#1e1e2e", font=("Segoe UI", 10))
        self.enemy_lbl.pack(side=tk.LEFT)
        ttk.Button(bot, text="⚙ Калибровка", command=self._calib).pack(side=tk.RIGHT)

        low = tk.Frame(self.root, bg="#1e1e2e")
        low.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self._summary_block(low)
        self._feed_block(low)

        ex = tk.Frame(self.root, bg="#1e1e2e")
        ex.pack(fill=tk.X, padx=10, pady=(0, 10))
        ttk.Button(ex, text="📥 Экспорт CSV", command=self._export).pack(side=tk.RIGHT, padx=5)
        ttk.Button(ex, text="🗑 Очистить ленту", command=self._clear_feed).pack(side=tk.RIGHT, padx=5)

    def _style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("TFrame", background="#1e1e2e")
        s.configure("TLabel", background="#1e1e2e", foreground="#cdd6f4", font=("Segoe UI", 10))
        s.configure("TButton", background="#585b70", foreground="#cdd6f4", font=("Segoe UI", 10))
        s.configure("TLabelframe", background="#1e1e2e", foreground="#b4befe")
        s.configure("TLabelframe.Label", background="#1e1e2e", foreground="#b4befe",
                    font=("Segoe UI", 10, "bold"))
        s.map("TButton", background=[("active", "#89b4fa")])

    def _status_bar(self):
        f = tk.Frame(self.root, bg="#181825", height=40)
        f.pack(fill=tk.X)
        f.pack_propagate(False)
        self.status_lbl = tk.Label(f, text="Статус: ⚪ Ожидание",
                                   fg="#cdd6f4", bg="#181825", font=("Segoe UI", 10))
        self.status_lbl.pack(side=tk.LEFT, padx=10)
        self.focus_lbl = tk.Label(f, text="Фокус: ?",
                                  fg="#cdd6f4", bg="#181825", font=("Segoe UI", 10))
        self.focus_lbl.pack(side=tk.LEFT, padx=10)
        self.calib_lbl = tk.Label(f, text="Калибровка: ?",
                                  fg="#cdd6f4", bg="#181825", font=("Segoe UI", 10))
        self.calib_lbl.pack(side=tk.LEFT, padx=10)
        bf = tk.Frame(f, bg="#181825")
        bf.pack(side=tk.RIGHT, padx=10)
        self.start_btn = ttk.Button(bf, text="▶ Start", command=self._start)
        self.start_btn.pack(side=tk.LEFT, padx=2)
        self.pause_btn = ttk.Button(bf, text="⏸ Pause", command=self._pause, state=tk.DISABLED)
        self.pause_btn.pack(side=tk.LEFT, padx=2)
        self.stop_btn = ttk.Button(bf, text="⏹ Stop", command=self._stop, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=2)

    def _limit_block(self, p):
        f = ttk.LabelFrame(p, text="Лимит побед", padding=10)
        f.pack(fill=tk.X, pady=5)
        self.limit_var = tk.BooleanVar(value=self.cfg.win_limit_enabled)
        ttk.Checkbutton(f, text="Включить", variable=self.limit_var,
                        command=self._on_limit_change).pack(side=tk.LEFT)
        tk.Label(f, text="Цель:", fg="#cdd6f4", bg="#1e1e2e").pack(side=tk.LEFT, padx=(10, 5))
        self.limit_ent = tk.Entry(f, width=6, bg="#313244", fg="#cdd6f4",
                                  insertbackground="#cdd6f4")
        self.limit_ent.insert(0, str(self.cfg.win_limit_target))
        self.limit_ent.pack(side=tk.LEFT)
        self.limit_ent.bind("<FocusOut>", lambda e: self._save_limit())
        self.prog_lbl = tk.Label(f, text="Прогресс: 0/∞", fg="#cdd6f4", bg="#1e1e2e")
        self.prog_lbl.pack(side=tk.LEFT, padx=10)

    def _focus_block(self, p):
        f = ttk.LabelFrame(p, text="Focus", padding=10)
        f.pack(fill=tk.X, pady=5)
        self.focus_var = tk.BooleanVar(value=self.cfg.use_focus)
        ttk.Checkbutton(f, text="Использовать Focus", variable=self.focus_var,
                        command=self._on_focus_change).pack()

    def _rotation_block(self, p):
        f = ttk.LabelFrame(p, text="Режим ротации", padding=10)
        f.pack(fill=tk.X, pady=5)
        self.rot_var = tk.StringVar(value=self.cfg.rotation_mode)
        modes = [
            ("A", "A — Строгий приоритет",
             "Всегда бьёт самой сильной доступной техникой.\nЕсли 2 нет — бьёт 1, потом 3..."),
            ("B", "B — Последовательная ротация",
             "Бьёт строго по очереди 1→2→3→4.\nПока 2 на КД — долбит обычной A."),
            ("C", "C — Приоритет + повторная проверка",
             "Как A, но после каждого действия\nснова проверяет топ-приоритет."),
        ]
        for mid, label, tip in modes:
            row = tk.Frame(f, bg="#1e1e2e")
            row.pack(fill=tk.X, pady=2)
            ttk.Radiobutton(row, text=label, variable=self.rot_var,
                            value=mid, command=self._on_rot_change).pack(side=tk.LEFT)
            hb = tk.Label(row, text="[?]", fg="#89b4fa", bg="#1e1e2e",
                          cursor="hand2", font=("Segoe UI", 10, "underline"))
            hb.pack(side=tk.LEFT, padx=5)
            hb.bind("<Enter>", lambda e, t=tip: self.tip_lbl.configure(text=t))
            hb.bind("<Leave>", lambda e: self.tip_lbl.configure(
                text="(наведи на ? — всплывёт пример)"))
        self.tip_lbl = tk.Label(f, text="(наведи на ? — всплывёт пример)",
                                fg="#6c7086", bg="#1e1e2e",
                                font=("Segoe UI", 9, "italic"))
        self.tip_lbl.pack(anchor=tk.W, pady=(5, 0))

    def _tech_block(self, p):
        f = ttk.LabelFrame(p, text="Слоты техник", padding=10)
        f.pack(fill=tk.X, pady=5)
        self.tech_vars: Dict[int, Dict] = {}
        for slot in range(1, 7):
            row = tk.Frame(f, bg="#1e1e2e")
            row.pack(fill=tk.X, pady=2)
            tk.Label(row, text="↑↓", fg="#6c7086", bg="#1e1e2e", width=3).pack(side=tk.LEFT)
            tk.Label(row, text=str(slot), fg="#cdd6f4", bg="#1e1e2e", width=2).pack(side=tk.LEFT)
            s = self.cfg.get_slot(slot)
            var = tk.BooleanVar(value=s["enabled"])
            ttk.Checkbutton(row, variable=var,
                            command=lambda sl=slot, v=var: self._on_tech_toggle(sl, v)).pack(side=tk.LEFT)
            nv = tk.StringVar(value=s["name"])
            ent = tk.Entry(row, textvariable=nv, bg="#313244", fg="#cdd6f4",
                           insertbackground="#cdd6f4", width=25)
            ent.pack(side=tk.LEFT, padx=5)
            ent.bind("<FocusOut>", lambda e, sl=slot, v=nv: self._on_tech_name(sl, v))
            self.tech_vars[slot] = {"enabled": var, "name": nv}

    def _hp_block(self, p):
        f = ttk.LabelFrame(p, text="HP и восстановление", padding=10)
        f.pack(fill=tk.X, pady=5)
        self.hp_lbl = tk.Label(f, text="HP: — / —", fg="#cdd6f4", bg="#1e1e2e",
                               font=("Segoe UI", 11, "bold"))
        self.hp_lbl.pack(anchor=tk.W)
        self.crit_lbl = tk.Label(f, text="", fg="#f38ba8", bg="#1e1e2e",
                                 font=("Segoe UI", 10, "bold"))
        self.crit_lbl.pack(anchor=tk.W)
        fields = [
            ("Крит. порог:", "hp_critical_percent", "%"),
            ("Цель регена:", "hp_regen_target_percent", "%"),
            ("Реген:", "hp_regen_rate", "HP/сек"),
        ]
        for lbl, key, unit in fields:
            row = tk.Frame(f, bg="#1e1e2e")
            row.pack(fill=tk.X, pady=2)
            tk.Label(row, text=lbl, fg="#cdd6f4", bg="#1e1e2e").pack(side=tk.LEFT)
            ent = tk.Entry(row, width=6, bg="#313244", fg="#cdd6f4", insertbackground="#cdd6f4")
            ent.insert(0, str(self.cfg.get(key)))
            ent.pack(side=tk.LEFT, padx=5)
            tk.Label(row, text=unit, fg="#cdd6f4", bg="#1e1e2e").pack(side=tk.LEFT)
            ent.bind("<FocusOut>", lambda e, k=key, en=ent: self._save_hp(k, en))
        self.regen_lbl = tk.Label(f, text="Время до цели: —", fg="#cdd6f4", bg="#1e1e2e")
        self.regen_lbl.pack(anchor=tk.W, pady=(5, 0))
        self.calc_lbl = tk.Label(f, text="Расчётное HP: —", fg="#a6e3a1", bg="#1e1e2e")
        self.calc_lbl.pack(anchor=tk.W)

    def _summary_block(self, p):
        f = ttk.LabelFrame(p, text="Сводка сессии", padding=10)
        f.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        self.sum_lbls: Dict[str, tk.Label] = {}
        lines = [
            ("wins", "🏆 Победы: 0"),
            ("currency", "💰 Валюта: 0"),
            ("weapon_xp", "⚔ Spear: +0 XP"),
            ("essence", "Essence: —"),
            ("manuals", "Manuals 0"),
            ("materials", "Materials 0"),
            ("equipment", "Equipment 0"),
            ("consumables", "Consumables 0"),
        ]
        for k, d in lines:
            lb = tk.Label(f, text=d, fg="#cdd6f4", bg="#1e1e2e",
                          font=("Segoe UI", 10), anchor=tk.W)
            lb.pack(fill=tk.X, pady=1)
            self.sum_lbls[k] = lb

    def _feed_block(self, p):
        f = ttk.LabelFrame(p, text="Лента добычи", padding=10)
        f.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))
        self.feed = scrolledtext.ScrolledText(f, bg="#11111b", fg="#cdd6f4",
                                              font=("Consolas", 10), wrap=tk.WORD,
                                              height=15, state=tk.DISABLED)
        self.feed.pack(fill=tk.BOTH, expand=True)

    # ---------- Handlers ----------
    def _load_cfg(self):
        self.limit_var.set(self.cfg.win_limit_enabled)
        self.limit_ent.delete(0, tk.END)
        self.limit_ent.insert(0, str(self.cfg.win_limit_target))
        self.focus_var.set(self.cfg.use_focus)
        self.rot_var.set(self.cfg.rotation_mode)
        self._upd_prog()

    def _upd_prog(self):
        t = self.cfg.win_limit_target if self.cfg.win_limit_enabled else "∞"
        self.prog_lbl.configure(text=f"Прогресс: {self.wins}/{t}")

    def _on_limit_change(self):
        self.cfg.win_limit_enabled = self.limit_var.get()
        self._upd_prog()

    def _save_limit(self):
        try:
            v = int(self.limit_ent.get())
            if v > 0:
                self.cfg.win_limit_target = v
                self._upd_prog()
        except ValueError:
            pass

    def _on_focus_change(self):
        self.cfg.use_focus = self.focus_var.get()
        if self.combat:
            self.combat.use_focus = self.focus_var.get()

    def _on_rot_change(self):
        m = self.rot_var.get()
        self.cfg.rotation_mode = m
        if self.combat:
            self.combat.mode = {"A": Mode.A, "B": Mode.B, "C": Mode.C}.get(m, Mode.A)

    def _on_tech_toggle(self, slot: int, var: tk.BooleanVar):
        name = self.tech_vars[slot]["name"].get()
        self.cfg.set_slot(slot, var.get(), name)

    def _on_tech_name(self, slot: int, var: tk.StringVar):
        name = var.get().strip()
        en = self.tech_vars[slot]["enabled"].get()
        self.cfg.set_slot(slot, en, name)

    def _save_hp(self, key: str, ent: tk.Entry):
        try:
            v = float(ent.get())
            if v >= 0:
                self.cfg.set(key, int(v) if key != "hp_regen_rate" else v)
        except ValueError:
            pass

    # ---------- Combat flow ----------
    def _start(self):
        if not self.win.find():
            messagebox.showerror("Ошибка", "Окно игры не найдено. Запустите Immortal Zenith.")
            return
        self._running = True
        self.start_btn.configure(state=tk.DISABLED)
        self.pause_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.NORMAL)
        self.status_lbl.configure(text="Статус: 🟢 В бою")

        slots = []
        for s in range(1, 7):
            slots.append({
                "slot": s,
                "enabled": self.tech_vars[s]["enabled"].get(),
                "name": self.tech_vars[s]["name"].get(),
            })

        self.combat = CombatController(
            win=self.win, cap=self.cap,
            on_victory=self._on_victory,
            on_defeat=self._on_defeat,
            on_critical=self._on_crit,
        )
        self.combat.slots = slots
        self.combat.use_focus = self.focus_var.get()
        self.combat.mode = {"A": Mode.A, "B": Mode.B, "C": Mode.C}.get(
            self.cfg.rotation_mode, Mode.A)
        self.combat.hp_crit_pct = self.cfg.hp_critical_percent
        self.combat.hp_regen_pct = self.cfg.hp_regen_target_percent
        self.combat.hp_regen_rate = self.cfg.hp_regen_rate

        self.recovery = RecoveryController(
            win=self.win, cap=self.cap,
            on_complete=self._on_recovery_done,
            on_error=lambda m: self.root.after(0, lambda: self._feed_add(f"⚠ {m}")),
        )

        self.win.start_monitor(
            on_lost=lambda: self.root.after(0, self._focus_lost),
            on_gained=lambda: self.root.after(0, self._focus_gained),
        )

        self.combat.start(self._enemy)

    def _pause(self):
        if self.combat:
            self.combat.pause()
            self.status_lbl.configure(text="Статус: ⏸ Пауза")

    def _stop(self):
        self._running = False
        if self.combat:
            self.combat.stop()
        if self.recovery:
            self.recovery.stop()
        self.win.stop_monitor()
        self.start_btn.configure(state=tk.NORMAL)
        self.pause_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.DISABLED)
        self.status_lbl.configure(text="Статус: ⏹ Остановлен")

    def _focus_lost(self):
        self.focus_lbl.configure(text="Фокус: ✗", fg="#f38ba8")
        if self.combat:
            self.combat.pause()

    def _focus_gained(self):
        self.focus_lbl.configure(text="Фокус: ✓", fg="#a6e3a1")
        if self.combat and self.combat.state.paused:
            self.combat.resume()

    def _on_crit(self):
        self.root.after(0, lambda: self.crit_lbl.configure(text="[CRIT ⚠]"))

    def _on_victory(self, enemy, hp_min, hp_last, hp_max, critical):
        now = time.time()
        if now - self._last_victory_ts < 2.0:
            return
        self._last_victory_ts = now

        # Лимит — наивысший приоритет
        if self.cfg.win_limit_enabled and self.wins >= self.cfg.win_limit_target:
            self.root.after(0, self._stop)
            self.root.after(0, lambda: self._feed_add("Лимит побед достигнут — стоп"))
            return

        self.wins += 1
        self.root.after(0, self._upd_prog)
        self.root.after(0, lambda: self.sum_lbls["wins"].configure(text=f"🏆 Победы: {self.wins}"))

        bid = self.db.add_battle(enemy, "victory", int(hp_min), int(hp_last), int(hp_max), 0)

        if critical:
            self.root.after(0, lambda: self._feed_add(f"Крит HP — восстановление"))
            self.root.after(0, lambda: self.status_lbl.configure(text="Статус: 🔄 Восстановление"))
            self.recovery.start(
                hp_current=hp_last, hp_max=hp_max,
                target_pct=self.cfg.hp_regen_target_percent,
                rate=self.cfg.hp_regen_rate,
                enemy=enemy,
            )
        else:
            self.root.after(0, lambda: self.combat.start(enemy))

    def _on_defeat(self, enemy, hp_min, hp_last, hp_max):
        self.db.add_battle(enemy, "defeat", int(hp_min), int(hp_last), int(hp_max), 0)
        self.root.after(0, lambda: self._feed_add(f"Поражение: {enemy}"))
        self.root.after(0, self._stop)

    def _on_recovery_done(self, enemy: str):
        self.root.after(0, lambda: self._feed_add(f"HP восстановлен — поиск {enemy}"))
        self.root.after(0, lambda: self.crit_lbl.configure(text=""))
        self.root.after(0, lambda: self.status_lbl.configure(text="Статус: 🟢 В бою"))
        self.root.after(0, lambda: self.combat.start(enemy))

    # ---------- UI loop ----------
    def _ui_loop(self):
        if self.recovery and self.recovery.state.active:
            est = self.recovery.current_hp_estimate()
            rem = self.recovery.remaining_time()
            self.calc_lbl.configure(
                text=f"Расчётное HP: {format_number(est)} / {format_number(self.recovery.state.hp_max)}")
            m, s = int(rem // 60), int(rem % 60)
            self.regen_lbl.configure(text=f"Время до цели: {m} мин {s} сек")
        self.root.after(1000, self._ui_loop)

    def _feed_add(self, text: str):
        self.feed.configure(state=tk.NORMAL)
        ts = datetime.now().strftime("%H:%M:%S")
        self.feed.insert(tk.END, f"{ts}  {text}\n")
        self.feed.see(tk.END)
        self.feed.configure(state=tk.DISABLED)

    def _clear_feed(self):
        self.feed.configure(state=tk.NORMAL)
        self.feed.delete("1.0", tk.END)
        self.feed.configure(state=tk.DISABLED)

    def _export(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv",
                                         filetypes=[("CSV", "*.csv")])
        if p:
            self.db.export_csv(p)
            messagebox.showinfo("Экспорт", f"Сохранено: {p}")

    def _calib(self):
        messagebox.showinfo("Калибровка",
            "1. Разверните окно игры.\n"
            "2. Убедитесь, что оно активно и не перекрыто.\n"
            "3. Нажмите Start — бот сам определит области.\n"
            "4. Если распознавание нестабильно — измените размер окна и повторите.")

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.mainloop()

    def _close(self):
        self._stop()
        self.db.close()
        self.cap.close()
        self.root.destroy()


if __name__ == "__main__":
    App().run()
