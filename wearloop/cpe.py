"""Wardrobe maths: cost per wear, duplicate checking, look ranking.

Everything here is pure: no network, no files, so it is cheap to test and the
same numbers are used by the API and the UI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

CATEGORIES = ("outer", "top", "bottom", "dress", "shoes", "bag", "accessory")

# A colour is compared in RGB; these names are common in product titles.
NAMED_COLOURS = {
    "black": (17, 17, 17),
    "white": (245, 245, 245),
    "ivory": (240, 234, 214),
    "beige": (214, 200, 172),
    "camel": (193, 154, 107),
    "brown": (110, 75, 50),
    "grey": (128, 128, 128),
    "gray": (128, 128, 128),
    "charcoal": (54, 57, 60),
    "navy": (23, 35, 66),
    "blue": (40, 90, 180),
    "denim": (70, 100, 140),
    "sky": (135, 190, 225),
    "green": (60, 130, 80),
    "khaki": (160, 150, 110),
    "olive": (110, 110, 60),
    "red": (190, 40, 40),
    "pink": (230, 150, 170),
    "purple": (120, 70, 150),
    "yellow": (230, 200, 60),
    "orange": (230, 130, 50),
}

STOPWORDS = {
    "a", "an", "the", "and", "with", "for", "of", "in", "on", "to",
    "men", "mens", "women", "womens", "unisex", "new", "basic", "daily",
}

# Default target every wardrobe item should reach; used for break-even hints.
DEFAULT_TARGET_CPE = 3000.0


def cost_per_wear(price: float, wears: int) -> float | None:
    """Price paid divided by the number of wears. None when it has never been worn."""
    if price is None or price < 0:
        raise ValueError("price must be zero or more")
    if wears is None or wears < 0:
        raise ValueError("wears must be zero or more")
    if wears == 0:
        return None
    return round(price / wears, 0)


def wears_to_target(price: float, wears: int, target: float = DEFAULT_TARGET_CPE) -> int:
    """How many more wears until this piece reaches the target cost per wear."""
    if target <= 0:
        raise ValueError("target must be positive")
    needed = int(-(-price // target))  # ceil without float error
    return max(0, needed - wears)


def break_even_wears(price: float, target: float = DEFAULT_TARGET_CPE) -> int:
    return wears_to_target(price, 0, target)


def parse_colour(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    text = value.strip().lower()
    if text in NAMED_COLOURS:
        return NAMED_COLOURS[text]
    match = re.fullmatch(r"#?([0-9a-f]{6})", text)
    if match:
        hexa = match.group(1)
        return tuple(int(hexa[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    for name, rgb in NAMED_COLOURS.items():
        if name in text:
            return rgb
    return None


def colour_distance(a: str | None, b: str | None) -> float | None:
    """0 = same colour, 1 = as different as black and white. None if unknown."""
    ca, cb = parse_colour(a), parse_colour(b)
    if ca is None or cb is None:
        return None
    diff = sum((x - y) ** 2 for x, y in zip(ca, cb)) ** 0.5
    return round(min(1.0, diff / 441.67), 3)  # 441.67 = distance between black and white


def tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    words = re.split(r"[^0-9a-z가-힣]+", text.lower())
    return {w for w in words if len(w) > 1 and w not in STOPWORDS}


def keyword_overlap(a: str | None, b: str | None) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return round(len(ta & tb) / len(ta | tb), 3)


@dataclass
class Overlap:
    item_id: str
    name: str
    score: float
    reasons: list[str]


def overlap_score(candidate: dict, item: dict) -> tuple[float, list[str]]:
    """How much a piece already in the wardrobe covers the same role as a candidate."""
    score = 0.0
    reasons: list[str] = []

    same_category = candidate.get("category") and candidate.get("category") == item.get("category")
    if same_category:
        score += 0.5
        reasons.append(f"same category ({item.get('category')})")

    dist = colour_distance(candidate.get("colour"), item.get("colour"))
    if dist is not None:
        if dist < 0.12:
            score += 0.3
            reasons.append(f"same colour ({item.get('colour')})")
        elif dist < 0.3:
            score += 0.18
            reasons.append(f"close colour ({item.get('colour')} vs {candidate.get('colour')})")

    words = keyword_overlap(candidate.get("name"), item.get("name"))
    if words >= 0.2:
        score += min(0.2, 0.2 * words / 0.2 if words >= 0.2 else 0.0)
        if words >= 0.2:
            reasons.append(f"similar name ({words:.0%} word overlap)")

    return round(min(1.0, score), 3), reasons


def find_overlaps(candidate: dict, items: Iterable[dict], threshold: float = 0.5) -> list[Overlap]:
    found: list[Overlap] = []
    for item in items:
        score, reasons = overlap_score(candidate, item)
        if score >= threshold:
            found.append(Overlap(str(item.get("id")), item.get("name", ""), score, reasons))
    found.sort(key=lambda o: o.score, reverse=True)
    return found


def purchase_verdict(price: float, overlaps: Sequence[Overlap], target: float = DEFAULT_TARGET_CPE) -> dict:
    """The one line the shopper reads before buying."""
    if overlaps:
        top = overlaps[0]
        return {
            "decision": "wait",
            "headline": f"Your wardrobe already covers this: {top.name}",
            "detail": (
                f"{len(overlaps)} {'piece' if len(overlaps) == 1 else 'pieces'} overlap, "
                f"the closest at {top.score:.0%}. "
                f"At ₩{price:,.0f} you would need {break_even_wears(price, target):,} wears "
                f"at ₩{target:,.0f} per wear to break even."
            ),
            "break_even_wears": break_even_wears(price, target),
        }
    return {
        "decision": "buy",
        "headline": "Nothing in your wardrobe fills this gap",
        "detail": (
            f"At ₩{price:,.0f} it reaches ₩{target:,.0f} per wear after "
            f"{break_even_wears(price, target):,} wears."
        ),
        "break_even_wears": break_even_wears(price, target),
    }


def wardrobe_value(items: Sequence[dict], target: float = DEFAULT_TARGET_CPE) -> dict:
    """Summary shown on the wardrobe screen."""
    priced = [i for i in items if (i.get("price") or 0) > 0]
    total_price = sum(float(i.get("price") or 0) for i in priced)
    total_wears = sum(int(i.get("wears") or 0) for i in priced)
    overall = round(total_price / total_wears, 0) if total_wears else None
    under_used = [
        i for i in priced if wears_to_target(float(i["price"]), int(i.get("wears") or 0), target) > 0
    ]
    return {
        "items": len(items),
        "total_price": total_price,
        "total_wears": total_wears,
        "average_cost_per_wear": overall,
        "target": target,
        "under_used": len(under_used),
    }


def rank_looks(looks: Sequence[dict]) -> list[dict]:
    """Prefer approved, finished looks; break ties by lower cost per wear."""
    def key(look: dict) -> tuple:
        approved = 1 if look.get("approved") else 0
        finished = 1 if look.get("status") == "success" else 0
        cpe = look.get("cost_per_wear")
        cpe_key = cpe if isinstance(cpe, (int, float)) else float("inf")
        return (-approved, -finished, cpe_key, look.get("created_at", ""))

    return sorted(looks, key=key)


def slug(text: str, limit: int = 40) -> str:
    cleaned = re.sub(r"[^0-9a-zA-Z가-힣]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned[:limit] or "item"
