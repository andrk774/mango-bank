"""Internal fresh-process ASGI smoke for the controlled fixture restore."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import main
import payments
import store as s


def run():
    if not (s.HOME / "OFFLINE").is_file():
        raise RuntimeError("Restored offline fixture required")
    with TestClient(main.app, headers={"X-Mango": "1"}) as api:
        login = (
            api.post(
                "/api/login",
                json={"name": "fixture_owner", "password": "fixture-password-only"},
            ).status_code
            == 200
        )
        state = api.get("/api/state")
        history = state.status_code == 200 and len(state.json()["history"]) > 0
        with s.db() as c:
            profile = s.profile(c, "fixture_owner")
            external_disabled = set(payments.enabled(c, profile)) == {"demo"}
        health = api.get("/health").status_code == 200
        logout = api.post("/api/logout", json={}).status_code == 200
        session_revoked = api.get("/api/state").status_code == 401
    values = {
        "login": login,
        "history": history,
        "health": health,
        "external_disabled": external_disabled,
        "logout": logout,
        "session_revoked": session_revoked,
    }
    return dict(values, passed=all(values.values()), browser_UI_verified=False)


if __name__ == "__main__":
    result = run()
    print(json.dumps(result))
    raise SystemExit(0 if result["passed"] else 1)
