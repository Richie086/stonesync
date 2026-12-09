# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com) format.

## [Unreleased]

### Changed
- StoneBot never fills its own true eye or plays into small settled single-colour territory (unless it captures or saves a group in atari), and passes when no useful move is left, so two bots now finish a game by two consecutive passes (a 9x9 game takes roughly 60-110 moves).
- `master` difficulty is now distinct from `hard`: it re-ranks its top candidates by the opponent's best reply (1-ply lookahead).
- `StoneBot` accepts an optional `rng` for deterministic tests.
- A bot no longer ends the game by passing when the opponent just passed and it would lose on the current score; it keeps playing instead.
- The move cap (`GoGame.enforce_move_limit`) is not yet called by the server; the AI-vs-AI room (#37) wires it in.

### Added
- `GoGame.enforce_move_limit()` ends and scores a game that runs past 3x board points of moves, so bot-vs-bot games always terminate.

### Fixed
- `switch_side` and `kick_player` no longer crash the player's WebSocket (`room.clients` -> `room.connections`).
- `reset` now broadcasts the new game state to every client; observers can no longer reset.
- Kicking now closes the kicked player's connection; the host cannot kick themselves or the bot.
- Kicking an unknown player returns an error instead of broadcasting; the kicked socket is closed even if the notice fails to send.
- Invalid `switch_side` colors return an error instead of being ignored.

### Security
- Observers can no longer take a seat mid-game via `switch_side`; previously an observer asking for a colour demoted the real player and left two people holding the same colour.
- Only the host can change an existing room's bot difficulty; any joiner could before.
- A later joiner's `mode=solo|debug|ai` URL parameter can no longer change an existing room. Previously `?mode=debug` on a room in progress let anyone move for both colours and use every host-only action. Mode is now fixed at room creation, play-both-sides applies to the host only, and `is_debug` no longer grants host powers.
- A client-supplied `is_solo` / `is_debug` flag in a message no longer lets a player move for the opponent.
- Only the room host can enable play-both-sides; host-only actions (pause, kick, declare winner, privacy, score override) now return an explicit error to non-hosts.
