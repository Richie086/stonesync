"""Bot engine tests (issue #36): eye awareness, passing, termination, master level."""
import random

from server.go_game import GoGame
from server.agents.bot import StoneBot


def board(game, rows):
    """Fill game.grid from strings: 'B', 'W', '.'; bottom-pad with empties."""
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            game.grid[r][c] = None if ch == '.' else ch


def play_game(black, white, size=9, seed=0, max_plies=None):
    game = GoGame(board_size=size)
    bots = {'B': black, 'W': white}
    plies = 0
    while not game.game_over:
        bot = bots[game.current_player]
        mv = bot.select_move(game)
        if mv is None:
            game.pass_turn(bot.color)
        else:
            game.place_stone(mv[0], mv[1], bot.color)
        plies += 1
        game.enforce_move_limit()
        assert plies < 4 * size * size * 4, "game did not terminate"
    return game, plies


def test_is_own_eye_corner_interior_and_false_eye():
    g = GoGame(board_size=9)
    board(g, [".B.", "BB."])                         # corner point (0,0)
    assert StoneBot.is_own_eye(g, 0, 0, 'B')
    assert not StoneBot.is_own_eye(g, 0, 0, 'W')
    g = GoGame(board_size=9)
    board(g, ["BBB", "B.B", "BBB"])                  # interior eye (1,1)
    assert StoneBot.is_own_eye(g, 1, 1, 'B')
    g = GoGame(board_size=9)
    board(g, [".B.", "B.B", ".B."])                  # false eye: two bad diagonals
    assert not StoneBot.is_own_eye(g, 1, 1, 'B')


def test_bot_does_not_fill_its_own_eye():
    g = GoGame(board_size=9)
    # White eye at (1,1) inside a wall; the rest of the board is wide open.
    board(g, ["WWW", "W.W", "WWW"])
    g.current_player = 'W'
    bot = StoneBot('W', 'hard', rng=random.Random(1))
    for _ in range(20):
        mv = bot.select_move(g)
        assert mv != (1, 1)


def test_bot_prefers_a_capture():
    g = GoGame(board_size=9)
    board(g, ["B.", "WB"])            # B(0,0) has one liberty at (0,1)
    g.current_player = 'W'
    for seed in range(5):
        assert StoneBot('W', 'hard', rng=random.Random(seed)).select_move(g) == (0, 1)


def test_bot_passes_when_only_settled_territory_is_left():
    g = GoGame(board_size=9)
    # Black owns the whole board but for one small enclosed empty region it already controls.
    for r in range(9):
        for c in range(9):
            g.grid[r][c] = 'B'
    for p in [(0, 0), (0, 1), (1, 0)]:
        g.grid[p[0]][p[1]] = None
    g.current_player = 'B'
    assert StoneBot('B', 'hard').select_move(g) is None
    assert StoneBot('B', 'master').select_move(g) is None
    assert StoneBot('B', 'easy', rng=random.Random(3)).select_move(g) is None


def test_opening_on_empty_board_is_not_a_pass():
    g = GoGame(board_size=9)
    for diff in ("easy", "medium", "hard", "master"):
        assert StoneBot('B', diff, rng=random.Random(0)).select_move(g) is not None


def test_move_limit_ends_and_scores_game():
    g = GoGame(board_size=9)
    g.history.extend([()] * (3 * 81 + 1))
    assert g.enforce_move_limit() is True
    assert g.game_over and g.winner in ('B', 'W', 'Draw') and g.final_score
    assert g.enforce_move_limit() is False


def test_bot_vs_bot_9x9_terminates_for_every_difficulty_pair():
    for i, (b, w) in enumerate([("easy", "easy"), ("medium", "medium"), ("hard", "hard"),
                                ("master", "master"), ("hard", "easy")]):
        game, plies = play_game(StoneBot('B', b, rng=random.Random(i)),
                                StoneBot('W', w, rng=random.Random(100 + i)))
        assert game.game_over and game.winner in ('B', 'W', 'Draw')


def test_games_normally_end_by_passes_not_the_move_cap():
    ended_by_cap = 0
    for seed in range(4):
        game, _ = play_game(StoneBot('B', 'hard', rng=random.Random(seed)),
                            StoneBot('W', 'hard', rng=random.Random(50 + seed)))
        ended_by_cap += getattr(game, 'ended_by_move_limit', False)
    assert ended_by_cap <= 1


def test_master_beats_easy_over_seeded_games():
    wins = 0
    n = 6
    for seed in range(n):
        master_black = seed % 2 == 0
        b = StoneBot('B', 'master' if master_black else 'easy', rng=random.Random(seed))
        w = StoneBot('W', 'easy' if master_black else 'master', rng=random.Random(500 + seed))
        game, _ = play_game(b, w)
        if game.winner == ('B' if master_black else 'W'):
            wins += 1
    assert wins >= 4, f"master only won {wins}/{n}"
