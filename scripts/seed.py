"""Load the mock ERP and demo users: ``uv run --project api python scripts/seed.py``."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from app.seed import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
