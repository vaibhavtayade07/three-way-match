"""CLI: ``python -m app.audit.verify`` recomputes the audit hash chain (``make audit-verify``)."""

from __future__ import annotations

import json
import sys

from app.audit.log import verify_chain
from app.db.session import session_scope


def main() -> int:
    with session_scope() as session:
        result = verify_chain(session)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
