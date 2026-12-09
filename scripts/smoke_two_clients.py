#!/usr/bin/env python3
"""Two-client smoke test for a running StoneSync server.

Usage: python3 scripts/smoke_two_clients.py [BASE_URL]   (default http://127.0.0.1:8080)

Connects two WebSocket players to a fresh room, plays a move, and checks that the other
player sees it, that an occupied point and an out-of-turn move are refused, and that
switch_side, kick_player and reset keep the connection alive. Exits non-zero on failure.
Needs the `websockets` package (already in requirements.txt).
"""
import asyncio
import json
import sys
import uuid
from urllib.parse import urlparse

import websockets


async def drain(ws, timeout=0.5):
    out = []
    try:
        while True:
            out.append(json.loads(await asyncio.wait_for(ws.recv(), timeout)))
    except (asyncio.TimeoutError, websockets.ConnectionClosed):
        pass
    return out


def errors(msgs):
    return [m["message"] for m in msgs if m.get("type") == "error"]


async def send(ws, **msg):
    await ws.send(json.dumps(msg))


async def run(base: str) -> list:
    u = urlparse(base)
    scheme = "wss" if u.scheme == "https" else "ws"
    room = f"smoke-{uuid.uuid4().hex[:8]}"
    url = f"{scheme}://{u.netloc}/ws/go/{room}?board_size=9&player_id="
    failures = []

    def check(ok, what):
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            failures.append(what)

    async with websockets.connect(url + "smokeAAA") as a, websockets.connect(url + "smokeBBB") as b:
        first_a = await drain(a)
        await drain(b)
        check(any(m.get("your_role") == "B" for m in first_a), "first player is Black")

        await send(a, action="move", r=4, c=4)
        check(any(m.get("last_action", {}).get("action") == "move" for m in await drain(b)), "opponent sees the move")
        await drain(a)

        await send(b, action="move", r=4, c=4)
        check(bool(errors(await drain(b))), "occupied point refused")
        await send(a, action="move", r=0, c=0)
        check(bool(errors(await drain(a))), "out-of-turn move refused")

        await send(a, action="switch_side", color="W")
        check(not errors(await drain(a)), "switch_side keeps the connection alive")
        await send(a, action="reset")
        check(any(m.get("last_action", {}).get("action") == "reset" for m in await drain(b)), "reset reaches the other player")
        await send(b, action="kick_player", target_player_id="smokeAAA")
        check(bool(errors(await drain(b))), "non-host kick refused")
        await send(a, action="kick_player", target_player_id="smokeBBB")
        await drain(a)
        try:
            await asyncio.wait_for(b.wait_closed(), 2)
            check(True, "host kick closes the kicked player's socket")
        except asyncio.TimeoutError:
            check(False, "host kick closes the kicked player's socket")
    return failures


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    failed = asyncio.run(run(base))
    sys.exit(1 if failed else 0)
