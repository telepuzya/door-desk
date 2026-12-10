import json
from dataclasses import dataclass
from pathlib import Path

DISCOUNT_TABLE = ((6, 7), (3, 5))
CATEGORY_MAP = {"interior_door": "interior_door", "entrance_door": "entrance_door", "fittings": "fittings"}


@dataclass(frozen=True)
class Item:
    sku: str
    name: str
    category: str
    price_uah: int
    stock: dict
    color: str
    material: str
    description: str

    def sizes_in_stock(self) -> list[int]:
        return sorted(int(k) for k, v in self.stock.items() if k != "any" and v > 0)

    def stock_for(self, width: int | None) -> int | None:
        if "any" in self.stock:
            return self.stock["any"]
        if width is None:
            return None
        return self.stock.get(str(width), 0)

    def available_widths(self) -> list[int]:
        return sorted(int(k) for k in self.stock if k != "any")


class Catalog:
    def __init__(self, items: list[Item]) -> None:
        self.items = items
        self.by_sku = {i.sku: i for i in items}

    @classmethod
    def load(cls, path: str = "data/catalog.json") -> "Catalog":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Item(**row) for row in raw])

    def get(self, sku: str) -> Item | None:
        return self.by_sku.get(sku)


def discount_for(quantity: int) -> int:
    for threshold, percent in DISCOUNT_TABLE:
        if quantity >= threshold:
            return percent
    return 0
