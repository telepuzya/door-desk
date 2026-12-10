import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalog import Catalog
from app.settings import load_settings
from app.storage import Storage


def main() -> None:
    settings = load_settings()
    catalog = Catalog.load()
    skus = [i.sku for i in catalog.items]
    if len(skus) != len(set(skus)):
        raise SystemExit("дублікати артикулів у data/catalog.json")
    for item in catalog.items:
        if item.price_uah <= 0 or not item.stock:
            raise SystemExit(f"некоректний запис каталогу {item.sku}")
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Storage(settings.database_path).ping()
    print(f"каталог: {len(skus)} позицій, база: {settings.database_path}")


if __name__ == "__main__":
    main()
