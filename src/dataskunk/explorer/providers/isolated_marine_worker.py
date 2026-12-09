"""Private Marine authentication worker; never return tokens or SDK output."""
from __future__ import annotations

import json
import sys
def main():
    from dataskunk.explorer.providers.isolated_protocol import WorkerProtocol
    protocol = WorkerProtocol()
    from dataskunk.explorer.providers.ecmwf_api import MeteredSession
    from dataskunk.explorer.providers.marine_auth import authenticate_marine
    for line in sys.stdin:
        try:
            command = json.loads(line)
            if command.get("op") == "close": break
            if command.get("op") != "connect":
                protocol.send({"event": "error"})
                continue
            session = MeteredSession(protocol)
            try:
                result = authenticate_marine(command.get("username"), command.get("password"), session)
            finally:
                session.close()
            protocol.send({"event": "result", "value": result})
        except BaseException:
            protocol.send({"event": "error"})


if __name__ == "__main__":
    main()
