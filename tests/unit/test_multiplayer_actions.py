"""Multiplayer action tests (issue #34): drive RoomManager with fake sockets."""
import asyncio
import json

from server.go_server import RoomManager


class FakeWS:
    def __init__(self):
        self.sent = []
        self.closed = False

    async def accept(self):
        pass

    async def send_text(self, text):
        self.sent.append(json.loads(text))

    async def close(self):
        self.closed = True

    def errors(self):
        return [m["message"] for m in self.sent if m.get("type") == "error"]

    def types(self):
        return [m.get("type") for m in self.sent]


def run(coro):
    return asyncio.run(coro)


async def two_players(room_id="r"):
    mgr = RoomManager()
    a, b = FakeWS(), FakeWS()
    room, ra = await mgr.connect_client(a, room_id, "host01", board_size=9)
    _, rb = await mgr.connect_client(b, room_id, "guest2", board_size=9)
    assert (ra, rb) == ("B", "W")
    return mgr, room, a, b


async def send(mgr, ws, room, pid, **msg):
    await mgr.handle_message(ws, room, pid, json.dumps(msg))


def test_switch_side_keeps_connection_and_swaps_roles():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, a, room, "host01", action="switch_side", color="W")
        assert not a.errors()
        assert room.players == {"host01": "W", "guest2": "B"}
        assert a.sent[-1]["your_role"] == "W" and b.sent[-1]["your_role"] == "B"
    run(go())


def test_switch_side_invalid_color_refused():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, a, room, "host01", action="switch_side", color="purple")
        assert a.errors() and room.players == {"host01": "B", "guest2": "W"}
    run(go())


def test_switch_side_both_refused_for_non_host():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, b, room, "guest2", action="switch_side", color="both")
        assert b.errors() and not room.is_debug
    run(go())


def test_kick_by_host_removes_and_closes_target():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, a, room, "host01", action="kick_player", target_player_id="guest2")
        assert "kicked" in b.types() and b.closed
        assert "guest2" not in room.players and b not in room.connections
        assert not a.errors()
    run(go())


def test_kick_by_non_host_refused():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, b, room, "guest2", action="kick_player", target_player_id="host01")
        assert b.errors() and "host01" in room.players and not a.closed
    run(go())


def test_host_cannot_kick_self():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, a, room, "host01", action="kick_player", target_player_id="host01")
        assert a.errors() and "host01" in room.players
    run(go())


def test_reset_is_broadcast_to_everyone():
    async def go():
        mgr, room, a, b = await two_players()
        base = len(room.game.history)
        await send(mgr, a, room, "host01", action="move", r=4, c=4)
        assert len(room.game.history) == base + 1
        await send(mgr, a, room, "host01", action="reset")
        for ws in (a, b):
            last = ws.sent[-1]
            assert last["last_action"]["action"] == "reset"
        assert len(room.game.history) == base
    run(go())


def test_observer_cannot_reset():
    async def go():
        mgr, room, a, b = await two_players()
        c = FakeWS()
        _, rc = await mgr.connect_client(c, "r", "watch3", board_size=9)
        assert rc == "observer"
        base = len(room.game.history)
        await send(mgr, a, room, "host01", action="move", r=4, c=4)
        await send(mgr, c, room, "watch3", action="reset")
        assert c.errors() and len(room.game.history) == base + 1
    run(go())


def test_client_cannot_self_declare_solo_to_move_for_opponent():
    async def go():
        mgr, room, a, b = await two_players()
        base = len(room.game.history)
        # Black to move; White tries to move with a forged is_solo flag.
        await send(mgr, b, room, "guest2", action="move", r=0, c=0, is_solo=True)
        assert b.errors() and len(room.game.history) == base
    run(go())


def test_move_errors_keep_connection_usable():
    async def go():
        mgr, room, a, b = await two_players()
        base = len(room.game.history)
        await send(mgr, a, room, "host01", action="move", r=4, c=4)
        await send(mgr, b, room, "guest2", action="move", r=4, c=4)   # occupied
        await send(mgr, a, room, "host01", action="move", r=0, c=0)   # out of turn
        await send(mgr, b, room, "guest2", action="move", r=99, c=0)  # off board
        await send(mgr, b, room, "guest2", action="move")             # missing coords
        assert len(b.errors()) == 3 and len(a.errors()) == 1
        await send(mgr, b, room, "guest2", action="move", r=0, c=0)   # still works
        assert len(room.game.history) == base + 2
    run(go())


def test_joiner_url_mode_cannot_change_existing_room():
    async def go():
        mgr, room, a, b = await two_players()
        c = FakeWS()
        await mgr.connect_client(c, "r", "evil99", is_solo=True, is_debug=True, is_ai=True)
        assert not room.is_debug and not room.is_solo and not room.is_ai
        assert "bot_stonebot" not in room.players
        base = len(room.game.history)
        await send(mgr, c, room, "evil99", action="move", r=0, c=0)
        assert c.errors() and len(room.game.history) == base
        for act in (dict(action="declare_winner", winner="B"),
                    dict(action="kick_player", target_player_id="host01"),
                    dict(action="manual_score_override", b_score=1, w_score=0),
                    dict(action="pause_clock")):
            c.sent.clear()
            await send(mgr, c, room, "evil99", **act)
            assert c.errors(), act
        assert not room.game.game_over and "host01" in room.players and not room.is_paused
    run(go())


def test_solo_room_play_both_sides_is_host_only():
    async def go():
        mgr = RoomManager()
        h, g = FakeWS(), FakeWS()
        room, _ = await mgr.connect_client(h, "s", "host01", board_size=9, is_solo=True)
        await mgr.connect_client(g, "s", "guest2", board_size=9)
        base = len(room.game.history)
        await send(mgr, h, room, "host01", action="move", r=4, c=4)
        await send(mgr, h, room, "host01", action="move", r=0, c=0)  # host plays both colours
        assert len(room.game.history) == base + 2
        await send(mgr, g, room, "guest2", action="move", r=1, c=1)  # guest gets no such power
        assert g.errors() and len(room.game.history) == base + 2
    run(go())


def test_observer_cannot_steal_a_seat_via_switch_side():
    async def go():
        mgr, room, a, b = await two_players()
        c = FakeWS()
        await mgr.connect_client(c, "r", "watch3", board_size=9)
        await send(mgr, c, room, "watch3", action="switch_side", color="W")
        assert c.errors()
        assert room.players == {"host01": "B", "guest2": "W"}
    run(go())


def test_seated_players_can_still_swap_colors():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, b, room, "guest2", action="switch_side", color="B")
        assert not b.errors() and room.players == {"host01": "W", "guest2": "B"}
    run(go())


def test_joiner_cannot_change_ai_difficulty_but_host_can():
    async def go():
        mgr = RoomManager()
        h, g = FakeWS(), FakeWS()
        room, _ = await mgr.connect_client(h, "ai", "host01", board_size=9, is_ai=True, ai_difficulty="easy")
        assert room.bot.difficulty == "easy"
        await mgr.connect_client(g, "ai", "guest2", board_size=9, ai_difficulty="hard")
        assert room.ai_difficulty == "easy" and room.bot.difficulty == "easy"
        await mgr.connect_client(FakeWS(), "ai", "host01", board_size=9, is_ai=True, ai_difficulty="hard")
        assert room.ai_difficulty == "hard" and room.bot.difficulty == "hard"
    run(go())


def test_kick_unknown_player_returns_error_without_broadcast():
    async def go():
        mgr, room, a, b = await two_players()
        n = len(b.sent)
        await send(mgr, a, room, "host01", action="kick_player", target_player_id="nobody")
        assert a.errors() and len(b.sent) == n
    run(go())


def test_kick_closes_socket_even_if_notice_fails_and_other_player_survives():
    async def go():
        mgr, room, a, b = await two_players()

        async def boom(_):
            raise RuntimeError("socket already gone")
        b.send_text = boom
        await send(mgr, a, room, "host01", action="kick_player", target_player_id="guest2")
        assert b.closed and b not in room.connections and a in room.connections
        await send(mgr, a, room, "host01", action="move", r=4, c=4)   # kicker still plays
        assert not a.errors()
    run(go())


def test_non_host_cannot_set_privacy():
    async def go():
        mgr, room, a, b = await two_players()
        await send(mgr, b, room, "guest2", action="set_room_privacy", password="lockout")
        assert b.errors() and room.password is None and not room.is_private
    run(go())


def test_disconnect_frees_seat_for_later_joiners():
    async def go():
        mgr, room, a, b = await two_players()
        await mgr.disconnect_client(b, room)
        c = FakeWS()
        _, role = await mgr.connect_client(c, "r", "guest3", board_size=9)
        assert role == "W"
        assert room.players["guest3"] == "W"
        assert "guest2" not in room.players
    run(go())


def test_host_can_start_ai_game_on_existing_online_room():
    async def go():
        mgr = RoomManager()
        host = FakeWS()
        room, role = await mgr.connect_client(host, "stonesync-main", "host01", board_size=9)
        assert role == "B" and not room.is_ai
        await mgr.disconnect_client(host, room)

        host2 = FakeWS()
        room, role = await mgr.connect_client(
            host2, "stonesync-main", "host01", board_size=9, is_ai=True, ai_difficulty="easy", apply_mode=True
        )
        assert room.is_ai and role == "B"
        assert room.players["bot_stonebot"] == "W"
        assert room.bot and room.bot.color == "W"
        await send(mgr, host2, room, "host01", action="move", r=2, c=2)
        assert not host2.errors()
        assert room.game.history  # human move plus bot reply
        assert room.game.current_player == "B"
        assert any(
            p.get("is_bot") for p in host2.sent[-1].get("players", [])
        )
    run(go())


def test_ai_switch_to_white_lets_bot_play_black_first():
    async def go():
        mgr = RoomManager()
        host = FakeWS()
        room, role = await mgr.connect_client(host, "ai-switch", "host01", board_size=9, is_ai=True)
        assert role == "B" and room.game.current_player == "B"
        await send(mgr, host, room, "host01", action="switch_side", color="W")
        assert not host.errors()
        assert room.players["host01"] == "W"
        assert room.players["bot_stonebot"] == "B"
        assert room.bot.color == "B"
        assert room.game.current_player == "W"
        assert room.game.last_move is not None
    run(go())


def test_host_reconnect_does_not_reset_live_ai_game():
    async def go():
        mgr = RoomManager()
        host = FakeWS()
        room, _ = await mgr.connect_client(host, "ai-live", "host01", board_size=9, is_ai=True)
        await send(mgr, host, room, "host01", action="move", r=2, c=2)
        history_len = len(room.game.history)
        await mgr.disconnect_client(host, room)
        host2 = FakeWS()
        room, role = await mgr.connect_client(host2, "ai-live", "host01", board_size=9, is_ai=False)
        assert role == "B"
        assert room.is_ai and room.bot is not None
        assert len(room.game.history) == history_len
    run(go())


def test_white_reconnect_keeps_color():
    async def go():
        mgr, room, a, b = await two_players()
        await mgr.disconnect_client(b, room)
        b2 = FakeWS()
        _, role = await mgr.connect_client(b2, "r", "guest2", board_size=9)
        assert role == "W"
        assert room.players["guest2"] == "W"
        assert room.players["host01"] == "B"
    run(go())


def test_switching_back_to_online_reseats_connected_opponent():
    async def go():
        mgr, room, a, b = await two_players()
        await mgr.connect_client(a, "r", "host01", board_size=9, is_ai=True, apply_mode=True)
        assert room.is_ai and "guest2" not in room.players
        await mgr.connect_client(a, "r", "host01", board_size=9, apply_mode=True)
        assert not room.is_ai
        assert room.players.get("guest2") in ("B", "W")
        assert b in room.connections
    run(go())


def test_switch_side_keeps_disconnected_opponent_reservation():
    async def go():
        mgr, room, a, b = await two_players()
        await mgr.disconnect_client(b, room)
        assert room.players.get("guest2") == "W"
        await send(mgr, a, room, "host01", action="switch_side", color="B")
        assert room.players.get("guest2") == "W"
        b2 = FakeWS()
        _, role = await mgr.connect_client(b2, "r", "guest2", board_size=9)
        assert role == "W"
    run(go())


def test_side_switch_during_bot_think_does_not_pass_human_turn():
    async def go():
        mgr = RoomManager()
        host = FakeWS()
        room, role = await mgr.connect_client(
            host, "ai-switch-race", "host01", board_size=9, is_ai=True, apply_mode=True
        )
        assert role == "B"
        room.players["host01"] = "W"
        room.seat_ai_opponent("host01")
        assert room.bot.color == "B"
        assert room.game.current_player == "B"
        task = asyncio.create_task(room.trigger_ai_turn_if_needed())
        await asyncio.sleep(0.05)
        room.players["host01"] = "B"
        room.seat_ai_opponent("host01")
        assert room.bot.color == "W"
        await task
        assert room.game.current_player == "B"
        assert room.game.last_move is None
        assert room.game.pass_count == 0
    run(go())


def test_leaving_ai_during_bot_think_does_not_crash():
    async def go():
        mgr = RoomManager()
        host = FakeWS()
        room, role = await mgr.connect_client(
            host, "ai-race", "host01", board_size=9, is_ai=True, apply_mode=True
        )
        assert role == "B"
        room.players["host01"] = "W"
        room.seat_ai_opponent("host01")
        assert room.bot.color == "B"
        assert room.game.current_player == "B"
        task = asyncio.create_task(room.trigger_ai_turn_if_needed())
        await asyncio.sleep(0.05)
        room.apply_host_mode("host01", is_ai=False)
        await task
        assert not room.is_ai
        assert room.bot is None
        assert room.game.last_move is None
    run(go())


def test_reseat_prefers_returning_opponent_over_earlier_spectator():
    async def go():
        mgr, room, a, b = await two_players()
        spectator = FakeWS()
        await mgr.connect_client(spectator, "r", "watch3", board_size=9)
        await mgr.connect_client(a, "r", "host01", board_size=9, is_ai=True, apply_mode=True)
        await mgr.disconnect_client(b, room)
        b2 = FakeWS()
        await mgr.connect_client(b2, "r", "guest2", board_size=9)
        await mgr.connect_client(a, "r", "host01", board_size=9, apply_mode=True)
        assert not room.is_ai
        assert room.players.get("guest2") in ("B", "W")
        assert "watch3" not in room.players
    run(go())
