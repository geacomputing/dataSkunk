"""Private ECMWF metadata worker; communicate only over its inherited pipes."""
from __future__ import annotations

# Isolate third-party stdout/stderr before importing the provider SDK. The
# protocol has a private duplicate of stdout; no global parent state changes.
import os
import sys

_protocol = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
_null = open(os.devnull, "w", encoding="utf-8")
os.dup2(_null.fileno(), 1)
os.dup2(_null.fileno(), 2)
sys.stdout = _null
sys.stderr = _null

import json
from dataskunk.explorer.providers.api_base import contains_redaction, scrub, secret_variants
from dataskunk.explorer.providers.credentials import Credentials
from dataskunk.explorer.providers.ecmwf_api import _LocalECMWFAdapter


def send(message):
    _protocol.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    _protocol.flush()


class ParentLimiter:
    def wait(self):
        send({"event": "rate"})
        answer = sys.stdin.readline()
        if not answer or json.loads(answer) != {"grant": True}:
            raise RuntimeError("Rate coordinator unavailable")


def main():
    adapter = None
    secrets = ()
    for line in sys.stdin:
        try:
            command = json.loads(line)
            operation = command.get("op")
            if operation == "connect":
                key = command.get("key")
                secrets = secret_variants((key,))
                adapter = _LocalECMWFAdapter(command["provider"], Credentials(key=key), ParentLimiter(), command["client_kind"])
                result = adapter.connect()
            elif operation == "harvest" and adapter:
                result = list(adapter.harvest(command["dataset"]))
            elif operation == "constraints" and adapter:
                result = list(adapter.apply_constraints(command["dataset"], command["selection"]))
            elif operation == "close":
                break
            else:
                result = None
            result = scrub(result, secrets)
            if operation == "harvest" and isinstance(result, list) and result and isinstance(result[0], list):
                for claim in result[0]:
                    if isinstance(claim, dict) and contains_redaction(claim.get("value")):
                        claim["validation_status"] = "undetermined"
            send({"event": "result", "value": result})
        except BaseException:
            # Never propagate third-party exception contents to the parent.
            send({"event": "error"})


if __name__ == "__main__":
    main()
