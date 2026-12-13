import time
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional

from ocr import HPValue, TechStatus, parse_hp, tech_available, focus_ready, recognize_text, screen_type
from vision import GameWindow, Region, ScreenCapture


class Mode(Enum):
    A = "A"
    B = "B"
    C = "C"


@dataclass
class CombatState:
    running: bool = False
    paused: bool = False
    critical: bool = False
    hp_min: float = 0.0
    hp_last: float = 0.0
    hp_max: float = 0.0
    enemy: str = ""
    start_time: float = 0.0
    seq_index: int = 0
    last_action: float = 0.0


class CombatController:
    def __init__(
        self,
        win: GameWindow,
        cap: ScreenCapture,
        on_victory: Callable,
        on_defeat: Callable,
        on_critical: Callable,
    ):
        self.win = win
        self.cap = cap
        self.on_victory = on_victory
        self.on_defeat = on_defeat
        self.on_critical = on_critical

        self.state = CombatState()
        self.mode = Mode.A
        self.use_focus = True
        self.slots: List[Dict] = []
        self.hp_crit_pct = 25
        self.hp_regen_pct = 90
        self.hp_regen_rate = 500.0

        # Области (заполняются из calibration)
        self.hp_region: Optional[Region] = None
        self.focus_region: Optional[Region] = None
        self.tech_regions: Dict[int, Region] = {}
        self.victory_region: Optional[Region] = None

        self._thread: Optional[threading.Thread] = None
        self._action_interval = 0.9
        self._hp_interval = 1.5
        self._last_hp_check = 0.0

    def start(self, enemy: str):
        if self.state.running:
            return
        self.state = CombatState()
        self.state.running = True
        self.state.enemy = enemy
        self.state.start_time = time.time()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.state.running = False
        if self._thread:
            self._thread.join(timeout=3)

    def pause(self):
        self.state.paused = True

    def resume(self):
        self.state.paused = False

    def _loop(self):
        while self.state.running:
            if self.state.paused or not self.win.active:
                time.sleep(0.5)
                continue
            try:
                now = time.time()

                # Проверка HP с интервалом
                if now - self._last_hp_check > self._hp_interval:
                    self._check_hp()
                    self._last_hp_check = now

                # Проверка экрана победы/поражения
                st = self._check_screen()
                if st == 'victory':
                    self._handle_victory()
                    return
                if st == 'defeat':
                    self._handle_defeat()
                    return

                # Действие
                if now - self.state.last_action > self._action_interval:
                    self._act()
                    self.state.last_action = now

                time.sleep(0.2)
            except Exception as e:
                print(f"Combat error: {e}")
                time.sleep(1)

    def _check_screen(self) -> str:
        w, h = self.win.width, self.win.height
        if w == 0 or h == 0:
            return 'unknown'
        r = Region(x=w // 4, y=h // 4, width=w // 2, height=h // 2)
        img = self.cap.grab(r)
        if not img:
            return 'unknown'
        text, conf = recognize_text(img)
        if conf < 0.4:
            return 'unknown'
        return screen_type(text)

    def _check_hp(self):
        if not self.hp_region:
            return
        img = self.cap.grab(self.hp_region)
        if not img:
            return
        text, conf = recognize_text(img)
        if conf < 0.5:
            return
        hp = parse_hp(text)
        if not hp:
            return
        if hp.maximum != self.state.hp_max:
            self.state.hp_max = hp.maximum
        if hp.percent <= self.hp_crit_pct and not self.state.critical:
            self.state.critical = True
            try:
                self.on_critical()
            except Exception:
                pass
        if self.state.hp_min == 0 or hp.current < self.state.hp_min:
            self.state.hp_min = hp.current
        self.state.hp_last = hp.current

    def _act(self):
        # 1. Focus
        if self.use_focus and self.focus_region and self._focus_ready():
            self._press('F')
            return
        # 2. Техники
        if self._use_technique():
            return
        # 3. A
        self._press('A')

    def _focus_ready(self) -> bool:
        img = self.cap.grab(self.focus_region)
        if not img:
            return False
        text, conf = recognize_text(img)
        if conf < 0.5:
            return False
        return focus_ready(text)

    def _use_technique(self) -> bool:
        enabled = [s for s in self.slots if s.get('enabled')]
        if not enabled:
            return False

        if self.mode == Mode.A:
            for s in enabled:
                if self._tech_ok(s['slot']):
                    self._press(str(s['slot']))
                    return True
            return False

        if self.mode == Mode.B:
            idx = self.state.seq_index % len(enabled)
            s = enabled[idx]
            if self._tech_ok(s['slot']):
                self._press(str(s['slot']))
                self.state.seq_index = (self.state.seq_index + 1) % len(enabled)
                return True
            return False

        if self.mode == Mode.C:
            for s in enabled:
                if self._tech_ok(s['slot']):
                    self._press(str(s['slot']))
                    return True
            return False

        return False

    def _tech_ok(self, slot: int) -> bool:
        r = self.tech_regions.get(slot)
        if not r:
            return False
        img = self.cap.grab(r)
        if not img:
            return False
        text, conf = recognize_text(img)
        if conf < 0.4:
            return False
        return tech_available(text).available

    def _press(self, key: str):
        try:
            import pydirectinput
            pydirectinput.press(key)
        except Exception as e:
            print(f"Press {key} error: {e}")

    def _handle_victory(self):
        self.state.running = False
        try:
            self.on_victory(
                enemy=self.state.enemy,
                hp_min=self.state.hp_min,
                hp_last=self.state.hp_last,
                hp_max=self.state.hp_max,
                critical=self.state.critical,
            )
        except Exception as e:
            print(f"Victory handler error: {e}")

    def _handle_defeat(self):
        self.state.running = False
        try:
            self.on_defeat(
                enemy=self.state.enemy,
                hp_min=self.state.hp_min,
                hp_last=self.state.hp_last,
                hp_max=self.state.hp_max,
            )
        except Exception as e:
            print(f"Defeat handler error: {e}")
