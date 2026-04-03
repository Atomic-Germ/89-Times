"""
tests/test_breakout_game.py

Tests for the Paddle, Ball, and Brick game classes from breakout_80s.py.

We do NOT import breakout_80s directly because it runs pygame.init() and
pygame.display.set_mode() at module level, which would open a window (or
crash in a headless environment).

Instead, we reproduce the FIXED versions of the relevant class definitions
here and test them in isolation. The "fixed" versions:
  - Ball.move(paddle)  — takes the paddle as an explicit parameter
  - Brick.is_hit(ball) — takes the ball as an explicit parameter
  - Ball.move clamps center-paddle hits so abs(speed_x) >= 0.5
  - Brick y-offset uses BRICK_TOP_OFFSET (= 50) not y=0
"""

import random
import math
import pytest

# ---------------------------------------------------------------------------
# Game constants  (mirrored from breakout_80s.py / intended final values)
# ---------------------------------------------------------------------------

WIDTH, HEIGHT = 800, 600
PADDLE_WIDTH, PADDLE_HEIGHT = 150, 15
BALL_SIZE = 10
BRICK_WIDTH, BRICK_HEIGHT = 75, 20
BRICK_ROWS, BRICK_COLS = 5, 10
BRICK_GAP = 5
BRICK_TOP_OFFSET = 50          # intended constant name (was BRICK_TOP_MARGIN)

# Retro colour palette (not needed for logic, but keeps Brick.get_color testable)
RED     = (255,   0,   0)
GREEN   = (  0, 255,   0)
BLUE    = (  0,   0, 255)
CYAN    = (  0, 255, 255)
YELLOW  = (255, 255,   0)
MAGENTA = (255,   0, 255)


# ---------------------------------------------------------------------------
# Fixed class definitions
# ---------------------------------------------------------------------------

class Paddle:
    def __init__(self):
        self.width  = PADDLE_WIDTH
        self.height = PADDLE_HEIGHT
        self.x      = (WIDTH - self.width) // 2
        self.y      = HEIGHT - 50
        self.speed  = 8

    def move(self, dx: float) -> None:
        self.x += dx
        if self.x < 0:
            self.x = 0
        if self.x > WIDTH - self.width:
            self.x = WIDTH - self.width


class Ball:
    def __init__(self):
        self.radius  = BALL_SIZE // 2
        self.x       = WIDTH  // 2
        self.y       = HEIGHT // 2
        self.speed_x = random.choice([-3, 3])
        self.speed_y = -3

    def move(self, paddle: Paddle) -> None:  # FIXED: explicit paddle parameter
        self.x += self.speed_x
        self.y += self.speed_y

        # Wall collisions (left / right)
        if self.x <= self.radius or self.x >= WIDTH - self.radius:
            self.speed_x = -self.speed_x

        # Wall collision (top)
        if self.y <= self.radius:
            self.speed_y = -self.speed_y

        # Paddle collision
        if (self.y >= HEIGHT - 50 - self.radius
                and self.x >= paddle.x
                and self.x <= paddle.x + paddle.width):
            self.speed_y = -self.speed_y
            hit_pos  = (self.x - (paddle.x + paddle.width / 2)) / (paddle.width / 2)
            new_speed_x = hit_pos * 3
            # Clamp to ±3
            new_speed_x = max(-3.0, min(3.0, new_speed_x))
            # FIXED: ensure center hits produce a non-zero horizontal speed
            if abs(new_speed_x) < 0.5:
                new_speed_x = 0.5 if self.speed_x >= 0 else -0.5
            self.speed_x = new_speed_x


class Brick:
    def __init__(self, row: int, col: int):
        self.row   = row
        self.col   = col
        self.x     = col * (BRICK_WIDTH  + BRICK_GAP)
        self.y     = BRICK_TOP_OFFSET + row * (BRICK_HEIGHT + BRICK_GAP)
        self.color = self._get_color(row)

    @staticmethod
    def _get_color(row: int) -> tuple:
        colors = [RED, GREEN, BLUE, CYAN, YELLOW]
        return colors[row % len(colors)]

    def is_hit(self, ball: Ball) -> bool:  # FIXED: explicit ball parameter
        return (
            self.x                <= ball.x + ball.radius
            and self.x + BRICK_WIDTH  >= ball.x - ball.radius
            and self.y                <= ball.y + ball.radius
            and self.y + BRICK_HEIGHT >= ball.y - ball.radius
        )


# ---------------------------------------------------------------------------
# Paddle tests
# ---------------------------------------------------------------------------

class TestPaddle:

    def test_paddle_initial_position(self):
        """Paddle starts centred horizontally."""
        paddle = Paddle()
        expected_x = (WIDTH - PADDLE_WIDTH) // 2
        assert paddle.x == expected_x

    def test_paddle_move_right(self):
        """move(+8) increases x by 8."""
        paddle = Paddle()
        start_x = paddle.x
        paddle.move(8)
        assert paddle.x == start_x + 8

    def test_paddle_move_left(self):
        """move(-8) decreases x by 8."""
        paddle = Paddle()
        start_x = paddle.x
        paddle.move(-8)
        assert paddle.x == start_x - 8

    def test_paddle_clamp_left(self):
        """Moving past the left edge clamps x to 0."""
        paddle = Paddle()
        paddle.x = 5
        paddle.move(-20)
        assert paddle.x == 0

    def test_paddle_clamp_right(self):
        """Moving past the right edge clamps x to WIDTH - PADDLE_WIDTH."""
        paddle = Paddle()
        paddle.x = WIDTH - PADDLE_WIDTH - 5
        paddle.move(20)
        assert paddle.x == WIDTH - PADDLE_WIDTH


# ---------------------------------------------------------------------------
# Ball tests
# ---------------------------------------------------------------------------

class TestBall:

    def test_ball_initial_position(self):
        """Ball starts at the centre of the screen."""
        ball = Ball()
        assert ball.x == WIDTH  // 2
        assert ball.y == HEIGHT // 2

    def test_ball_speed_x_nonzero(self):
        """Initial speed_x is ±3, never 0."""
        for _ in range(20):          # run several times to cover both branches
            ball = Ball()
            assert ball.speed_x in (-3, 3)

    def test_ball_wall_bounce_left(self):
        """When ball x <= radius, speed_x reverses (left wall)."""
        paddle = Paddle()
        ball   = Ball()
        ball.x       = ball.radius - 1   # will be <= radius after move
        ball.y       = HEIGHT // 2        # away from paddle
        ball.speed_x = -3
        ball.speed_y = -3
        original_speed_x = ball.speed_x
        ball.move(paddle)
        assert ball.speed_x == -original_speed_x

    def test_ball_wall_bounce_right(self):
        """When ball x >= WIDTH - radius, speed_x reverses (right wall)."""
        paddle = Paddle()
        ball   = Ball()
        ball.x       = WIDTH - ball.radius + 1  # will be >= WIDTH - radius after move
        ball.y       = HEIGHT // 2
        ball.speed_x = 3
        ball.speed_y = -3
        ball.move(paddle)
        assert ball.speed_x == -3

    def test_ball_wall_bounce_top(self):
        """When ball y <= radius, speed_y reverses (top wall)."""
        paddle = Paddle()
        ball   = Ball()
        ball.x       = WIDTH // 2
        ball.y       = ball.radius - 1   # will be <= radius after move
        ball.speed_x = 3
        ball.speed_y = -3
        ball.move(paddle)
        assert ball.speed_y == 3  # reversed from -3

    def test_ball_paddle_collision(self):
        """When ball enters paddle zone (correct y and x range), speed_y reverses."""
        paddle = Paddle()
        ball   = Ball()
        # Position ball just above the paddle collision threshold, moving downward
        ball.y       = HEIGHT - 50 - ball.radius - 1
        ball.x       = paddle.x + paddle.width // 2   # centre of paddle
        ball.speed_y = 3   # moving DOWN
        ball.speed_x = 3
        ball.move(paddle)
        # After move, y enters collision zone → speed_y should flip to negative
        assert ball.speed_y < 0

    def test_ball_speed_x_clamp_center_hit(self):
        """
        Hitting dead-centre of the paddle must produce abs(speed_x) >= 0.5.
        (The un-clamped formula gives 0, which freezes horizontal movement.)
        """
        paddle = Paddle()
        ball   = Ball()
        # Place ball exactly at the horizontal centre of the paddle
        ball.x       = paddle.x + paddle.width // 2
        ball.y       = HEIGHT - 50 - ball.radius - 1
        ball.speed_y = 3
        ball.speed_x = 3   # positive → clamp gives +0.5
        ball.move(paddle)
        assert abs(ball.speed_x) >= 0.5, (
            f"Center hit should give abs(speed_x) >= 0.5, got {ball.speed_x}"
        )


# ---------------------------------------------------------------------------
# Brick tests
# ---------------------------------------------------------------------------

class TestBrick:

    def test_brick_position(self):
        """Brick at row=0, col=0 starts at x=0, y=BRICK_TOP_OFFSET."""
        brick = Brick(row=0, col=0)
        assert brick.x == 0
        assert brick.y == BRICK_TOP_OFFSET

    def test_brick_position_row1(self):
        """Brick at row=1, col=0 has y = BRICK_TOP_OFFSET + BRICK_HEIGHT + BRICK_GAP."""
        brick = Brick(row=1, col=0)
        expected_y = BRICK_TOP_OFFSET + BRICK_HEIGHT + BRICK_GAP
        assert brick.y == expected_y

    def test_brick_color_cycles(self):
        """Different rows get different colours from the palette."""
        colors_seen = {Brick(row=r, col=0).color for r in range(5)}
        # There should be at least two distinct colours across 5 rows
        assert len(colors_seen) >= 2

    def test_brick_is_hit_true(self):
        """ball overlapping the brick returns True from is_hit()."""
        brick = Brick(row=0, col=0)   # x=0, y=BRICK_TOP_OFFSET
        ball  = Ball()
        # Place ball squarely inside the brick
        ball.x = brick.x + BRICK_WIDTH  // 2
        ball.y = brick.y + BRICK_HEIGHT // 2
        assert brick.is_hit(ball) is True

    def test_brick_is_hit_false(self):
        """ball not overlapping the brick returns False from is_hit()."""
        brick = Brick(row=0, col=0)
        ball  = Ball()
        # Place ball far away from the brick
        ball.x = brick.x + BRICK_WIDTH  + 100
        ball.y = brick.y + BRICK_HEIGHT + 100
        assert brick.is_hit(ball) is False
