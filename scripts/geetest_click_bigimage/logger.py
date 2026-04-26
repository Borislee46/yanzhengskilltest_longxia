import json
import sys
from datetime import datetime, timezone


class SkillLogger:
    def __init__(self, scope: str, *, trace_id: str | None = None):
        self.scope = scope
        self.trace_id = trace_id

    def _emit(self, level: str, msg: str, **kwargs) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "scope": self.scope,
            "level": level,
            "msg": msg,
            **({"trace_id": self.trace_id} if self.trace_id else {}),
            **kwargs,
        }
        print(json.dumps(record, ensure_ascii=False, default=str), file=sys.stderr, flush=True)

    def info(self, msg: str, **kwargs) -> None:
        self._emit("info", msg, **kwargs)

    def warn(self, msg: str, **kwargs) -> None:
        self._emit("warn", msg, **kwargs)

    def error(self, msg: str, **kwargs) -> None:
        self._emit("error", msg, **kwargs)
