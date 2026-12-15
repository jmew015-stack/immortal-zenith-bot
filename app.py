"""
Immortal Zenith Bot — режим A + отслеживание клавиш A и R (ульт).
При нажатии A или R бот фиксирует раунд и ждёт его смены.
"""
import csv, ctypes, difflib, os, re, sqlite3, threading, time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
from datetime import datetime
from pathlib import Path
import cv2, mss, numpy as np, pydirectinput, win32gui, win32api, win32con
from rapidocr_onnxruntime import RapidOCR

pydirectinput.PAUSE = 0.02

APP_DIR = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "ImmortalZenithBot"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = APP_DIR / "loot.sqlite3"

REG = {
    "beasts_health": (0.02, 0.13, 0.34, 0.175),
    "focus":        (0.03, 0.38, 0.20, 0.43),
    "enemy_name":   (0.35, 0.45, 0.65, 0.49),
    "list":         (0.05, 0.20, 0.95, 0.90),
    "rewards":      (0.15, 0.70, 0.15, 0.85),
}
ROUND_BAND = (0.02, 0.10, 0.42, 0.20)
TECH_Y = (0.60, 0.75)
TECH_X = (0.02, 0.196)
BTN_ZONES = [
    (0.55, 0.68, 0.35, 0.65),
    (0.50, 0.72, 0.25, 0.75),
    (0.45, 0.75, 0.15, 0.85),
    (0.40, 0.80, 0.00, 0.50),
]
MAX_RETRY = 5
RETRY_DELAY = 0.2
ANIM_WAIT = 0.5
ROUND_WAIT_TIMEOUT = 5.0  # таймаут ожидания смены раунда после ручного действия

# Клавиши для отслеживания ручных действий
KEY_A = ord('A')
KEY_R = ord('R')  # клавиша "ульт" (поменяй, если у тебя другая)

def crop_rel(frame, rel):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = int(rel[0]*w), int(rel[1]*h), int(rel[2]*w), int(rel[3]*h)
    return frame[max(0,y1):y2, max(0,x1):x2]

def db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS battles(id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT, enemy TEXT, result TEXT, hp_min INT, hp_last INT, hp_max INT, loot TEXT)""")
    return con

def find_hp_strip(frame):
    if frame is None: return None
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.bitwise_or(cv2.inRange(hsv, np.array([0,100,100]), np.array([10,255,255])),
                          cv2.inRange(hsv, np.array([160,100,100]), np.array([180,255,255])))
    search = mask[h//2:, :w//2]
    if search.size == 0: return None
    row_sums = np.sum(search, axis=1)
    if np.max(row_sums) < 50: return None
    best_row = int(np.argmax(row_sums)) + h//2
    return (max(0,best_row-25), min(h,best_row+25), 0, min(w, int(w*0.55)))

def normalize_ocr(s):
    return s.upper().replace('I','1').replace('l','1').replace('O','0').replace('S','5').replace('B','8').replace('Z','2').replace('G','6').replace('T','7')

def find_round_number(frame, ocr_func):
    crop = crop_rel(frame, ROUND_BAND)
    if crop.size == 0: return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    big = cv2.resize(thresh, (thresh.shape[1]*2, thresh.shape[0]*2), interpolation=cv2.INTER_CUBIC)
    items = ocr_func(big)
    if not items: return None
    for it in items:
        if len(it) < 2: continue
        raw = str(it[1]).strip()
        norm = normalize_ocr(raw)
        m = re.search(r'ROUND\s*[:·]?\s*(\d+)', norm)
        if m: return int(m.group(1))
        if difflib.SequenceMatcher(None, 'ROUND', norm).ratio() >= 0.6:
            m2 = re.search(r'(\d+)', norm)
            if m2: return int(m2.group(1))
        m3 = re.search(r'RO[UN]{1,2}D\s*[:·]?\s*([0-9]+)', norm)
        if m3: return int(m3.group(1))
    return None

def is_rewards_screen(text):
    if not text: return False
    if re.search(r'Victory', text, re.I): return True
    if re.search(r'Mastery|Lv\s*\d', text, re.I): return True
    if re.search(r'\[[DCBAS]\+?\]', text, re.I): return True
    if re.search(r'\+\s*\d', text): return True
    if re.search(r'\d+\s*XP', text, re.I): return True
    if re.search(r'Equipment|Materials|Manual', text, re.I): return True
    return False

def locate_buttons_in_zone(frame, y1, y2, x1, x2):
    H, W = frame.shape[:2]
    sy1, sy2 = int(y1*H), int(y2*H)
    sx1, sx2 = int(x1*W), int(x2*W)
    if sy2 <= sy1 or sx2 <= sx1: return None, None
    band = frame[sy1:sy2, sx1:sx2]
    if band.size == 0: return None, None
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, np.array([40, 80, 40]), np.array([90, 255, 255]))
    dark = cv2.inRange(hsv, np.array([0, 0, 0]), np.array([180, 255, 70]))
    def find_rects(mask):
        out = []
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            x, y, w, h = cv2.boundingRect(c)
            if 40 <= w <= 200 and 20 <= h <= 80:
                out.append((x, y, w, h))
        return sorted(out, key=lambda r: r[0])
    greens = find_rects(green); darks = find_rects(dark)
    again = ret = None
    if greens:
        x, y, w, h = greens[0]; again = (sx1 + x + w/2, sy1 + y + h/2)
    if darks:
        x, y, w, h = darks[-1]; ret = (sx1 + x + w/2, sy1 + y + h/2)
    return again, ret

def parse_number(t):
    m = re.search(r'([0-9]+[.,]?[0-9]*)\s*([KkMm])?', t)
    if not m: return 0.0
    v = float(m.group(1).replace(',', '.')); s = (m.group(2) or '').upper()
    return v*1_000 if s=='K' else v*1_000_000 if s=='M' else v

def fmt_num(v):
    if v>=1_000_000: return f"{v/1_000_000:.2f} M".replace('.00','')
    if v>=1_000: return f"{v/1_000:.2f} K".replace('.00','')
    return str(int(v))

def parse_hp(line):
    if '/' not in line: return None
    a,b = line.split('/',1); c,m = parse_number(a),parse_number(b)
    return (c,m) if c>0 and m>0 else None

def parse_hp_from_ocr(text):
    for ln in text.split('\n'):
        if re.search(r'\bHP\b', ln, re.I) and '/' in ln:
            hp = parse_hp(ln)
            if hp: return hp
    for ln in text.split('\n'):
        if 'M' in ln and '/' in ln:
            hp = parse_hp(ln)
            if hp: return hp
    return None

def tech_ok(t):
    if re.search(r'\bLow\b', t, re.I): return False
    if re.search(r'\bCD\s*\d+', t, re.I): return False
    return True

def focus_ready(t):
    u=t.strip().upper()
    return bool(u) and 'FOCUS' not in u

def names_match(s,f):
    s=s.strip().rstrip('.').rstrip('...').lower(); f=f.strip().rstrip('.').rstrip('...').lower()
    if not s or not f: return 0.0
    if s in f or f in s: return 1.0
    return difflib.SequenceMatcher(None,s,f).ratio()

def is_xp(t):
    return bool(re.search(r'\b(xp|exp|experience|mastery)\b|опыт', t, re.I))

class Tooltip:
    def __init__(self,w,text):
        self.w=w; self.text=text; self.top=None
        w.bind("<Enter>",self.show); w.bind("<Leave>",self.hide)
    def show(self,e):
        if self.top: return
        self.top=tk.Toplevel(self.w); self.top.wm_overrideredirect(True)
        self.top.attributes("-topmost",True)
        tk.Label(self.top,text=self.text,justify="left",bg="#313244",fg="#cdd6f4",
                 font=("Segoe UI",10),padx=8,pady=6,bd=1).pack()
        self.top.geometry(f"+{self.w.winfo_rootx()+20}+{self.w.winfo_rooty()+20}")
    def hide(self,e):
        if self.top: self.top.destroy(); self.top=None

class Indicator(tk.Label):
    C={"off":"#6c7086","ok":"#a6e3a1","bad":"#f38ba8"}
    def __init__(self,p,label):
        super().__init__(p,text="●",font=("Segoe UI",14,"bold"),fg=self.C["off"],bg="#1e1e2e")
        self.lab=tk.Label(p,text=label,fg="#cdd6f4",bg="#1e1e2e",font=("Segoe UI",9))
    def state(self,s): self.configure(fg=self.C.get(s,self.C["off"]))
    def pack2(self,side="left",padx=4):
        self.pack(side=side,padx=(padx,0)); self.lab.pack(side=side,padx=(2,padx))

class Bot:
    def __init__(self,ui):
        self.ui=ui; self.engine=RapidOCR()
        self.running=False; self.paused=False; self.thread=None
        self.wins=0; self.last_victory=0.0; self.seen_victory=False; self.victory_stuck=0.0
        self.saved_enemy=None; self.critical=False
        self.hp_min=0.0; self.hp_last=0.0; self.hp_max=0.0
        self.last_hash=0; self.last_action=0.0; self.last_screen=0.0; self.last_hp=0.0
        self.recovery=False; self.rec_start=0.0; self.rec_dur=0.0; self.rec_hp=0.0
        self._hwnd=None; self._W=0; self._H=0
        self.interval=0.4; self.use_focus=True; self.mode="A"; self.slots=[]
        self.hp_crit=25; self.hp_target=90; self.hp_rate=500
        self.limit_on=False; self.limit=100
        self.cur=0; self.wxp=0; self.wtype="Spear"; self.ess={}; self.man=0; self.mat=0
        self.equip=0; self.cons=0
        self.hp_region_cache=None; self.hp_fail_count=0; self.hp_read_first=False
        self.cached_again=None; self.cached_return=None
        self.battle_ended=False; self.hp_invalid_count=0
        self.current_round=None
        self.rot_index=0
        self.debug_logs=[]
        # ── НОВОЕ: отслеживание ручных действий ──
        self.user_action_pending = False
        self.user_action_key = None
        self.last_key_a_state = False
        self.last_key_r_state = False

    def log(self,msg):
        line=f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {msg}"
        self.debug_logs.append(line)
        if len(self.debug_logs)>2000: self.debug_logs=self.debug_logs[-1000:]
        self.ui.root.after(0,lambda: self.ui.feed_add_debug(line))

    def start(self):
        self._sync(); self.hp_region_cache=None; self.hp_fail_count=0
        self.hp_read_first=False; self.debug_logs=[]
        self.cached_again=None; self.cached_return=None
        self.battle_ended=False; self.hp_invalid_count=0
        self.current_round=None; self.rot_index=0
        self.user_action_pending=False; self.user_action_key=None
        self.last_key_a_state=False; self.last_key_r_state=False
        self.log("=== Сессия запущена ===")
        if self.running: self.paused=False; self.ui.status.set("Работает"); return
        self.running=True; self.paused=False
        self.thread=threading.Thread(target=self.loop,daemon=True); self.thread.start()
        self.ui.status.set("Работает")
    def pause(self):
        if self.running: self.paused=True; self.ui.status.set("Пауза"); self.log("Пауза")
    def resume(self):
        if self.running: self.paused=False; self.ui.status.set("Работает"); self.log("Возобновлено")
    def stop(self):
        self.running=False; self.paused=False; self.recovery=False; self.ui.status.set("Остановлен")
        self.log("=== Сессия остановлена ===")

    def test_round(self):
        """Кнопка Тест — показывает координаты областей OCR раунда и HP."""
        h=self.hwnd()
        if not h or not self.active():
            self.log("ТЕСТ: окно игры не активно"); return
        frame=self.capture(h)
        if frame is None:
            self.log("ТЕСТ: не удалось захватить экран"); return
        self._H,self._W=frame.shape[:2]
        self.log(f"=== ДИАГНОСТИКА ОБЛАСТЕЙ OCR ===")
        self.log(f"Размер кадра: {self._W}x{self._H} пикселей")
        rx1, ry1 = int(ROUND_BAND[0]*self._W), int(ROUND_BAND[1]*self._H)
        rx2, ry2 = int(ROUND_BAND[2]*self._W), int(ROUND_BAND[3]*self._H)
        self.log(f"--- Область OCR РАУНДА ---")
        self.log(f"Пиксели: x={rx1}-{rx2}, y={ry1}-{ry2}")
        self.log(f"Доли: ({ROUND_BAND[0]:.2f}, {ROUND_BAND[1]:.2f}, {ROUND_BAND[2]:.2f}, {ROUND_BAND[3]:.2f})")
        r=find_round_number(frame, self._do_ocr_big)
        if r is None:
            self.log(f"Результат: раунд НЕ распознан")
        else:
            self.log(f"Результат: раунд = {r}")
            self.current_round = r
            self.ui.root.after(0, self.ui.show_round, r)
        crop_round = crop_rel(frame, ROUND_BAND)
        gray = cv2.cvtColor(crop_round, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        big = cv2.resize(thresh, (thresh.shape[1]*2, thresh.shape[0]*2), interpolation=cv2.INTER_CUBIC)
        items_round = self._do_ocr(big)
        raw_text_round = "\n".join([str(it[1]) for it in items_round if len(it)>=2])
        self.log(f"Сырой OCR (раунд): '{raw_text_round[:100]}'")
        hp_region = find_hp_strip(frame)
        self.log(f"--- Область OCR HP ---")
        if hp_region:
            y1,y2,x1,x2 = hp_region
            self.log(f"Пиксели: x={x1}-{x2}, y={y1}-{y2}")
            hp_rel = (x1/self._W, y1/self._H, x2/self._W, y2/self._H)
            self.log(f"Доли: ({hp_rel[0]:.3f}, {hp_rel[1]:.3f}, {hp_rel[2]:.3f}, {hp_rel[3]:.3f})")
            hp_crop = frame[y1:y2, x1:x2]
            hp_txt = self._text(hp_crop)
            hp = parse_hp_from_ocr(hp_txt)
            if hp:
                self.log(f"Результат: HP = {fmt_num(hp[0])} / {fmt_num(hp[1])} ({hp[0]/hp[1]*100:.1f}%)")
            else:
                self.log(f"Результат: HP не распознан")
            self.log(f"Сырой OCR (HP): '{hp_txt[:80]}'")
        else:
            self.log(f"Результат: красная полоска HP не найдена")
        self.log(f"=== КОНЕЦ ДИАГНОСТИКИ ===")

    def _sync(self):
        b=self; u=self.ui
        b.interval=max(0.05,min(5.0,u.interval.get()/1000))
        b.use_focus=u.focus_var.get(); b.mode=u.rot.get()
        b.slots=[{"slot":s,"enabled":u.t_en[s].get(),"name":u.t_ch[s].get()} for s in range(1,7)]
        b.hp_crit=u.hp_crit.get(); b.hp_target=u.hp_tg.get(); b.hp_rate=u.hp_rt.get()
        b.limit_on=u.limit_var.get(); b.limit=u.limit_ent.get()

    def hwnd(self):
        h=win32gui.FindWindow(None,"Immortal Zenith")
        if h: return h
        found=[]
        def cb(hw,_):
            if win32gui.IsWindowVisible(hw) and "Immortal Zenith" in (win32gui.GetWindowText(hw) or ""):
                found.append(hw)
        win32gui.EnumWindows(cb,None)
        return found[0] if found else None

    def active(self):
        h=self.hwnd(); return bool(h) and not win32gui.IsIconic(h) and win32gui.GetForegroundWindow()==h

    def capture(self,h):
        try:
            l,t,r,b=win32gui.GetClientRect(h); sx,sy=win32gui.ClientToScreen(h,(l,t))
            w,hh=r-l,b-t
            if w<=0 or hh<=0: return None
            with mss.mss() as s: shot=np.array(s.grab({"left":sx,"top":sy,"width":w,"height":hh}))
            return cv2.cvtColor(shot,cv2.COLOR_BGRA2BGR)
        except Exception: return None

    def click(self,h,x,y):
        sx,sy=win32gui.ClientToScreen(h,(int(x),int(y)))
        ctypes.windll.user32.SetCursorPos(sx,sy); time.sleep(0.05); pydirectinput.click()

    def _do_ocr(self,img):
        """OCR без апскейла (для кнопок, где цветовой детект)."""
        try:
            res,_=self.engine(img); return res or []
        except Exception: return []

    def _do_ocr_big(self,img):
        """OCR с апскейлом ×2 (для мелкого текста: раунд, HP, техники)."""
        try:
            h, w = img.shape[:2]
            big = cv2.resize(img, (w*2, h*2), interpolation=cv2.INTER_CUBIC)
            res,_=self.engine(big); return res or []
        except Exception: return []

    def _text(self,c):
        return "\n".join(str(i[1]) for i in self._do_ocr_big(c) if len(i)>=2)

    def _hash(self,f):
        try:
            g=cv2.cvtColor(cv2.resize(f,(8,8)),cv2.COLOR_BGR2GRAY); return int(g.mean()*1000)
        except Exception: return 0

    # ── НОВОЕ: отслеживание ручных нажатий A и R ──────────────────────────────
    def _check_user_keys(self):
        """Проверяет нажатие A или R (ульт). Возвращает ключ или None."""
        a_now = bool(win32api.GetAsyncKeyState(KEY_A) & 0x8000)
        r_now = bool(win32api.GetAsyncKeyState(KEY_R) & 0x8000)
        key = None
        # Детект фронта нажатия (переход из отпущено в нажато)
        if a_now and not self.last_key_a_state:
            key = 'A'
        elif r_now and not self.last_key_r_state:
            key = 'R (ульт)'
        self.last_key_a_state = a_now
        self.last_key_r_state = r_now
        return key

    def _handle_user_action(self, key):
        """Пользователь нажал A или R. Фиксируем раунд и ждём смены."""
        self.log(f"РУЧНОЕ ДЕЙСТВИЕ: нажато {key}")
        # Захватываем экран и читаем раунд
        frame = self.capture(self._hwnd)
        if frame is None:
            self.log("Не удалось захватить экран для фиксации раунда")
            return
        self._H,self._W=frame.shape[:2]
        r = find_round_number(frame, self._do_ocr_big)
        if r is None:
            self.log("Раунд не распознан после ручного действия — жду...")
            return
        self.current_round = r
        self.ui.root.after(0, self.ui.show_round, r)
        self.log(f"Раунд зафиксирован: {r} (после {key})")
        # Ждём смены раунда
        self._wait_for_round_change(key)

    def _wait_for_round_change(self, source_key):
        """Ждёт, пока раунд сменится после ручного действия."""
        start = time.time()
        prev = self.current_round
        while time.time() - start < ROUND_WAIT_TIMEOUT:
            if not self.running or self.paused:
                return
            frame = self.capture(self._hwnd)
            if frame is None:
                time.sleep(0.3); continue
            self._H,self._W=frame.shape[:2]
            # Проверяем Victory/Defeat
            vr = self._check_victory_or_defeat(frame)
            if vr == 'victory':
                self.log(f"Во время ожидания смены раунда обнаружен Victory (после {source_key})")
                self._enter_victory(frame)
                return
            if vr == 'defeat':
                self.log("ПОРАЖЕНИЕ во время ожидания"); self.stop()
                self.ui.root.after(0,lambda:self.ui.feed_add("Поражение")); return
            # Проверяем раунд
            new_r = find_round_number(frame, self._do_ocr_big)
            if new_r is not None and new_r > prev:
                self.current_round = new_r
                self.ui.root.after(0, self.ui.show_round, new_r)
                self.log(f"Раунд сменился: {prev} → {new_r} (после {source_key})")
                return
            time.sleep(0.3)
        # Таймаут
        self.log(f"Таймаут ожидания смены раунда ({ROUND_WAIT_TIMEOUT}с) после {source_key}")
        self.ui.root.after(0, lambda: self.ui.feed_add(f"Раунд не сменился после {source_key}"))

    def _check_victory_or_defeat(self, frame):
        crop = crop_rel(frame, REG["rewards"])
        txt = self._text(crop)
        if re.search(r'Defeat|You Died', txt, re.I): return 'defeat'
        if is_rewards_screen(txt): return 'victory'
        return None

    def loop(self):
        self.log(f"Цикл запущен. Режим: {self.mode}. Интервал: {self.interval*1000:.0f} мс")
        while self.running:
            if self.paused: time.sleep(0.15); continue
            h=self.hwnd()
            if not h or not self.active():
                self.ui.ind_game.state("bad"); self.ui.status.set("Ожидание активного окна"); time.sleep(0.4); continue
            self.ui.ind_game.state("ok"); self._hwnd=h
            frame=self.capture(h)
            if frame is None: time.sleep(0.1); continue
            self._H,self._W=frame.shape[:2]
            ch=self._hash(frame); self.ui.ind_act.state("ok" if ch!=self.last_hash else "bad"); self.last_hash=ch

            # ── НОВОЕ: проверяем ручные нажатия A/R ──
            key = self._check_user_keys()
            if key is not None:
                self._handle_user_action(key)
                continue

            if self.battle_ended:
                if self._handle_victory_screen(frame): continue
                time.sleep(0.2); continue

            if time.time()-self.last_screen>0.5:
                self.last_screen=time.time()
                if self._check_and_enter_victory(frame): continue

            if self.recovery: self._recovery_step(frame); continue

            if self.current_round is None:
                r=find_round_number(frame, self._do_ocr_big)
                if r is not None:
                    self.current_round=r
                    self.log(f"РАУНД ИНИЦИАЛИЗИРОВАН: {r}")
                    self.ui.root.after(0, self.ui.show_round, r)
                else:
                    self.log("Раунд не определён, жду..."); time.sleep(0.3); continue

            if time.time()-self.last_hp>1.2:
                self.last_hp=time.time()
                if not self._read_hp(frame):
                    self.hp_invalid_count+=1
                    if self.hp_invalid_count>=2:
                        self.log(f"HP не читается {self.hp_invalid_count} раз — проверяю Victory")
                        if self._check_and_enter_victory(frame): continue
                else:
                    self.hp_invalid_count=0

            self._do_turn(frame)
            time.sleep(0.01)

    def _check_and_enter_victory(self, frame):
        vr = self._check_victory_or_defeat(frame)
        if vr == 'defeat':
            self.log("ПОРАЖЕНИЕ"); self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Поражение")); return True
        if vr == 'victory':
            self._enter_victory(frame); return True
        return False

    def _enter_victory(self, frame):
        self.log("БОЙ ОКОНЧЕН (Victory)")
        self.battle_ended = True
        self.victory_stuck = time.time()
        if not self.seen_victory and time.time()-self.last_victory>2:
            self.seen_victory=True; self.last_victory=time.time()
            self.wins+=1; self.ui.root.after(0,self.ui.update_wins,self.wins)
            self.log(f"ПОБЕДА #{self.wins}")
            self._record_loot(frame)
        self.current_round=None
        self.ui.root.after(0, self.ui.show_round, None)

    def _do_turn(self, frame):
        if self.mode == "A":
            self._turn_mode_A()
        elif self.mode == "B":
            self._turn_mode_B()
        elif self.mode == "C":
            self._turn_mode_C()

    def _press_and_verify(self, key, label=""):
        prev = self.current_round
        for attempt in range(MAX_RETRY):
            if key == 'A':
                pydirectinput.press('a')
            elif key == 'F':
                pydirectinput.press('f')
            else:
                pydirectinput.press(str(key))
            self.log(f"Нажато {key} {label} (попытка {attempt+1}/{MAX_RETRY})")
            time.sleep(ANIM_WAIT if attempt == 0 else RETRY_DELAY)
            frame = self.capture(self._hwnd)
            if frame is None: continue
            self._H,self._W=frame.shape[:2]
            vr = self._check_victory_or_defeat(frame)
            if vr == 'victory':
                self.log("Во время повторов обнаружен Victory")
                return ('victory',)
            if vr == 'defeat':
                return ('defeat',)
            new_round = find_round_number(frame, self._do_ocr_big)
            if new_round is not None and prev is not None and new_round > prev:
                self.log(f"Раунд сменился: {prev} → {new_round}")
                return ('round', new_round)
        return ('fail',)

    def _handle_verify_result(self, res, advance_on_A):
        if res[0] == 'victory':
            frame = self.capture(self._hwnd)
            if frame is not None: self._enter_victory(frame)
            return False
        if res[0] == 'defeat':
            self.log("ПОРАЖЕНИЕ"); self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Поражение")); return False
        if res[0] == 'round':
            self.current_round = res[1]
            self.ui.root.after(0, self.ui.show_round, res[1])
            return True
        return False

    def _turn_mode_A(self):
        rot = [s['slot'] for s in self.slots if s['enabled']]
        if not rot:
            res = self._press_and_verify('A', '(нет способностей)')
            if self._handle_verify_result(res, False): return
            self.log("A не сработало за 5 повторов и Victory нет — СТОП")
            self.stop(); return
        slot = rot[self.rot_index % len(rot)]
        res = self._press_and_verify(slot, f'(слот {slot})')
        if res[0] in ('victory','defeat'):
            self._handle_verify_result(res, False); return
        if res[0] == 'round':
            self._handle_verify_result(res, False)
            self.rot_index += 1
            self.log(f"Способность {slot} сработала → следующая в ротации")
            return
        self.log(f"Способность {slot} не прошла за {MAX_RETRY} повторов → пробую A")
        resA = self._press_and_verify('A', '(заполнитель)')
        if resA[0] in ('victory','defeat'):
            self._handle_verify_result(resA, False); return
        if resA[0] == 'round':
            self._handle_verify_result(resA, False)
            self.log("A сработало → остаёмся на способности (индекс не двигается)")
            return
        self.log(f"Ни {slot}, ни A не дали смены раунда и Victory нет за {MAX_RETRY} повторов — СТОП")
        self.ui.root.after(0, lambda: self.ui.feed_add("Действие не подтверждено — стоп"))
        self.stop()

    def _turn_mode_B(self):
        rot = [s['slot'] for s in self.slots if s['enabled']]
        if not rot:
            res = self._press_and_verify('A', '(нет способностей)')
            if self._handle_verify_result(res, True): return
            self.stop(); return
        slot = rot[self.rot_index % len(rot)]
        res = self._press_and_verify(slot, f'(слот {slot})')
        if res[0] in ('victory','defeat'):
            self._handle_verify_result(res, False); return
        if res[0] == 'round':
            self._handle_verify_result(res, False); self.rot_index += 1; return
        resA = self._press_and_verify('A', '(заполнитель)')
        if resA[0] in ('victory','defeat'):
            self._handle_verify_result(resA, False); return
        if resA[0] == 'round':
            self._handle_verify_result(resA, False); self.rot_index += 1; return
        self.log("B: ничего не сработало — СТОП"); self.stop()

    def _turn_mode_C(self):
        rot = [s['slot'] for s in self.slots if s['enabled']]
        if not rot:
            res = self._press_and_verify('A', '(нет способностей)')
            if self._handle_verify_result(res, False): return
            self.stop(); return
        slot = rot[0]
        res = self._press_and_verify(slot, f'(приоритет {slot})')
        if res[0] in ('victory','defeat'):
            self._handle_verify_result(res, False); return
        if res[0] == 'round':
            self._handle_verify_result(res, False); return
        resA = self._press_and_verify('A', '(заполнитель)')
        if resA[0] in ('victory','defeat'):
            self._handle_verify_result(resA, False); return
        if resA[0] == 'round':
            self._handle_verify_result(resA, False); return
        self.log("C: ничего не сработало — СТОП"); self.stop()

    def _handle_victory_screen(self, frame):
        if self.cached_again and not self.critical:
            self.log(f"Клик Again по кэшу {self.cached_again}")
            self.click(self._hwnd, *self.cached_again); self._after_again(); return True
        if self.cached_return and self.critical:
            self.log(f"Клик Return по кэшу {self.cached_return}")
            self.click(self._hwnd, *self.cached_return); self._after_return(); return True
        for i, zone in enumerate(BTN_ZONES):
            again, ret = locate_buttons_in_zone(frame, *zone)
            self.log(f"Зона {i+1} {zone}: Again={again}, Return={ret}")
            if again or ret:
                if again: self.cached_again = again
                if ret: self.cached_return = ret
                if not self.critical and again:
                    self.log(f"Клик Again {again}"); self.click(self._hwnd, *again); self._after_again(); return True
                elif self.critical and ret:
                    self.log(f"Клик Return {ret}"); self.click(self._hwnd, *ret); self._after_return(); return True
            if i < len(BTN_ZONES) - 1:
                time.sleep(0.2)
                frame = self.capture(self._hwnd)
                if frame is None: break
        if time.time()-self.victory_stuck>15:
            self.log("Victory застрял >15 сек — пауза")
            self.ui.root.after(0,lambda:self.ui.feed_add("Не могу найти кнопку — пауза")); self.pause()
        return False

    def _after_again(self):
        self.battle_ended=False; self.seen_victory=False
        self.cached_again=None; self.cached_return=None
        self.hp_invalid_count=0; self.current_round=None; self.rot_index=0
        self.ui.root.after(0, self.ui.show_round, None)
        time.sleep(1.0)

    def _after_return(self):
        self.battle_ended=False; self.seen_victory=False
        self.cached_again=None; self.cached_return=None
        self.hp_invalid_count=0; self.current_round=None; self.rot_index=0
        self.ui.root.after(0, self.ui.show_round, None)
        self._start_recovery()

    def _read_hp(self,frame):
        if self.hp_region_cache:
            y1,y2,x1,x2=self.hp_region_cache
            if y2>self._H or x2>self._W:
                self.log("Кэш HP вне кадра — сброс"); self.hp_region_cache=None
            else:
                txt=self._text(frame[y1:y2,x1:x2]); hp=parse_hp_from_ocr(txt)
                if hp: self._apply_hp(hp); self.hp_fail_count=0; return True
                self.hp_fail_count+=1
                self.log(f"HP из кэша не найден ({self.hp_fail_count}/3)")
                if self.hp_fail_count>=3: self.log("Сброс кэша HP"); self.hp_region_cache=None; self.hp_fail_count=0
                return False
        region=find_hp_strip(frame)
        if not region: self.log("Красная полоска HP не найдена"); return False
        y1,y2,x1,x2=region
        self.log(f"HP-полоска найдена: y={y1}-{y2}, x={x1}-{x2}")
        self.hp_region_cache=region
        txt=self._text(frame[y1:y2,x1:x2])
        self.log(f"OCR HP: '{txt[:100]}'")
        hp=parse_hp_from_ocr(txt)
        if hp: self._apply_hp(hp); return True
        self.log("Не удалось распарсить HP"); return False

    def _apply_hp(self,hp):
        self.hp_read_first=True; self.hp_max=hp[1]
        if self.hp_min==0 or hp[0]<self.hp_min: self.hp_min=hp[0]
        self.hp_last=hp[0]
        pct=hp[0]/hp[1]*100 if hp[1] else 0
        self.log(f"HP: {fmt_num(hp[0])} / {fmt_num(hp[1])} ({pct:.1f}%)")
        self.ui.root.after(0,self.ui.show_hp,hp[0],hp[1],pct)
        if pct<=self.hp_crit and not self.critical:
            self.critical=True; self.log(f"КРИТИЧЕСКИЙ HP: {pct:.1f}%")
            self.ui.root.after(0,lambda:self.ui.feed_add("Критический HP"))

    def _start_recovery(self):
        self.recovery=True; self.rec_start=time.time(); self.rec_hp=self.hp_last
        target=self.hp_max*self.hp_target/100 if self.hp_max else 0
        need=max(0,target-self.rec_hp)
        self.rec_dur=(need/self.hp_rate if self.hp_rate>0 else 0) or 0.1
        self.log(f"Реген: {fmt_num(self.rec_hp)}→{fmt_num(target)} за {self.rec_dur:.0f}с")
        self.ui.root.after(0,lambda:self.ui.status.set("Восстановление HP"))

    def _recovery_step(self,frame):
        rem=self.rec_dur-(time.time()-self.rec_start)
        est=min(self.hp_max,self.rec_hp+self.hp_rate*(time.time()-self.rec_start)) if self.hp_max else self.rec_hp
        self.ui.root.after(0,self.ui.show_regen,est,self.hp_max,max(0,rem))
        if rem>0: time.sleep(0.3); return
        txt=self._text(crop_rel(frame,REG["beasts_health"])); hp=parse_hp_from_ocr(txt)
        if not hp: self.log("Health не найден"); time.sleep(1.0); return
        target=hp[1]*self.hp_target/100
        if hp[0]>=target:
            self.log(f"HP восстановлен {fmt_num(hp[0])}>={fmt_num(target)}")
            if self._find_and_challenge(frame):
                self.recovery=False; self.critical=False
                self.ui.root.after(0,lambda:self.ui.status.set("Работает"))
        else:
            self.log(f"HP не готов {fmt_num(hp[0])}<{fmt_num(target)}")
            self.rec_start=time.time(); self.rec_hp=hp[0]
            self.rec_dur=max(0.5,(target-hp[0])/self.hp_rate if self.hp_rate>0 else 0.5)

    def _find_and_challenge(self,frame):
        if not self.saved_enemy: self.log("Имя противника не сохранено"); return True
        crop=crop_rel(frame,REG["list"]); items=self._do_ocr_big(crop)
        skip=re.compile(r'Challenge|Drops|Tier|Health|Energy|Stamina|Realm|Suggestion|All types|All elements|Combat Log|Back|Solo|Bonus|left',re.I)
        cands=[]
        for it in items:
            if len(it)<2: continue
            txt=str(it[1]).strip()
            if skip.search(txt): continue
            r=names_match(self.saved_enemy,txt)
            if r>=0.75:
                box=it[0]; cx=sum(p[0] for p in box)/4; cy=sum(p[1] for p in box)/4
                cands.append((cx,cy,r,txt))
        self.log(f"Поиск '{self.saved_enemy}': {len(cands)}")
        if len(cands)==0: self._scroll(frame); return False
        if len(cands)>1:
            self.log(f"Несколько: {[c[3] for c in cands]}")
            self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Неоднозначный поиск")); return False
        cx,cy,_,name=cands[0]
        ox=int(REG["list"][0]*self._W); oy=int(REG["list"][1]*self._H)
        self.log(f"Клик Challenge '{name}'")
        self.click(self._hwnd,ox+cx,oy+cy+self._H*0.06); time.sleep(1.0); return True

    def _scroll(self,frame):
        self.log("Прокрутка вниз")
        sx,sy=win32gui.ClientToScreen(self._hwnd,(int(self._W*0.5),int(self._H*0.6)))
        ctypes.windll.user32.SetCursorPos(sx,sy); pydirectinput.scroll(-3,x=sx,y=sy); time.sleep(0.5)

    def _tech_ok(self,frame,slot):
        x1=int((TECH_X[0]+(slot-1)*TECH_X[1])*self._W); x2=int((TECH_X[0]+slot*TECH_X[1])*self._W)
        if x2>self._W: x2=self._W
        c=frame[int(TECH_Y[0]*self._H):int(TECH_Y[1]*self._H),x1:x2]
        t=self._text(c); self.log(f"Техника {slot} OCR: '{t[:80]}'")
        return tech_ok(t) if t else False

    def _record_loot(self,frame):
        crop=crop_rel(frame,REG["rewards"]); items=self._do_ocr_big(crop); loot=[]
        skip_words={"materials","mastery","victory!","again","next","return","art mastery",
                    "essence found","part manual found","equipment","consumables",
                    "hide log","battle log","foes","target","channeling","stunned","now","venom bite"}
        for it in items:
            if len(it)<2: continue
            txt=str(it[1]).strip(); sc=float(it[2]) if len(it)>2 else 0.5
            if not txt or is_xp(txt): continue
            if txt.lower() in skip_words: continue
            em=re.search(r'\[([DCBAS]\+?)\]',txt,re.I)
            if em: r=em.group(1).upper(); self.ess[r]=self.ess.get(r,0)+1; self.log(f"Essence {r}: {txt}")
            if re.match(r'^\d+$',txt):
                try: self.cur+=int(txt); self.log(f"Валюта: +{txt}")
                except: pass
            if re.search(r'[A-Z][a-z]+',txt) and not re.search(r'\d',txt):
                if re.search(r'core|fragment|ore|stone',txt,re.I): self.mat+=1; self.log(f"Material: {txt}")
                elif re.search(r'manual|scroll|tome',txt,re.I): self.man+=1; self.log(f"Manual: {txt}")
                elif re.search(r'armor|weapon|blade|spear|staff|ring',txt,re.I): self.equip+=1; self.log(f"Equipment: {txt}")
            if sc<0.35: txt+=" [ПРОВЕРИТЬ]"
            loot.append(txt)
        con=db(); con.execute("INSERT INTO battles(at,enemy,result,hp_min,hp_last,hp_max,loot) VALUES(?,?,?,?,?,?,?)",
            (datetime.now().isoformat(),self.saved_enemy or "?","victory",int(self.hp_min),int(self.hp_last),int(self.hp_max),"\n".join(loot)))
        con.commit(); con.close()
        self.ui.root.after(0,self.ui.update_summary)

class App:
    def __init__(self,root):
        self.root=root; root.title("Immortal Zenith Bot"); root.geometry("1200x800"); root.minsize(1000,680)
        root.configure(bg="#1e1e2e")
        self.status=tk.StringVar(value="Остановлен"); self.interval=tk.IntVar(value=400)
        self.wins=tk.IntVar(value=0); self.seq=0
        self.round_var=tk.StringVar(value="—")
        self.bot=Bot(self); self._build()
        root.protocol("WM_DELETE_WINDOW",self.close)

    def _build(self):
        st=ttk.Style(); st.theme_use("clam")
        st.configure("TFrame",background="#1e1e2e"); st.configure("TLabel",background="#1e1e2e",foreground="#cdd6f4")
        st.configure("TLabelframe",background="#1e1e2e",foreground="#b4befe")
        st.configure("TLabelframe.Label",background="#1e1e2e",foreground="#b4befe",font=("Segoe UI",10,"bold"))
        st.configure("TButton",background="#585b70",foreground="#cdd6f4")
        tk.Label(self.root,text="IMMORTAL ZENITH BOT",fg="#b4befe",bg="#1e1e2e",font=("Segoe UI",16,"bold")).pack(pady=(12,4))
        hd=ttk.Frame(self.root); hd.pack(fill="x",padx=12)
        self.ind_game=Indicator(hd,"Игра"); self.ind_game.pack2()
        self.ind_act=Indicator(hd,"Действие"); self.ind_act.pack2()
        tk.Label(hd,textvariable=self.status,fg="#cdd6f4",bg="#1e1e2e").pack(side="left",padx=12)
        tk.Label(hd,text="Раунд:",fg="#cdd6f4",bg="#1e1e2e",font=("Segoe UI",10,"bold")).pack(side="left",padx=(12,2))
        tk.Label(hd,textvariable=self.round_var,fg="#f9e2af",bg="#1e1e2e",font=("Segoe UI",14,"bold")).pack(side="left",padx=2)
        bb=ttk.Frame(hd); bb.pack(side="right")
        ttk.Button(bb,text="🧪 Тест раунда",command=self.bot.test_round).pack(side="left",padx=2)
        for t,c in [("Start",self.bot.start),("Pause",self.bot.pause),("Resume",self.bot.resume),("Stop",self.bot.stop)]:
            ttk.Button(bb,text=t,command=c).pack(side="left",padx=2)
        main=ttk.Frame(self.root); main.pack(fill="both",expand=True,padx=12,pady=6)
        L=ttk.Frame(main); L.pack(side="left",fill="both",expand=True,padx=(0,6))
        R=ttk.Frame(main); R.pack(side="right",fill="both",expand=True,padx=(6,0))
        lf=ttk.LabelFrame(L,text="Лимит побед",padding=6); lf.pack(fill="x",pady=4)
        self.limit_var=tk.BooleanVar(value=False); self.limit_ent=tk.IntVar(value=100)
        ttk.Checkbutton(lf,text="Включить",variable=self.limit_var,command=self.bot._sync).pack(side="left")
        ttk.Label(lf,text="Цель:").pack(side="left",padx=(8,2)); ttk.Entry(lf,textvariable=self.limit_ent,width=6).pack(side="left")
        self.prog=tk.Label(lf,text="Прогресс: 0/∞",fg="#cdd6f4",bg="#1e1e2e"); self.prog.pack(side="left",padx=10)
        ff=ttk.LabelFrame(L,text="Focus",padding=6); ff.pack(fill="x",pady=4)
        self.focus_var=tk.BooleanVar(value=True)
        ttk.Checkbutton(ff,text="Использовать Focus",variable=self.focus_var,command=self.bot._sync).pack()
        rf=ttk.LabelFrame(L,text="Режим ротации",padding=6); rf.pack(fill="x",pady=4)
        self.rot=tk.StringVar(value="A")
        for mid,lab,tip in [
            ("A","A — Последовательная (с откатом к A)","Включённые слоты по очереди 1→3→1→3.\nНеудача способности → A (до 5 повторов).\nУспех A → возврат к той же способности.\nПобедa/поражение проверяется в каждом повторе."),
            ("B","B — Последовательная","Бьёт по очереди включённых слотов.\nНеудача → A (до 5). Успех A → следующая."),
            ("C","C — Приоритет","Всегда первая включённая способность.\nНеудача → A → возврат к первой.")]:
            row=ttk.Frame(rf); row.pack(fill="x",pady=1)
            ttk.Radiobutton(row,text=lab,variable=self.rot,value=mid,command=self.bot._sync).pack(side="left")
            hb=tk.Label(row,text="[?]",fg="#89b4fa",bg="#1e1e2e",cursor="hand2",font=("Segoe UI",10,"underline")); hb.pack(side="left",padx=4)
            Tooltip(hb,tip)
        inf=ttk.Frame(L); inf.pack(fill="x",pady=4)
        ttk.Label(inf,text="Интервал (мс):").pack(side="left")
        ttk.Spinbox(inf,from_=50,to=5000,textvariable=self.interval,width=8,command=self.bot._sync).pack(side="left",padx=6)
        tk.Label(inf,text=f"Повторов: {MAX_RETRY} × {RETRY_DELAY}с",fg="#6c7086",bg="#1e1e2e").pack(side="left",padx=8)
        sf=ttk.LabelFrame(L,text="Сводка сессии",padding=6); sf.pack(fill="x",pady=4)
        self.sum={}
        for k,d in [("w","🏆 Победы: 0"),("c","💰 Валюта: 0"),("x","⚔ Spear: +0 XP"),("e","Essence: —"),
                    ("m","Manuals 0"),("ma","Materials 0"),("eq","Equipment 0"),("co","Consumables 0")]:
            lb=tk.Label(sf,text=d,fg="#cdd6f4",bg="#1e1e2e",anchor="w"); lb.pack(fill="x"); self.sum[k]=lb
        tf=ttk.LabelFrame(R,text="Слоты техник",padding=6); tf.pack(fill="x",pady=4)
        self.t_en={}; self.t_ch={}; self.t_menu={}
        for s in range(1,7):
            row=ttk.Frame(tf); row.pack(fill="x",pady=1)
            ttk.Label(row,text=str(s),width=2).pack(side="left")
            v=tk.BooleanVar(value=s<=3); self.t_en[s]=v
            ttk.Checkbutton(row,variable=v,command=lambda x=s:self._toggle(x)).pack(side="left")
            ch=tk.StringVar(value=f"Способность {s}"); self.t_ch[s]=ch
            m=ttk.Combobox(row,textvariable=ch,width=20,values=[f"Способность {i}" for i in range(1,7)],state="readonly" if v.get() else "disabled")
            m.pack(side="left",padx=4); self.t_menu[s]=m
        hf=ttk.LabelFrame(R,text="HP и восстановление",padding=6); hf.pack(fill="x",pady=4)
        self.hp_lbl=tk.Label(hf,text="HP: — / —",fg="#cdd6f4",bg="#1e1e2e",font=("Segoe UI",11,"bold")); self.hp_lbl.pack(anchor="w")
        self.crit_lbl=tk.Label(hf,text="",fg="#f38ba8",bg="#1e1e2e",font=("Segoe UI",10,"bold")); self.crit_lbl.pack(anchor="w")
        self.hp_crit=tk.IntVar(value=25); self.hp_tg=tk.IntVar(value=90); self.hp_rt=tk.IntVar(value=500)
        for lab,var,unit in [("Крит. порог:",self.hp_crit,"%"),("Цель регена:",self.hp_tg,"%"),("Реген:",self.hp_rt,"HP/сек")]:
            r=ttk.Frame(hf); r.pack(fill="x",pady=1); ttk.Label(r,text=lab).pack(side="left")
            ttk.Entry(r,textvariable=var,width=6).pack(side="left",padx=4); ttk.Label(r,text=unit).pack(side="left")
        self.regen_lbl=tk.Label(hf,text="Время до цели: —",fg="#cdd6f4",bg="#1e1e2e"); self.regen_lbl.pack(anchor="w")
        self.calc_lbl=tk.Label(hf,text="Расчётное HP: —",fg="#a6e3a1",bg="#1e1e2e"); self.calc_lbl.pack(anchor="w")
        lf2=ttk.LabelFrame(R,text="Логи (отладка)",padding=6); lf2.pack(fill="both",expand=True,pady=4)
        self.feed=scrolledtext.ScrolledText(lf2,height=12,bg="#11111b",fg="#cdd6f4",font=("Consolas",9))
        self.feed.pack(fill="both",expand=True)
        btnrow=ttk.Frame(R); btnrow.pack(fill="x",pady=4)
        ttk.Button(btnrow,text="📋 Копировать логи",command=self.copy_logs).pack(side="left",padx=2)
        ttk.Button(btnrow,text="🗑 Очистить",command=self.clear_feed).pack(side="left",padx=2)
        ttk.Button(btnrow,text="Экспорт CSV",command=self.export).pack(side="right",padx=2)

    def _toggle(self,s):
        self.t_menu[s].configure(state="readonly" if self.t_en[s].get() else "disabled"); self.bot._sync()
    def show_round(self,r):
        self.round_var.set(str(r) if r is not None else "—")
    def show_hp(self,c,m,pct):
        self.hp_lbl.configure(text=f"HP: {fmt_num(c)} / {fmt_num(m)}  ({pct:.1f}%)")
        if pct<=self.bot.hp_crit: self.crit_lbl.configure(text="[CRIT ⚠]")
    def show_regen(self,est,mx,rem):
        self.calc_lbl.configure(text=f"Расчётное HP: {fmt_num(est)} / {fmt_num(mx)}")
        self.regen_lbl.configure(text=f"Время до цели: {int(rem//60)} мин {int(rem%60)} сек")
    def update_wins(self,n):
        self.wins.set(n); self._upd_prog()
    def _upd_prog(self):
        t=self.limit_ent.get() if self.limit_var.get() else "∞"
        self.prog.configure(text=f"Прогресс: {self.wins.get()}/{t}")
    def update_summary(self):
        b=self.bot
        self.sum["w"].configure(text=f"🏆 Победы: {b.wins}")
        self.sum["c"].configure(text=f"💰 Валюта: {b.cur}")
        self.sum["x"].configure(text=f"⚔ {b.wtype}: +{b.wxp} XP")
        self.sum["e"].configure(text="Essence: "+"  ".join(f"{k}×{v}" for k,v in b.ess.items()) if b.ess else "Essence: —")
        self.sum["m"].configure(text=f"Manuals {b.man}"); self.sum["ma"].configure(text=f"Materials {b.mat}")
        self.sum["eq"].configure(text=f"Equipment {b.equip}"); self.sum["co"].configure(text=f"Consumables {b.cons}")
    def feed_add(self,t):
        self.feed.configure(state="normal"); self.feed.insert("end",f"⚔ {datetime.now().strftime('%H:%M:%S')}  {t}\n"); self.feed.see("end"); self.feed.configure(state="disabled")
    def feed_add_debug(self,t):
        self.feed.configure(state="normal"); self.feed.insert("end",f"  {t}\n"); self.feed.see("end"); self.feed.configure(state="disabled")
    def copy_logs(self):
        text="\n".join(self.bot.debug_logs); self.root.clipboard_clear(); self.root.clipboard_append(text)
        messagebox.showinfo("Логи скопированы",f"Скопировано {len(self.bot.debug_logs)} строк.\nВставь мне (Ctrl+V).")
    def clear_feed(self):
        self.feed.configure(state="normal"); self.feed.delete("1.0","end"); self.feed.configure(state="disabled"); self.bot.debug_logs=[]
    def export(self):
        p=filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv")])
        if not p: return
        con=db(); rows=con.execute("SELECT at,enemy,result,hp_min,hp_last,hp_max,loot FROM battles ORDER BY id").fetchall(); con.close()
        with open(p,"w",newline="",encoding="utf-8-sig") as f:
            w=csv.writer(f); w.writerow(["Дата","Противник","Результат","HPмин","HPпосл","HPмакс","Добыча"]); w.writerows(rows)
        messagebox.showinfo("Готово","Сохранено")
    def close(self): self.bot.stop(); self.root.destroy()

if __name__=="__main__":
    root=tk.Tk(); App(root); root.mainloop()
