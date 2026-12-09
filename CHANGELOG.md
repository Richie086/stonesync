# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com) format.

## [Unreleased]

### Changed
- Container image hardened: digest-pinned base, non-root user (uid 10001), only `server/`, `frontend/` and `scripts/gen_sounds.py` copied, dev dependencies left out, a healthcheck, and a `.dockerignore`. Verified running with `--read-only`, `--cap-drop ALL` and `no-new-privileges`.

### Added
- `scripts/smoke_two_clients.py`: a two-client WebSocket smoke test for any running instance (move, refusals, switch_side, reset, kick).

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
