import json
from pathlib import Path

from app.main import app

REPOSITORY_ROOT = Path(__file__).parents[2]
OPENAPI_SNAPSHOT = REPOSITORY_ROOT / "frontend" / "openapi.json"

OPENAPI_SNAPSHOT.write_text(
    json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
