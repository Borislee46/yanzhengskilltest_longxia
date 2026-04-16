import io
import sys


def configure_stdio_utf8() -> None:
    enc = getattr(sys.stdout, "encoding", None) or ""
    if enc.lower() == "utf-8":
        return
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True
        )
    if hasattr(sys.stderr, "buffer"):
        sys.stderr = io.TextIOWrapper(
            sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True
        )


configure_stdio_utf8()
