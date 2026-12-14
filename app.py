"""
Immortal Zenith Bot — с подробными логами для диагностики.
Атака НЕ зависит от HP. Логи показывают всё, что видит бот.
"""
import csv, ctypes, difflib, os, re, sqlite3, threading, time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
from datetime import datetime
from pathlib import Path
import cv2, mss, numpy as np, pydirectinput, win32gui
from rapidocr_onnxruntime import RapidOCR

pydirectinput.PAUSE = 0.02

APP_DIR = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "ImmortalZenithBot"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = APP_DIR / "loot.sqlite3"

REG = {
    "beasts_health": (0.02, 0.13, 0.34, 0.175),
    "focus":        (0.03, 0.38, 0.20, 0.43),
    "enemy_name":   (0.35, 0.45, 0.65, 0.49),
    "center":       (0.30, 0.30, 0.70, 0.55),
    "list":         (0.05, 0.20, 0.95, 0.90),
}
TECH_Y = (0.62, 0.72)
TECH_X = (0.05, 0.18)

def crop_rel(frame, rel):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = int(rel[0]*w), int(rel[1]*h), int(rel[2]*w), int(rel[3]*h)
    return frame[max(0,y1):y2, max(0,x1):x2]

def db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS battles(id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT, enemy TEXT, result TEXT, hp_min INT, hp_last INT, hp_max INT, loot TEXT)""")
    return con

# ── Цветовой детектор HP ──────────────────────────────────────────────────────
def find_hp_strip(frame):
    """Находит красную полоску HP. Возвращает (y1, y2, x1, x2) или None."""
    if frame is None: return None
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    lower_red1 = np.array([0, 100, 100]); upper_red1 = np.array([10, 255, 255])
    lower_red2 = np.array([160, 100, 100]); upper_red2 = np.array([180, 255, 255])
    mask = cv2.bitwise_or(cv2.inRange(hsv, lower_red1, upper_red1),
                          cv2.inRange(hsv, lower_red2, upper_red2))
    # Ищем в нижней половине, левой части
    search = mask[h//2:, :w//2]
    if search.size == 0: return None
    row_sums = np.sum(search, axis=1)
    if np.max(row_sums) < 50: return None
    best_row = int(np.argmax(row_sums)) + h//2
    y1 = max(0, best_row - 25)
    y2 = min(h, best_row + 25)
    # Расширяем вправо на 35% ширины — захватывает цифры на белом фоне
    x1 = 0
    x2 = min(w, int(w * 0.55))
    return (y1, y2, x1, x2)

# ── Парсеры ───────────────────────────────────────────────────────────────────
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

def parse_hp_labeled(text, label):
    for ln in text.split('\n'):
        if re.search(label, ln, re.I) and '/' in ln:
            return parse_hp(ln)
    return None

def tech_ok(t):
    if re.search(r'\bLow\b',t,re.I): return False
    if re.search(r'\bCD\s+\d+',t,re.I): return False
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

# ── Bot ───────────────────────────────────────────────────────────────────────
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
        # Кэш и счётчики провалов
        self.hp_region_cache = None
        self.hp_fail_count = 0
        self.hp_read_first = False
        self.debug_logs = []  # буфер логов

    def log(self, msg: str):
        """Записать отладочное сообщение."""
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        line = f"[{ts}] {msg}"
        self.debug_logs.append(line)
        if len(self.debug_logs) > 2000:
            self.debug_logs = self.debug_logs[-1000:]
        self.ui.root.after(0, lambda: self.ui.feed_add_debug(line))

    def start(self):
        self._sync()
        self.hp_region_cache = None
        self.hp_fail_count = 0
        self.hp_read_first = False
        self.debug_logs = []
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
        h=self.hwnd()
        return bool(h) and not win32gui.IsIconic(h) and win32gui.GetForegroundWindow()==h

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
        try:
            res,_=self.engine(img); return res or []
        except Exception: return []

    def _text(self,c):
        return "\n".join(str(i[1]) for i in self._do_ocr(c) if len(i)>=2)

    def _find_text(self,img,pat):
        for it in self._do_ocr(img):
            if len(it)>=2 and re.search(pat,str(it[1]),re.I):
                box=it[0]; xs=[p[0] for p in box]; ys=[p[1] for p in box]
                return (sum(xs)/4,sum(ys)/4)
        return None

    def _hash(self,f):
        try:
            g=cv2.cvtColor(cv2.resize(f,(8,8)),cv2.COLOR_BGR2GRAY); return int(g.mean()*1000)
        except Exception: return 0

    def loop(self):
        self.log(f"Цикл запущен. Интервал атаки: {self.interval*1000:.0f} мс")
        while self.running:
            if self.paused: time.sleep(0.15); continue
            h=self.hwnd()
            if not h or not self.active():
                self.ui.ind_game.state("bad"); self.ui.status.set("Ожидание активного окна")
                time.sleep(0.4); continue
            self.ui.ind_game.state("ok"); self._hwnd=h
            frame=self.capture(h)
            if frame is None: time.sleep(0.1); continue
            self._H,self._W=frame.shape[:2]
            ch=self._hash(frame)
            self.ui.ind_act.state("ok" if ch!=self.last_hash else "bad"); self.last_hash=ch
            now=time.time()

            # 1) Проверка экранов (независимо от HP)
            if now-self.last_screen>0.6:
                self.last_screen=now
                if self._handle_results(frame): continue

            # 2) Восстановление (если активно)
            if self.recovery: self._recovery_step(frame); continue

            # 3) Чтение HP — параллельно, НЕ блокирует атаку
            if now-self.last_hp>1.2:
                self.last_hp=now
                self._read_hp(frame)

            # 4) АТАКА — всегда, независимо от HP
            if now-self.last_action>=self.interval:
                self._act(frame)
                self.last_action=now
                self.last_hash=0

            time.sleep(0.01)

    def _read_hp(self,frame):
        """Читает HP. Атака не зависит от результата."""
        # Если кэш есть — используем, но проверяем валидность
        if self.hp_region_cache:
            y1, y2, x1, x2 = self.hp_region_cache
            # Проверяем, что кэш ещё в пределах кадра
            if y2 > self._H or x2 > self._W:
                self.log(f"Кэш HP вне кадра ({y2}>{self._H} или {x2}>{self._W}) — сброс")
                self.hp_region_cache = None
            else:
                hp_crop = frame[y1:y2, x1:x2]
                txt = self._text(hp_crop)
                hp = parse_hp_labeled(txt, r'\bHP\b')
                if hp:
                    self._apply_hp(hp)
                    self.hp_fail_count = 0
                    return
                else:
                    self.hp_fail_count += 1
                    self.log(f"HP из кэша не найден (попытка {self.hp_fail_count}/3). OCR: '{txt[:80]}'")
                    if self.hp_fail_count >= 3:
                        self.log("Слишком много провалов — сбрасываю кэш и ищу заново")
                        self.hp_region_cache = None
                        self.hp_fail_count = 0

        # Первый раз или после сброса — ищем по цвету
        region = find_hp_strip(frame)
        if not region:
            self.log("Красная полоска HP не найдена по цвету")
            return
        y1, y2, x1, x2 = region
        self.log(f"HP-полоска найдена: y={y1}-{y2}, x={x1}-{x2} (кадр {self._W}x{self._H})")
        self.hp_region_cache = region
        hp_crop = frame[y1:y2, x1:x2]
        txt = self._text(hp_crop)
        self.log(f"OCR HP: '{txt[:100]}'")
        hp = parse_hp_labeled(txt, r'\bHP\b')
        if not hp:
            for ln in txt.split('\n'):
                if 'M' in ln and '/' in ln:
                    hp = parse_hp(ln)
                    if hp: break
        if hp:
            self._apply_hp(hp)
        else:
            self.log("Не удалось распарсить HP из текста")

    def _apply_hp(self, hp):
        self.hp_read_first = True
        self.hp_max = hp[1]
        if self.hp_min == 0 or hp[0] < self.hp_min: self.hp_min = hp[0]
        self.hp_last = hp[0]
        pct = hp[0]/hp[1]*100 if hp[1] else 0
        self.log(f"HP применён: {fmt_num(hp[0])} / {fmt_num(hp[1])} ({pct:.1f}%)")
        self.ui.root.after(0, self.ui.show_hp, hp[0], hp[1], pct)
        if pct <= self.hp_crit and not self.critical:
            self.critical = True
            self.log(f"КРИТИЧЕСКИЙ HP: {pct:.1f}% <= {self.hp_crit}%")
            self.ui.root.after(0, lambda: self.ui.feed_add("Критический HP зафиксирован"))

    def _handle_results(self,frame):
        crop=crop_rel(frame,REG["center"]); txt=self._text(crop)
        if re.search(r'Victory',txt,re.I):
            if not self.seen_victory and time.time()-self.last_victory>2:
                self.seen_victory=True; self.last_victory=time.time(); self.victory_stuck=time.time()
                self.wins+=1; self.ui.root.after(0,self.ui.update_wins,self.wins)
                self.log(f"ПОБЕДА #{self.wins}")
                self._record_loot(frame)
            if self.limit_on and self.wins>=self.limit:
                self.log(f"Лимит {self.limit} достигнут — стоп")
                self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Лимит побед — стоп")); return True
            if not self.critical:
                pos=self._find_text(crop,r'\bAgain\b')
                if pos:
                    self.log(f"Клик Again на ({pos[0]:.0f},{pos[1]:.0f})")
                    self.click(self._hwnd,*self._abs(pos)); time.sleep(1.0); self.seen_victory=False; return True
                else:
                    self.log("Кнопка Again НЕ найдена на Victory")
            else:
                pos=self._find_text(crop,r'\bReturn\b')
                if pos:
                    self.log(f"Клик Return на ({pos[0]:.0f},{pos[1]:.0f})")
                    self.click(self._hwnd,*self._abs(pos)); self._start_recovery(); self.seen_victory=False; return True
                else:
                    self.log("Кнопка Return НЕ найдена на Victory")
            if time.time()-self.victory_stuck>6:
                self.log("Victory застрял >6 сек — пауза")
                self.ui.root.after(0,lambda:self.ui.feed_add("Не могу найти кнопку — пауза"))
                self.pause()
            return True
        if re.search(r'Defeat|You Died',txt,re.I):
            self.log("ПОРАЖЕНИЕ — стоп")
            self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Поражение — стоп")); return True
        return False

    def _abs(self,pos):
        ox=int(REG["center"][0]*self._W); oy=int(REG["center"][1]*self._H)
        return (ox+pos[0], oy+pos[1])

    def _start_recovery(self):
        self.recovery=True; self.rec_start=time.time(); self.rec_hp=self.hp_last
        target=self.hp_max*self.hp_target/100 if self.hp_max else 0
        need=max(0,target-self.rec_hp)
        self.rec_dur=(need/self.hp_rate if self.hp_rate>0 else 0) or 0.1
        self.log(f"Реген: hp_last={fmt_num(self.rec_hp)}, target={fmt_num(target)}, время={self.rec_dur:.0f}с")
        self.ui.root.after(0,lambda:self.ui.status.set("Восстановление HP"))

    def _recovery_step(self,frame):
        rem=self.rec_dur-(time.time()-self.rec_start)
        est=min(self.hp_max,self.rec_hp+self.hp_rate*(time.time()-self.rec_start)) if self.hp_max else self.rec_hp
        self.ui.root.after(0,self.ui.show_regen,est,self.hp_max,max(0,rem))
        if rem>0: time.sleep(0.3); return
        txt=self._text(crop_rel(frame,REG["beasts_health"]))
        hp=parse_hp_labeled(txt,r'\bHealth\b')
        if not hp:
            self.log(f"Health не найден после таймера. OCR: '{txt[:80]}'")
            time.sleep(1.0); return
        target=hp[1]*self.hp_target/100
        if hp[0]>=target:
            self.log(f"HP восстановлен: {fmt_num(hp[0])} >= {fmt_num(target)}")
            if self._find_and_challenge(frame):
                self.recovery=False; self.critical=False
                self.ui.root.after(0,lambda:self.ui.status.set("Работает"))
        else:
            self.log(f"HP ещё не готов: {fmt_num(hp[0])} < {fmt_num(target)} — пересчёт")
            self.rec_start=time.time(); self.rec_hp=hp[0]
            self.rec_dur=max(0.5,(target-hp[0])/self.hp_rate if self.hp_rate>0 else 0.5)

    def _find_and_challenge(self,frame):
        if not self.saved_enemy:
            self.log("Имя противника не сохранено — пропускаю поиск")
            return True
        crop=crop_rel(frame,REG["list"]); items=self._do_ocr(crop)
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
        self.log(f"Поиск '{self.saved_enemy}': найдено {len(cands)} кандидатов")
        if len(cands)==0: self._scroll(frame); return False
        if len(cands)>1:
            self.log(f"Несколько совпадений: {[c[3] for c in cands]}")
            self.stop(); self.ui.root.after(0,lambda:self.ui.feed_add("Неоднозначный поиск — стоп")); return False
        cx,cy,_,name=cands[0]
        ox=int(REG["list"][0]*self._W); oy=int(REG["list"][1]*self._H)
        self.log(f"Клик Challenge под '{name}' на ({ox+cx:.0f},{oy+cy+self._H*0.06:.0f})")
        self.click(self._hwnd, ox+cx, oy+cy+self._H*0.06)
        time.sleep(1.0); return True

    def _scroll(self,frame):
        self.log("Прокрутка списка вниз")
        sx,sy=win32gui.ClientToScreen(self._hwnd,(int(self._W*0.5),int(self._H*0.6)))
        ctypes.windll.user32.SetCursorPos(sx,sy)
        pydirectinput.scroll(-3, x=sx, y=sy); time.sleep(0.5)

    def _act(self,frame):
        """Атака. Работает ВСЕГДА, независимо от HP."""
        # Сохраняем имя противника (один раз)
        if self.saved_enemy is None:
            nm=self._text(crop_rel(frame,REG["enemy_name"])).split('\n')
            nm=[x for x in nm if x.strip() and not re.search(r'\d',x)]
            if nm:
                self.saved_enemy=nm[0].strip()
                self.log(f"Противник сохранён: '{self.saved_enemy}'")

        # 1) Focus
        if self.use_focus:
            t=self._text(crop_rel(frame,REG["focus"]))
            ready = focus_ready(t) if t else False
            self.log(f"Focus OCR: '{t[:60]}' → готов={ready}")
            if t and ready:
                self.log(">>> Нажата F (Focus)")
                pydirectinput.press("f")
                time.sleep(self.interval)
                return

        # 2) Техники
        en=[s for s in self.slots if s['enabled']]
        if en:
            used = False
            if self.mode in ("A","C"):
                for s in en:
                    ok = self._tech_ok(frame,s['slot'])
                    self.log(f"Техника {s['slot']}: доступна={ok}")
                    if ok:
                        self.log(f">>> Нажата {s['slot']}")
                        pydirectinput.press(str(s['slot']))
                        time.sleep(self.interval)
                        used = True
                        break
            elif self.mode=="B":
                i=self.ui.seq%len(en); s=en[i]
                ok = self._tech_ok(frame,s['slot'])
                self.log(f"Техника {s['slot']} (очередь): доступна={ok}")
                if ok:
                    self.log(f">>> Нажата {s['slot']} (ротация B)")
                    pydirectinput.press(str(s['slot']))
                    self.ui.seq=(i+1)%len(en)
                    time.sleep(self.interval)
                    used = True
            if used: return

        # 3) Обычная атака
        self.log(">>> Нажата A")
        pydirectinput.press("a")

    def _tech_ok(self,frame,slot):
        x1=int((TECH_X[0]+(slot-1)*TECH_X[1])*self._W)
        x2=int((TECH_X[0]+slot*TECH_X[1])*self._W)
        if x2 > self._W: x2 = self._W
        c=frame[int(TECH_Y[0]*self._H):int(TECH_Y[1]*self._H),x1:x2]
        t=self._text(c)
        return tech_ok(t) if t else False

    def _record_loot(self,frame):
        crop=crop_rel(frame,REG["center"]); items=self._do_ocr(crop); loot=[]
        skip_words = {"materials","mastery","victory!","again","next","return",
                      "art mastery","essence found","part manual found",
                      "equipment","consumables","hide log","battle log","foes",
                      "target","channeling","stunned","now","venom bite"}
        for it in items:
            if len(it)<2: continue
            txt=str(it[1]).strip(); sc=float(it[2]) if len(it)>2 else 0.5
            if not txt or is_xp(txt): continue
            if txt.lower() in skip_words: continue
            ess_m = re.search(r'\[([DCBAS]\+?)\]',txt,re.I)
            if ess_m:
                r=ess_m.group(1).upper(); self.ess[r]=self.ess.get(r,0)+1
                self.log(f"Essence {r}: {txt}")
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
        self.ui.root.after(0,self.ui.refresh_loot); self.ui.root.after(0,self.ui.update_summary)

# ── UI ────────────────────────────────────────────────────────────────────────
class App:
    def __init__(self,root):
        self.root=root; root.title("Immortal Zenith Bot"); root.geometry("1200x800"); root.minsize(1000,680)
        root.configure(bg="#1e1e2e")
        self.status=tk.StringVar(value="Остановлен"); self.interval=tk.IntVar(value=400)
        self.wins=tk.IntVar(value=0); self.seq=0
        self.bot=Bot(self); self._build(); self.refresh_loot()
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
        bb=ttk.Frame(hd); bb.pack(side="right")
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
        for mid,lab,tip in [("A","A — Строгий приоритет","Всегда бьёт сильнейшей доступной.\nЕсли 2 нет — бьёт 1, потом 3..."),
                            ("B","B — Последовательная","Бьёт по очереди 1→2→3→4.\nПока 2 на КД — долбит A."),
                            ("C","C — Приоритет+проверка","Как A, но после действия\nснова проверяет топ-приоритет.")]:
            row=ttk.Frame(rf); row.pack(fill="x",pady=1)
            ttk.Radiobutton(row,text=lab,variable=self.rot,value=mid,command=self.bot._sync).pack(side="left")
            hb=tk.Label(row,text="[?]",fg="#89b4fa",bg="#1e1e2e",cursor="hand2",font=("Segoe UI",10,"underline")); hb.pack(side="left",padx=4)
            Tooltip(hb,tip)

        inf=ttk.Frame(L); inf.pack(fill="x",pady=4)
        ttk.Label(inf,text="Интервал (мс):").pack(side="left")
        ttk.Spinbox(inf,from_=50,to=5000,textvariable=self.interval,width=8,command=self.bot._sync).pack(side="left",padx=6)
        tk.Label(inf,text="дефолт 400",fg="#6c7086",bg="#1e1e2e").pack(side="left")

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

        # Лента логов (отладка)
        lf2=ttk.LabelFrame(R,text="Логи (отладка)",padding=6); lf2.pack(fill="both",expand=True,pady=4)
        self.feed=scrolledtext.ScrolledText(lf2,height=12,bg="#11111b",fg="#cdd6f4",font=("Consolas",9))
        self.feed.pack(fill="both",expand=True)
        btnrow=ttk.Frame(R); btnrow.pack(fill="x",pady=4)
        ttk.Button(btnrow,text="📋 Копировать логи",command=self.copy_logs).pack(side="left",padx=2)
        ttk.Button(btnrow,text="🗑 Очистить",command=self.clear_feed).pack(side="left",padx=2)
        ttk.Button(btnrow,text="Экспорт CSV",command=self.export).pack(side="right",padx=2)

    def _toggle(self,s):
        self.t_menu[s].configure(state="readonly" if self.t_en[s].get() else "disabled"); self.bot._sync()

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
    def refresh_loot(self):
        # Логи не перезаписываем, только добавляем
        pass
    def feed_add(self,t):
        self.feed.configure(state="normal")
        self.feed.insert("end",f"⚔ {datetime.now().strftime('%H:%M:%S')}  {t}\n")
        self.feed.see("end"); self.feed.configure(state="disabled")
    def feed_add_debug(self,t):
        self.feed.configure(state="normal")
        self.feed.insert("end",f"  {t}\n")
        self.feed.see("end"); self.feed.configure(state="disabled")
    def copy_logs(self):
        text = "\n".join(self.bot.debug_logs)
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        messagebox.showinfo("Логи скопированы",
            f"Скопировано {len(self.bot.debug_logs)} строк в буфер обмена.\n\n"
            "Вставь их мне (Ctrl+V в чат) — я проанализирую.")
    def clear_feed(self):
        self.feed.configure(state="normal")
        self.feed.delete("1.0","end")
        self.feed.configure(state="disabled")
        self.bot.debug_logs = []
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
