import re
from dataclasses import dataclass
from typing import Optional, Tuple

from PIL import Image

_OCR = None


def _engine():
    global _OCR
    if _OCR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR()
        except ImportError:
            _OCR = False
    return _OCR if _OCR else None


@dataclass
class HPValue:
    current: float
    maximum: float

    @property
    def percent(self) -> float:
        return (self.current / self.maximum * 100) if self.maximum > 0 else 0


@dataclass
class TechStatus:
    slot: int
    available: bool
    reason: str = ""


@dataclass
class Reward:
    category: str
    name: str
    rank: Optional[str] = None
    quantity: int = 1


@dataclass
class WeaponXP:
    weapon: str
    xp: int


@dataclass
class Mastery:
    name: str
    slot: int
    level_before: int
    level_after: int
    uses: int

    @property
    def up(self) -> bool:
        return self.level_after > self.level_before


_NUM_RE = re.compile(r'([0-9]+[.,]?[0-9]*)\s*([KkMm])?')


def parse_number(text: str) -> float:
    m = _NUM_RE.search(text)
    if not m:
        return 0.0
    v = float(m.group(1).replace(',', '.'))
    s = (m.group(2) or '').upper()
    if s == 'K':
        v *= 1_000
    elif s == 'M':
        v *= 1_000_000
    return v


def format_number(v: float) -> str:
    if v >= 1_000_000:
        s = f"{v / 1_000_000:.2f} M"
    elif v >= 1_000:
        s = f"{v / 1_000:.2f} K"
    else:
        s = f"{int(v)}"
    return s.replace('.00', '')


def parse_hp(text: str) -> Optional[HPValue]:
    if '/' not in text:
        return None
    a, b = text.split('/', 1)
    cur = parse_number(a)
    mx = parse_number(b)
    if cur <= 0 or mx <= 0:
        return None
    return HPValue(current=cur, maximum=mx)


def tech_available(text: str) -> TechStatus:
    t = text.strip()
    if re.search(r'\bLow\b', t, re.IGNORECASE):
        return TechStatus(slot=0, available=False, reason="Low")
    if re.search(r'\bCD\s+\d+', t, re.IGNORECASE):
        return TechStatus(slot=0, available=False, reason="CD")
    return TechStatus(slot=0, available=True)


def focus_ready(text: str) -> bool:
    t = text.strip().upper()
    if not t:
        return False
    return not ('FOCUS' in t and '%' in t)


def recognize_text(img: Image.Image) -> Tuple[str, float]:
    eng = _engine()
    if not eng:
        return ("", 0.0)
    try:
        if img.mode != 'RGB':
            img = img.convert('RGB')
        res, _ = eng(img)
        if not res:
            return ("", 0.0)
        texts = [line[1] for line in res if len(line) >= 2]
        confs = [line[2] for line in res if len(line) >= 3]
        full = '\n'.join(texts)
        avg = sum(confs) / len(confs) if confs else 0.0
        return (full, avg)
    except Exception:
        return ("", 0.0)


def parse_essence(text: str) -> Optional[Reward]:
    m = re.search(r'\[([DCBAS]\+?)\]', text, re.IGNORECASE)
    rank = m.group(1).upper() if m else None
    name = re.sub(r'\[[DCBAS]\+?\]', '', text, flags=re.IGNORECASE).strip()
    name = re.sub(r'\s+', ' ', name)
    if not name:
        return None
    return Reward(category='essence', name=name, rank=rank)


def parse_weapon_xp(text: str) -> Optional[WeaponXP]:
    m = re.search(r'([A-Za-z]+)\s*\+?\s*(\d+)\s*XP', text, re.IGNORECASE)
    if not m:
        return None
    return WeaponXP(weapon=m.group(1).strip(), xp=int(m.group(2)))


def parse_mastery(text: str, slot: int = 0) -> Optional[Mastery]:
    m = re.search(r'(.+?)\s*\+?(\d+)\s*[·•]\s*Lv\s*(\d+)', text, re.IGNORECASE)
    if not m:
        return None
    name = m.group(1).strip()
    uses = int(m.group(2))
    level = int(m.group(3))
    return Mastery(name=name, slot=slot,
                   level_before=level - 1 if uses > 0 else level,
                   level_after=level, uses=uses)


def screen_type(text: str) -> str:
    if re.search(r'Victory!', text, re.IGNORECASE):
        return 'victory'
    if re.search(r'(Defeat|You Died)', text, re.IGNORECASE):
        return 'defeat'
    if re.search(r'Fight\s*Beasts', text, re.IGNORECASE):
        return 'fight_beasts'
    if re.search(r'Battle', text, re.IGNORECASE):
        return 'battle'
    return 'unknown'
