"""Local JSONL audit log for published posts and dry-runs."""

import json
from datetime import datetime, timezone
from pathlib import Path
from collections import deque
import warnings
from typing import Any, Dict, List, Optional

DEFAULT_LOG_PATH = Path(".x_civic_audit.jsonl")


def record_audit_event(
    action: str,
    payload: Dict[str, Any],
    dry_run: bool,
    tweet_id: Optional[str] = None,
    log_path: Path = DEFAULT_LOG_PATH,
    status: str = "success",
    operation_id: Optional[str] = None,
) -> None:
    """Append a structured audit record to a local JSONL file."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "dry_run": dry_run,
        "tweet_id": tweet_id,
        "payload": payload,
        "status": status,
        "operation_id": operation_id,
    }
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_audit_events(
    limit: int = 20,
    log_path: Path = DEFAULT_LOG_PATH,
) -> List[Dict[str, Any]]:
    """Read the most recent audit records."""
    if limit <= 0:
        raise ValueError("limit must be a positive integer")
    log_path = Path(log_path)
    if not log_path.exists():
        return []
    events = deque(maxlen=limit)
    with log_path.open(encoding="utf-8") as fh:
        for number, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("Expected object")
                events.append(event)
            except ValueError:
                warnings.warn(f"Skipping malformed audit record at line {number}", RuntimeWarning)
    return list(events)
