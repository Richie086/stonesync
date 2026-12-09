"""
StoneSync Tactical AI Agent (StoneBot)
Consumes GoGame state, evaluates legal moves, and returns intelligent move choices.

Candidate filtering (all difficulties) keeps a bot from wrecking its own position:
  * never fills its own true eye (unless that move captures);
  * never plays inside a small, already-settled single-colour empty region
    (own territory or dead enemy territory) unless it captures or saves a group in atari.
When no candidate is left the bot passes, so two bots can reach two consecutive passes.
"""
import copy
import random
from typing import List, Optional, Set, Tuple
from server.go_game import GoGame

Move = Tuple[int, int]

# A single-colour empty region at most this share of the board counts as settled territory.
SETTLED_REGION_FRACTION = 0.2
SETTLED_REGION_MIN = 6
# Master weighs the opponent's best reply by this factor when ranking its candidates.
MASTER_REPLY_WEIGHT = 0.6
MASTER_CANDIDATES = 5


class StoneBot:
    def __init__(self, color: str = 'W', difficulty: str = 'medium', rng: Optional[random.Random] = None):
        self.color = color
        self.difficulty = difficulty.lower()
        self.rng = rng or random.Random()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _other(color: str) -> str:
        return 'W' if color == 'B' else 'B'

    @staticmethod
    def is_own_eye(game: GoGame, r: int, c: int, color: str) -> bool:
        """True eye: every orthogonal neighbour is `color`, and the diagonals are
        friendly (at most one non-friendly diagonal in the interior, none at the edge)."""
        if game.grid[r][c] is not None:
            return False
        for nr, nc in game._get_neighbors(r, c):
            if game.grid[nr][nc] != color:
                return False
        size = game.board_size
        bad = 0
        off_board = 0
        for dr in (-1, 1):
            for dc in (-1, 1):
                rr, cc = r + dr, c + dc
                if not (0 <= rr < size and 0 <= cc < size):
                    off_board += 1
                elif game.grid[rr][cc] != color:
                    bad += 1
        return bad == 0 if off_board else bad <= 1

    @staticmethod
    def _empty_region(game: GoGame, r: int, c: int) -> Tuple[Set[Move], Set[str]]:
        region: Set[Move] = {(r, c)}
        colors: Set[str] = set()
        stack = [(r, c)]
        while stack:
            cr, cc = stack.pop()
            for nr, nc in game._get_neighbors(cr, cc):
                val = game.grid[nr][nc]
                if val is None:
                    if (nr, nc) not in region:
                        region.add((nr, nc))
                        stack.append((nr, nc))
                else:
                    colors.add(val)
        return region, colors

    def _settled_points(self, game: GoGame) -> Set[Move]:
        """All empty points in a small empty region bordered by exactly one colour."""
        limit = max(SETTLED_REGION_MIN, int(game.board_size * game.board_size * SETTLED_REGION_FRACTION))
        settled: Set[Move] = set()
        seen: Set[Move] = set()
        for r in range(game.board_size):
            for c in range(game.board_size):
                if game.grid[r][c] is None and (r, c) not in seen:
                    region, colors = self._empty_region(game, r, c)
                    seen |= region
                    if len(colors) == 1 and len(region) <= limit:
                        settled |= region
        return settled

    def _captures(self, game: GoGame, r: int, c: int, color: str) -> int:
        opponent = self._other(color)
        temp_grid = [row[:] for row in game.grid]
        temp_grid[r][c] = color
        captured: Set[Move] = set()
        for nr, nc in game._get_neighbors(r, c):
            if temp_grid[nr][nc] == opponent and (nr, nc) not in captured:
                group, libs = game._get_group_and_liberties(temp_grid, nr, nc)
                if len(libs) == 0:
                    captured |= group
        return len(captured)

    def _saves_group_in_atari(self, game: GoGame, r: int, c: int, color: str) -> bool:
        for nr, nc in game._get_neighbors(r, c):
            if game.grid[nr][nc] == color:
                _, libs = game._get_group_and_liberties(game.grid, nr, nc)
                if len(libs) == 1:
                    return True
        return False

    def score_moves(self, game: GoGame, color: str, allow_settled: bool = False) -> List[Tuple[float, Move]]:
        """Heuristic score for every candidate move of `color` (no noise). Empty list = pass.
        `allow_settled` lets moves inside settled territory through (used when passing would lose)."""
        legal = game.get_legal_moves(color)
        if not legal:
            return []
        settled = set() if allow_settled else self._settled_points(game)
        size = game.board_size
        mid = (size - 1) / 2
        scored: List[Tuple[float, Move]] = []

        for r, c in legal:
            captured = self._captures(game, r, c, color)
            saves = self._saves_group_in_atari(game, r, c, color)

            if captured == 0 and not saves:
                if self.is_own_eye(game, r, c, color) or (r, c) in settled:
                    continue

            score = 0.0
            if captured > 0:
                score += 50.0 + captured * 10.0
            if saves:
                score += 30.0

            score += max(0.0, 10 - (abs(r - mid) + abs(c - mid)))
            min_edge = min(r, c, size - 1 - r, size - 1 - c)
            if min_edge in (2, 3):
                score += 8.0
            elif min_edge == 1:
                score += 3.0
            elif min_edge == 0:
                score -= 5.0

            score += 4.0 * sum(1 for nr, nc in game._get_neighbors(r, c) if game.grid[nr][nc] == color)
            scored.append((score, (r, c)))
        return scored

    def _master_rank(self, game: GoGame, scored: List[Tuple[float, Move]]) -> List[Tuple[float, Move]]:
        """Re-rank the top candidates by (my score - weighted best opponent reply)."""
        opponent = self._other(self.color)
        top = sorted(scored, key=lambda x: x[0], reverse=True)[:MASTER_CANDIDATES]
        ranked: List[Tuple[float, Move]] = []
        for score, (r, c) in top:
            sim = copy.deepcopy(game)
            try:
                sim.place_stone(r, c, self.color)
            except ValueError:
                continue
            replies = self.score_moves(sim, opponent) if not sim.game_over else []
            best_reply = max((s for s, _ in replies), default=0.0)
            ranked.append((score - MASTER_REPLY_WEIGHT * best_reply, (r, c)))
        return ranked or top

    def _passing_would_lose(self, game: GoGame) -> bool:
        """True if the opponent has just passed and our passing would end the game with a loss."""
        if game.pass_count < 1:
            return False
        sim = copy.deepcopy(game)
        try:
            sim.pass_turn(self.color)
        except ValueError:
            return False
        return sim.game_over and sim.winner not in (self.color, 'Draw')

    # ------------------------------------------------------------------ API
    def select_move(self, game: GoGame) -> Optional[Move]:
        """Select best move (row, col) for self.color according to self.difficulty.
        Returns None if the bot decides to pass."""
        if game.game_over or game.current_player != self.color:
            return None

        scored = self.score_moves(game, self.color)
        if not scored and self._passing_would_lose(game):
            # The opponent just passed and we are behind: keep playing rather than end the game.
            scored = self.score_moves(game, self.color, allow_settled=True)
        if not scored:
            return None  # nothing worth playing: pass

        if self.difficulty in ('random', 'easy') and self.rng.random() < 0.7:
            return self.rng.choice(scored)[1]

        if self.difficulty == 'master':
            ranked = self._master_rank(game, scored)
            ranked = [(s + self.rng.uniform(-0.25, 0.25), m) for s, m in ranked]
            return max(ranked, key=lambda x: x[0])[1]

        noise = {'easy': 10.0, 'random': 10.0, 'medium': 3.0, 'hard': 0.5}.get(self.difficulty, 3.0)
        noisy = [(s + self.rng.uniform(-noise, noise), m) for s, m in scored]
        noisy.sort(key=lambda x: x[0], reverse=True)

        if self.difficulty == 'easy':
            return self.rng.choice(noisy[:min(5, len(noisy))])[1]
        if self.difficulty == 'medium':
            return self.rng.choice(noisy[:min(3, len(noisy))])[1]
        return noisy[0][1]
