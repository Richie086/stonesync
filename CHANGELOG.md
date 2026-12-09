# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com) format.

## [Unreleased]

### Fixed
- `switch_side` and `kick_player` no longer crash the player's WebSocket (`room.clients` -> `room.connections`).
- `reset` now broadcasts the new game state to every client; observers can no longer reset.
- Kicking now closes the kicked player's connection; the host cannot kick themselves or the bot.
- Invalid `switch_side` colors return an error instead of being ignored.

### Security
- A client-supplied `is_solo` / `is_debug` flag in a message no longer lets a player move for the opponent.
- Only the room host can enable play-both-sides; host-only actions (pause, kick, declare winner, privacy, score override) now return an explicit error to non-hosts.
