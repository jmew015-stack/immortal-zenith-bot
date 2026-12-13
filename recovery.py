import time
import threading
from dataclasses import dataclass
from typing import Callable, Optional

from ocr import parse_hp, recognize_text
from vision import GameWindow, Region, ScreenCapture


@dataclass
class RecoveryState:
    active: bool = False
    start_time: float = 0.0
    duration: float = 0.0
    hp_start: float = 0.0
    hp_max: float = 0.0
    target_pct: float = 90.0
    rate: float = 500.0
    enemy: str = ""


class RecoveryController:
    def __init__(
        self,
        win: GameWindow,
        cap: ScreenCapture,
        on_complete: Callable,
        on_error: Callable,
    ):
        self.win = win
        self.cap = cap
        self.on_complete = on_complete
        self.on_error = on_error
        self.state = RecoveryState()
        self.hp_region: Optional[Region] = None
        self.enemy_list_region: Optional[Region] = None
        self._thread: Optional[threading.Thread] = None

    def start(self, hp_current: float, hp_max: float,
              target_pct: float, rate: float, enemy: str):
        target_hp = hp_max * target_pct / 100.0
        need = max(0.0, target_hp - hp_current)
        dur = need / rate if rate > 0 else 0.0

        self.state = RecoveryState(
            active=True,
            start_time=time.time(),
            duration=dur,
            hp_start=hp_current,
            hp_max=hp_max,
            target_pct=target_pct,
            rate=rate,
            enemy=enemy,
        )

        if dur <= 0:
            self._finish()
            return

        self._thread = threading.Thread(target=self._wait, daemon=True)
        self._thread.start()

    def stop(self):
        self.state.active = False
        if self._thread:
            self._thread.join(timeout=3)

    def current_hp_estimate(self) -> float:
        if not self.state.active:
            return self.state.hp_start
        elapsed = time.time() - self.state.start_time
        gained = self.state.rate * elapsed
        return min(self.state.hp_max, self.state.hp_start + gained)

    def remaining_time(self) -> float:
        if not self.state.active:
            return 0.0
        return max(0.0, self.state.duration - (time.time() - self.state.start_time))

    def _wait(self):
        time.sleep(self.state.duration)
        if not self.state.active:
            return
        self._verify()

    def _verify(self):
        if not self.hp_region:
            self.on_error("HP region not set")
            return
        img = self.cap.grab(self.hp_region)
        if not img:
            self.on_error("Cannot capture HP")
            return
        text, conf = recognize_text(img)
        if conf < 0.5:
            self.on_error("Low OCR confidence on HP")
            return
        hp = parse_hp(text)
        if not hp:
            self.on_error("Cannot parse HP")
            return

        target = self.state.hp_max * self.state.target_pct / 100.0
        if hp.current >= target:
            self._finish()
        else:
            need = target - hp.current
            extra = need / self.state.rate if self.state.rate > 0 else 0.0
            if extra > 0:
                self.state.hp_start = hp.current
                self.state.start_time = time.time()
                self.state.duration = extra
                self._thread = threading.Thread(target=self._wait, daemon=True)
                self._thread.start()
            else:
                self._finish()

    def _finish(self):
        self.state.active = False
        try:
            self.on_complete(self.state.enemy)
        except Exception as e:
            self.on_error(f"Finish callback error: {e}")
