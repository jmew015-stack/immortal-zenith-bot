import json
from pathlib import Path
from typing import Any, Dict, Optional


DEFAULT_CONFIG = {
    "win_limit_enabled": False,
    "win_limit_target": 100,
    "use_focus": True,
    "rotation_mode": "A",
    "technique_slots": {
        str(i): {"enabled": i <= 3, "name": f"Способность {i}"}
        for i in range(1, 7)
    },
    "hp_critical_percent": 25,
    "hp_regen_target_percent": 90,
    "hp_regen_rate": 500,
    "calibration": {},
}


class Config:
    def __init__(self, path: str = "settings.json"):
        self.path = Path(path)
        self._data: Dict[str, Any] = {}
        self._load()

    def _load(self):
        if self.path.exists():
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                self._data = {**DEFAULT_CONFIG, **saved}
                # Мердж вложенных
                for k in ("technique_slots", "calibration"):
                    if k in saved and isinstance(saved[k], dict):
                        self._data[k] = {**DEFAULT_CONFIG[k], **saved[k]}
            except Exception:
                self._data = dict(DEFAULT_CONFIG)
        else:
            self._data = dict(DEFAULT_CONFIG)

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Config save error: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any):
        self._data[key] = value
        self.save()

    def get_slot(self, slot: int) -> Dict[str, Any]:
        return self._data["technique_slots"].get(
            str(slot), {"enabled": False, "name": f"Способность {slot}"}
        )

    def set_slot(self, slot: int, enabled: bool, name: str):
        self._data["technique_slots"][str(slot)] = {"enabled": enabled, "name": name}
        self.save()

    @property
    def win_limit_enabled(self) -> bool:
        return bool(self._data.get("win_limit_enabled", False))

    @win_limit_enabled.setter
    def win_limit_enabled(self, v: bool):
        self.set("win_limit_enabled", v)

    @property
    def win_limit_target(self) -> int:
        return int(self._data.get("win_limit_target", 100))

    @win_limit_target.setter
    def win_limit_target(self, v: int):
        self.set("win_limit_target", v)

    @property
    def use_focus(self) -> bool:
        return bool(self._data.get("use_focus", True))

    @use_focus.setter
    def use_focus(self, v: bool):
        self.set("use_focus", v)

    @property
    def rotation_mode(self) -> str:
        m = self._data.get("rotation_mode", "A")
        return m if m in ("A", "B", "C") else "A"

    @rotation_mode.setter
    def rotation_mode(self, v: str):
        if v in ("A", "B", "C"):
            self.set("rotation_mode", v)

    @property
    def hp_critical_percent(self) -> int:
        return int(self._data.get("hp_critical_percent", 25))

    @hp_critical_percent.setter
    def hp_critical_percent(self, v: int):
        self.set("hp_critical_percent", v)

    @property
    def hp_regen_target_percent(self) -> int:
        return int(self._data.get("hp_regen_target_percent", 90))

    @hp_regen_target_percent.setter
    def hp_regen_target_percent(self, v: int):
        self.set("hp_regen_target_percent", v)

    @property
    def hp_regen_rate(self) -> float:
        return float(self._data.get("hp_regen_rate", 500))

    @hp_regen_rate.setter
    def hp_regen_rate(self, v: float):
        self.set("hp_regen_rate", v)

    def get_calibration(self, key: str) -> Optional[Dict]:
        return self._data.get("calibration", {}).get(key)

    def set_calibration(self, key: str, value: Any):
        calib = self._data.setdefault("calibration", {})
        calib[key] = value
        self.save()
