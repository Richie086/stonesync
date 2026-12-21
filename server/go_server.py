"""
StoneSync Room & WebSocket Server Manager
Manages room instances, player identity registration, and authoritative state broadcasting over WebSockets.
"""
import asyncio
import json
import logging
import time
from typing import Dict, Set, Optional, Any, Tuple
from fastapi import WebSocket, WebSocketDisconnect
from server.go_game import GoGame
from server.agents.bot import StoneBot
from server.evaluator import evaluate_game

logger = logging.getLogger("StoneSyncServer")

class Room:
    def __init__(
        self,
        room_id: str,
        board_size: int = 19,
        komi: Optional[float] = None,
        handicap: int = 0,
        is_solo: bool = False,
        is_ai: bool = False,
        is_debug: bool = False,
        time_control: str = 'none',
        main_time_sec: float = 600.0,
        byoyomi_periods: int = 3,
        byoyomi_time_sec: float = 30.0,
        fischer_increment_sec: float = 5.0,
        ai_difficulty: str = 'medium'
    ):
        if board_size not in (9, 13, 19):
            board_size = 19
        self.room_id = room_id
        self.is_solo = is_solo or is_debug
        self.is_ai = is_ai
        self.is_debug = is_debug
        self.ai_difficulty = ai_difficulty.lower()

        self.game = GoGame(
            board_size=board_size,
            komi=komi,
            handicap=handicap,
            time_control=time_control,
            main_time_sec=main_time_sec,
            byoyomi_periods=byoyomi_periods,
            byoyomi_time_sec=byoyomi_time_sec,
            fischer_increment_sec=fischer_increment_sec
        )
        self.players: Dict[str, str] = {}
        self.player_names: Dict[str, str] = {}
        self.connections: Dict[WebSocket, str] = {}
        self.lock = asyncio.Lock()
        self.chat_history: list = []
        self.host_id: Optional[str] = None
        self.is_paused: bool = False
        self.password: Optional[str] = None
        self.is_private: bool = False
        self._cached_eval: Optional[dict] = None
        self._cached_eval_move_count: int = -1

        if self.is_ai:
            self.players["bot_stonebot"] = "W"
            self.player_names["bot_stonebot"] = f"StoneBot ({self.ai_difficulty.capitalize()})"
            self.bot = StoneBot(color="W", difficulty=self.ai_difficulty)
        else:
            self.bot = None

    def register_player(self, player_id: str, preferred_color: Optional[str] = None, name: Optional[str] = None) -> str:
        """Assign role ('B', 'W', or 'observer') to player_id, swapping roles if necessary."""
        if name:
            self.player_names[player_id] = name
        elif player_id not in self.player_names:
            self.player_names[player_id] = player_id[:6]

        if not self.host_id:
            self.host_id = player_id

        if preferred_color in ('B', 'W'):
            other_occupant = None
            for pid, color in list(self.players.items()):
                if pid != player_id and color == preferred_color:
                    other_occupant = pid
                    break

            old_color = self.players.get(player_id)

            if other_occupant and old_color in ('B', 'W'):
                self.players[player_id] = preferred_color
                self.players[other_occupant] = old_color
                return preferred_color
            elif not other_occupant:
                self.players[player_id] = preferred_color
                return preferred_color
            else:
                opposite = 'W' if preferred_color == 'B' else 'B'
                self.players[player_id] = preferred_color
                self.players[other_occupant] = opposite
                return preferred_color

        if player_id in self.players:
            return self.players[player_id]

        assigned_colors = set(self.players.values())
        if 'B' not in assigned_colors:
            self.players[player_id] = 'B'
            return 'B'
        elif 'W' not in assigned_colors:
            self.players[player_id] = 'W'
            return 'W'
        else:
            return 'observer'

    def get_players_info(self) -> list:
        return [
            {
                "player_id": pid,
                "short_id": self.player_names.get(pid) or ("StoneBot" if pid == "bot_stonebot" else pid[:6]),
                "name": self.player_names.get(pid) or ("StoneBot" if pid == "bot_stonebot" else pid[:6]),
                "color": color,
                "is_bot": pid == "bot_stonebot"
            }
            for pid, color in self.players.items()
        ]

    def get_state_payload(self) -> dict:
        move_count = len(self.game.history)
        if self._cached_eval is None or self._cached_eval_move_count != move_count:
            self._cached_eval = evaluate_game(self.game)
            self._cached_eval_move_count = move_count

        return {
            "type": "state",
            "room_id": self.room_id,
            "host_id": self.host_id,
            "is_paused": self.is_paused,
            "is_private": self.is_private,
            "ai_difficulty": self.ai_difficulty,
            "game_state": self.game.to_dict(now_ts=time.time()),
            "players": self.get_players_info(),
            "chat_history": self.chat_history[-50:],
            "ai_evaluation": self._cached_eval
        }



    async def broadcast(self, message: dict):
        payload_str = json.dumps(message)
        disconnected = []
        for ws in list(self.connections.keys()):
            try:
                await ws.send_text(payload_str)
            except Exception as e:
                logger.warning(f"Error broadcasting to client: {e}")
                disconnected.append(ws)
        for ws in disconnected:
            self.connections.pop(ws, None)

    async def trigger_ai_turn_if_needed(self):
        if not self.is_ai or not self.bot or self.game.game_over:
            return

        if self.game.current_player == self.bot.color:
            await asyncio.sleep(0.3)  # Brief pause for human realism
            move = self.bot.select_move(self.game)
            if move is None:
                try:
                    res = self.game.pass_turn(self.bot.color)
                    state = self.get_state_payload()
                    state["last_action"] = {"action": "pass", "by": self.bot.color, "game_over": res["game_over"]}
                    await self.broadcast(state)
                except ValueError:
                    pass
            else:
                r, c = move
                try:
                    res = self.game.place_stone(r, c, self.bot.color)
                    state = self.get_state_payload()
                    state["last_action"] = {"action": "move", "captured": res["captured"], "by": self.bot.color}
                    await self.broadcast(state)
                except ValueError:
                    pass


class RoomManager:
    def __init__(self):
        self.rooms: Dict[str, Room] = {}

    def get_or_create_room(
        self,
        room_id: str,
        board_size: int = 19,
        komi: Optional[float] = None,
        handicap: int = 0,
        is_solo: bool = False,
        is_ai: bool = False,
        is_debug: bool = False,
        time_control: str = 'none',
        main_time_sec: float = 600.0,
        byoyomi_periods: int = 3,
        byoyomi_time_sec: float = 30.0,
        fischer_increment_sec: float = 5.0,
        ai_difficulty: str = 'medium'
    ) -> Room:
        if room_id not in self.rooms:
            self.rooms[room_id] = Room(
                room_id,
                board_size=board_size,
                komi=komi,
                handicap=handicap,
                is_solo=is_solo,
                is_ai=is_ai,
                is_debug=is_debug,
                time_control=time_control,
                main_time_sec=main_time_sec,
                byoyomi_periods=byoyomi_periods,
                byoyomi_time_sec=byoyomi_time_sec,
                fischer_increment_sec=fischer_increment_sec,
                ai_difficulty=ai_difficulty
            )
        return self.rooms[room_id]

    async def connect_client(
        self,
        websocket: WebSocket,
        room_id: str,
        player_id: str,
        player_name: Optional[str] = None,
        board_size: int = 19,
        komi: Optional[float] = None,
        handicap: int = 0,
        is_solo: bool = False,
        is_ai: bool = False,
        is_debug: bool = False,
        time_control: str = 'none',
        main_time_sec: float = 600.0,
        byoyomi_periods: int = 3,
        byoyomi_time_sec: float = 30.0,
        fischer_increment_sec: float = 5.0,
        ai_difficulty: str = 'medium'
    ) -> Tuple[Room, str]:
        await websocket.accept()
        room = self.get_or_create_room(
            room_id,
            board_size=board_size,
            komi=komi,
            handicap=handicap,
            is_solo=is_solo,
            is_ai=is_ai,
            is_debug=is_debug,
            time_control=time_control,
            main_time_sec=main_time_sec,
            byoyomi_periods=byoyomi_periods,
            byoyomi_time_sec=byoyomi_time_sec,
            fischer_increment_sec=fischer_increment_sec,
            ai_difficulty=ai_difficulty
        )
        # Solo/debug/AI mode is fixed when the room is created (Room.__init__).
        # Never let a later joiner's URL parameters change an existing room.

        async with room.lock:
            role = room.register_player(player_id, name=player_name)
            room.connections[websocket] = player_id
            # Only the host may retune an existing room's bot difficulty.
            if player_id == room.host_id and room.bot and ai_difficulty:
                room.ai_difficulty = ai_difficulty.lower()
                room.bot.difficulty = room.ai_difficulty
                room.player_names["bot_stonebot"] = f"StoneBot ({room.ai_difficulty.capitalize()})"
            
        sync_payload = room.get_state_payload()
        sync_payload["your_role"] = role
        sync_payload["your_player_id"] = player_id
        await websocket.send_text(json.dumps(sync_payload))

        await room.broadcast(room.get_state_payload())
        await room.trigger_ai_turn_if_needed()
        return room, role

    async def disconnect_client(self, websocket: WebSocket, room: Room):
        async with room.lock:
            room.connections.pop(websocket, None)
            await room.broadcast(room.get_state_payload())

    async def handle_message(self, websocket: WebSocket, room: Room, player_id: str, raw_text: str):
        try:
            data = json.loads(raw_text)
        except Exception:
            await websocket.send_text(json.dumps({"type": "error", "message": "Invalid JSON format"}))
            return

        action = data.get("action")
        async with room.lock:
            role = room.players.get(player_id, 'observer')
            # Play-both-sides applies to the host only, never to other occupants.
            if (room.is_solo or room.is_debug) and player_id == room.host_id:
                role = room.game.current_player

            host_only = ("pause_clock", "kick_player", "declare_winner", "set_room_privacy", "manual_score_override")
            if action in host_only and player_id != room.host_id:
                await websocket.send_text(json.dumps({"type": "error", "message": "Only the room host can do that"}))
                return


            if action == "move":
                r = data.get("r")
                c = data.get("c")
                if r is None or c is None:
                    await websocket.send_text(json.dumps({"type": "error", "message": "Missing coordinates"}))
                    return
                try:
                    res = room.game.place_stone(int(r), int(c), role)
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "move", "captured": res["captured"], "by": role}
                    await room.broadcast(state)
                    await room.trigger_ai_turn_if_needed()
                except ValueError as err:
                    await websocket.send_text(json.dumps({"type": "error", "message": str(err)}))

            elif action == "pass":
                try:
                    res = room.game.pass_turn(role)
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "pass", "by": role, "game_over": res["game_over"]}
                    await room.broadcast(state)
                    await room.trigger_ai_turn_if_needed()
                except ValueError as err:
                    await websocket.send_text(json.dumps({"type": "error", "message": str(err)}))

            elif action == "resign":
                try:
                    room.game.resign(role)
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "resign", "by": role}
                    await room.broadcast(state)
                except ValueError as err:
                    await websocket.send_text(json.dumps({"type": "error", "message": str(err)}))

            elif action == "switch_side":
                requested = data.get("color")
                if requested == "both":
                    if player_id != room.host_id:
                        await websocket.send_text(json.dumps({"type": "error", "message": "Only the room host can enable play-both-sides"}))
                        return
                    room.is_debug = True
                    room.is_solo = True
                    for client_ws, pid in list(room.connections.items()):
                        st = room.get_state_payload()
                        st["your_role"] = room.game.current_player
                        await client_ws.send_text(json.dumps(st))
                elif requested in ("B", "W"):
                    if player_id not in room.players:
                        await websocket.send_text(json.dumps({"type": "error", "message": "Only seated players can switch sides"}))
                        return
                    room.is_debug = False
                    new_role = room.register_player(player_id, preferred_color=requested)
                    for client_ws, pid in list(room.connections.items()):
                        client_role = room.players.get(pid, 'observer')
                        st = room.get_state_payload()
                        st["your_role"] = client_role
                        await client_ws.send_text(json.dumps(st))
                else:
                    await websocket.send_text(json.dumps({"type": "error", "message": "Invalid color; expected B, W or both"}))



            elif action == "reset" and role == 'observer':
                await websocket.send_text(json.dumps({"type": "error", "message": "Observers cannot reset the game"}))

            elif action == "reset":
                new_bs = data.get("board_size", room.game.board_size)
                new_komi = data.get("komi", room.game.komi)
                new_handicap = data.get("handicap", room.game.handicap)
                new_tc = data.get("time_control", room.game.time_control)
                new_mt = data.get("main_time_sec", room.game.main_time_sec)
                new_byo_p = data.get("byoyomi_periods", room.game.byoyomi_periods)
                new_byo_t = data.get("byoyomi_time_sec", room.game.byoyomi_time_sec)
                new_fisch = data.get("fischer_increment_sec", room.game.fischer_increment_sec)
                try:
                    room.game.reset(
                        board_size=int(new_bs),
                        komi=float(new_komi),
                        handicap=int(new_handicap),
                        time_control=str(new_tc),
                        main_time_sec=float(new_mt),
                        byoyomi_periods=int(new_byo_p),
                        byoyomi_time_sec=float(new_byo_t),
                        fischer_increment_sec=float(new_fisch)
                    )
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "reset", "by": role}
                    await room.broadcast(state)
                    await room.trigger_ai_turn_if_needed()
                except ValueError as err:
                    await websocket.send_text(json.dumps({"type": "error", "message": str(err)}))

            elif action == "pause_clock":

                if player_id == room.host_id:
                    room.is_paused = not room.is_paused
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "pause_clock", "is_paused": room.is_paused}
                    await room.broadcast(state)

            elif action == "kick_player":
                if player_id == room.host_id:
                    target_pid = data.get("target_player_id")
                    if target_pid == player_id or target_pid == "bot_stonebot":
                        await websocket.send_text(json.dumps({"type": "error", "message": "Cannot kick this player"}))
                        return
                    target_sockets = [ws for ws, pid in room.connections.items() if pid == target_pid]
                    if target_pid not in room.players and not target_sockets:
                        await websocket.send_text(json.dumps({"type": "error", "message": "No such player in this room"}))
                        return
                    room.players.pop(target_pid, None)
                    for client_ws in target_sockets:
                        try:
                            await client_ws.send_text(json.dumps({"type": "kicked", "message": "You have been kicked by the room admin."}))
                        except Exception:
                            pass
                        try:
                            await client_ws.close()
                        except Exception:
                            pass
                        room.connections.pop(client_ws, None)
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "kick_player", "target": target_pid}
                    await room.broadcast(state)

            elif action == "declare_winner":
                if player_id == room.host_id:
                    winner = data.get("winner", "Draw")
                    room.game.game_over = True
                    room.game.winner = winner
                    room.game.win_reason = "adjudication"
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "declare_winner", "winner": winner}
                    await room.broadcast(state)

            elif action == "set_room_privacy":
                if player_id == room.host_id:
                    pwd = data.get("password")
                    room.password = pwd if pwd else None
                    room.is_private = bool(pwd) or data.get("is_private", False)
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "set_room_privacy", "is_private": room.is_private}
                    await room.broadcast(state)

            elif action == "manual_score_override":
                if player_id == room.host_id:
                    try:
                        b_score = float(data.get("b_score", 0.0))
                        w_score = float(data.get("w_score", 0.0))
                        room.game.game_over = True
                        if b_score > w_score:
                            room.game.winner = 'B'
                            room.game.win_reason = f"Adjudicated Score (B: {b_score} pts vs W: {w_score} pts)"
                        elif w_score > b_score:
                            room.game.winner = 'W'
                            room.game.win_reason = f"Adjudicated Score (W: {w_score} pts vs B: {b_score} pts)"
                        else:
                            room.game.winner = 'Draw'
                            room.game.win_reason = f"Adjudicated Tie ({b_score} pts vs {w_score} pts)"
                        state = room.get_state_payload()
                        await room.broadcast(state)
                    except ValueError:
                        pass

            elif action == "set_name":
                new_name = str(data.get("name", "")).strip()
                if new_name:
                    room.player_names[player_id] = new_name
                    state = room.get_state_payload()
                    state["last_action"] = {"action": "set_name", "player_id": player_id, "name": new_name}
                    await room.broadcast(state)

            elif action == "chat":
                msg_text = str(data.get("text", "")).strip()
                if msg_text:
                    display_name = room.player_names.get(player_id) or player_id[:6]
                    chat_item = {
                        "player_id": player_id,
                        "short_id": display_name,
                        "role": role,
                        "text": msg_text,
                        "timestamp": time.strftime("%H:%M:%S")
                    }
                    room.chat_history.append(chat_item)
                    await room.broadcast({
                        "type": "chat",
                        "chat": chat_item
                    })

            elif action == "reaction":
                emoji = str(data.get("emoji", "🔥"))
                r = data.get("r")
                c = data.get("c")
                await room.broadcast({
                    "type": "reaction",
                    "player_id": player_id,
                    "role": role,
                    "emoji": emoji,
                    "r": r,
                    "c": c
                })

            elif action == "sync":
                state = room.get_state_payload()
                state["your_role"] = role
                state["your_player_id"] = player_id
                await websocket.send_text(json.dumps(state))

            else:
                await websocket.send_text(json.dumps({"type": "error", "message": f"Unknown action: {action}"}))

