import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import create_app
from app.settings import Settings

settings = Settings(_env_file=None, log_stdout=False, log_file="", db_path=":memory:")
app = create_app(settings)
Path("docs/openapi.json").write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
print("docs/openapi.json оновлено")
