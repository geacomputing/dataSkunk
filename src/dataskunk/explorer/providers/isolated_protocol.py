"""Private worker pipe protocol and per-request parent rate coordination."""
from __future__ import annotations

import json
import os
import sys


class WorkerProtocol:
    def __init__(self):
        # Do this before importing a provider SDK. Only this process is affected.
        self.output = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        self.null = open(os.devnull, "w", encoding="utf-8")
        os.dup2(self.null.fileno(), 1)
        os.dup2(self.null.fileno(), 2)
        sys.stdout = self.null
        sys.stderr = self.null

    def send(self, message):
        self.output.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
        self.output.flush()

    def wait(self):
        self.send({"event": "rate"})
        answer = sys.stdin.readline()
        if not answer or json.loads(answer) != {"grant": True}:
            raise RuntimeError("Rate coordinator unavailable")
