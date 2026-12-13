import time
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import mss
import pygetwindow as gw
from PIL import Image


@dataclass
class Region:
    x: int
    y: int
    width: int
    height: int
    rel_x: float = 0.0
    rel_y: float = 0.0
    rel_w: float = 0.0
    rel_h: float = 0.0

    def to_tuple(self) -> Tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)

    def save_relative(self, ww: int, wh: int):
        if ww > 0 and wh > 0:
            self.rel_x = self.x / ww
            self.rel_y = self.y / wh
            self.rel_w = self.width / ww
            self.rel_h = self.height / wh

    def update_from_relative(self, ww: int, wh: int):
        self.x = int(self.rel_x * ww)
        self.y = int(self.rel_y * wh)
        self.width = max(1, int(self.rel_w * ww))
        self.height = max(1, int(self.rel_h * wh))


class GameWindow:
    def __init__(self, title: str = "Immortal Zenith"):
        self.title = title
        self._win: Optional[gw.Win32Window] = None
        self._last_w = 0
        self._last_h = 0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._on_lost: Optional[Callable] = None
        self._on_gained: Optional[Callable] = None

    def find(self) -> bool:
        try:
            wins = gw.getWindowsWithTitle(self.title)
            if not wins:
                return False
            self._win = wins[0]
            self._last_w = self._win.width
            self._last_h = self._win.height
            return True
        except Exception:
            return False

    @property
    def active(self) -> bool:
        if not self._win:
            return False
        try:
            return self._win.isActive
        except Exception:
            return False

    @property
    def left(self) -> int:
        return self._win.left if self._win else 0

    @property
    def top(self) -> int:
        return self._win.top if self._win else 0

    @property
    def width(self) -> int:
        return self._win.width if self._win else 0

    @property
    def height(self) -> int:
        return self._win.height if self._win else 0

    def check_resize(self) -> bool:
        if not self._win:
            return False
        try:
            w, h = self._win.width, self._win.height
            if w != self._last_w or h != self._last_h:
                self._last_w, self._last_h = w, h
                return True
            return False
        except Exception:
            return False

    def start_monitor(self, on_lost: Callable, on_gained: Callable):
        self._on_lost, self._on_gained = on_lost, on_gained
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop_monitor(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)

    def _loop(self):
        last = True
        while self._running:
            try:
                cur = self.active
                if cur != last:
                    if not cur and self._on_lost:
                        self._on_lost()
                    elif cur and self._on_gained:
                        self._on_gained()
                    last = cur
            except Exception:
                pass
            time.sleep(0.5)


class ScreenCapture:
    def __init__(self):
        self._sct = mss.mss()

    def grab(self, region: Region) -> Optional[Image.Image]:
        try:
            bbox = {"left": region.x, "top": region.y,
                    "width": region.width, "height": region.height}
            shot = self._sct.grab(bbox)
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        except Exception:
            return None

    def close(self):
        try:
            self._sct.close()
        except Exception:
            pass
