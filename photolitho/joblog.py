from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

log = logging.getLogger("photolitho")


class JobLog:
    """Timestamped event record (tool time), saved as the job report."""

    def __init__(self, clock) -> None:
        self.clock = clock
        self.events: List[Dict[str, Any]] = []
        self.data: Dict[str, Any] = {}

    def event(self, step: str, message: str, **fields: Any) -> None:
        entry = {"t": round(self.clock.now(), 3), "step": step, "message": message}
        entry.update(fields)
        self.events.append(entry)
        log.info("[%8.1fs] %-10s %s", entry["t"], step, message)

    def to_dict(self) -> Dict[str, Any]:
        return {"data": self.data, "events": self.events}

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
