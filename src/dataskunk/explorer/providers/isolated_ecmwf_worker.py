"""Private ECMWF metadata worker; communicate only over its inherited pipes."""
from __future__ import annotations

# Redirect only this worker before importing a provider SDK.
import json
import sys
def main():
    from dataskunk.explorer.providers.isolated_protocol import WorkerProtocol
    protocol = WorkerProtocol()
    from dataskunk.explorer.providers.api_base import contains_redaction, scrub, secret_variants
    from dataskunk.explorer.providers.credentials import Credentials
    from dataskunk.explorer.providers.ecmwf_api import _LocalECMWFAdapter
    adapter = None
    secrets = ()
    for line in sys.stdin:
        try:
            command = json.loads(line)
            operation = command.get("op")
            if operation == "connect":
                key = command.get("key")
                secrets = secret_variants((key,))
                adapter = _LocalECMWFAdapter(command["provider"], Credentials(key=key), protocol, command["client_kind"])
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
            protocol.send({"event": "result", "value": result})
        except BaseException:
            # Never propagate third-party exception contents to the parent.
            protocol.send({"event": "error"})


if __name__ == "__main__":
    main()
