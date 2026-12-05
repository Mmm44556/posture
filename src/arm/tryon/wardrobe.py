"""Outfit state: one garment per slot (outer optional), switched by keys or the gesture menu."""

from __future__ import annotations

from collections.abc import Sequence

SLOTS = ("footwear", "bottom", "top", "outer")  # layer order, innermost first
OPTIONAL = {"outer"}


class Wardrobe:
    """``index``: entries of ``assets/garments/index.json`` (id, slot, layer)."""

    def __init__(self, index: Sequence[dict], outfit: Sequence[str] = ()):
        self.by_slot: dict[str, list[str]] = {s: [] for s in SLOTS}
        self.slot_of: dict[str, str] = {}
        for g in sorted(index, key=lambda g: (int(g["layer"]), g["id"])):
            self.by_slot.setdefault(g["slot"], []).append(g["id"])
            self.slot_of[g["id"]] = g["slot"]
        self.current: dict[str, str | None] = {
            s: (None if s in OPTIONAL or not ids else ids[0]) for s, ids in self.by_slot.items()
        }
        self._last_outer = next(iter(self.by_slot.get("outer", [])), None)
        for gid in outfit:
            self.select(gid, toggle=False)

    @property
    def outfit(self) -> tuple[str, ...]:
        """Current garment ids, innermost layer first."""
        order = {s: i for i, s in enumerate(SLOTS)}
        slots = sorted(self.current, key=lambda s: order.get(s, len(order)))
        return tuple(g for s in slots if (g := self.current[s]) is not None)

    def select(self, gid: str, toggle: bool = True) -> bool:
        """Wear ``gid``; for an optional slot, selecting the worn garment takes it off when
        ``toggle``. Returns True if the outfit changed."""
        if gid not in self.slot_of:
            raise KeyError(f"unknown garment {gid!r}")
        slot = self.slot_of[gid]
        before = self.current.get(slot)
        if slot in OPTIONAL and toggle and before == gid:
            self.current[slot] = None
        else:
            self.current[slot] = gid
            if slot == "outer":
                self._last_outer = gid
        return self.current[slot] != before

    def cycle(self, slot: str, step: int = 1) -> bool:
        ids = self.by_slot.get(slot, [])
        if not ids:
            return False
        cur = self.current.get(slot)
        i = ids.index(cur) if cur in ids else -1 if step > 0 else 0
        return self.select(ids[(i + step) % len(ids)], toggle=False)

    def toggle_outer(self) -> bool:
        cur = self.current.get("outer")
        if cur is not None:
            self.current["outer"] = None
            return True
        if self._last_outer is None:
            return False
        return self.select(self._last_outer, toggle=False)
