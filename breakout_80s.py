import pygame
import sys
import random

# Initialize Pygame
pygame.init()

# Constants
WIDTH, HEIGHT = 800, 600
PADDLE_WIDTH, PADDLE_HEIGHT = 150, 15
BALL_SIZE = 10
BRICK_WIDTH, BRICK_HEIGHT = 75, 20
BRICK_ROWS, BRICK_COLS = 5, 10
BRICK_GAP = 5
BRICK_TOP_MARGIN = 50
MIN_SPEED_X = 0.5   # prevents the ball getting stuck in a vertical loop

# Colors (80s retro palette)
BLACK   = (0,   0,   0)
WHITE   = (255, 255, 255)
RED     = (255, 0,   0)
GREEN   = (0,   255, 0)
BLUE    = (0,   0,   255)
CYAN    = (0,   255, 255)
YELLOW  = (255, 255, 0)
MAGENTA = (255, 0,   255)

# Screen setup
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption('Breakout 80s')

clock = pygame.time.Clock()
FPS = 60

# Font created once — not inside the game loop
font = pygame.font.SysFont('Arial', 24)


# ── Game objects ──────────────────────────────────────────────────────────────

class Paddle:
    def __init__(self):
        self.width  = PADDLE_WIDTH
        self.height = PADDLE_HEIGHT
        self.x      = (WIDTH - self.width) // 2
        self.y      = HEIGHT - 50
        self.speed  = 8

    def move(self, dx):
        self.x += dx
        self.x = max(0, min(self.x, WIDTH - self.width))

    def draw(self):
        pygame.draw.rect(screen, WHITE, (self.x, self.y, self.width, self.height))


class Ball:
    def __init__(self):
        self.radius  = BALL_SIZE // 2
        self.x       = WIDTH  // 2
        self.y       = HEIGHT // 2
        self.speed_x = random.choice([-3, 3])
        self.speed_y = -3

    def move(self, paddle):
        self.x += self.speed_x
        self.y += self.speed_y

        # Wall collisions (left / right / top)
        if self.x <= self.radius or self.x >= WIDTH - self.radius:
            self.speed_x = -self.speed_x
        if self.y <= self.radius:
            self.speed_y = -self.speed_y

        # Paddle collision — single check, no duplicate
        in_x = paddle.x <= self.x <= paddle.x + paddle.width
        in_y = self.y >= paddle.y - self.radius
        if in_x and in_y and self.speed_y > 0:
            self.speed_y = -self.speed_y
            # Angle based on contact position; clamp to [-3, -MIN, +MIN, +3]
            hit_pos     = (self.x - (paddle.x + paddle.width / 2)) / (paddle.width / 2)
            self.speed_x = hit_pos * 3
            if   self.speed_x >  3:            self.speed_x =  3
            elif self.speed_x <  -3:           self.speed_x = -3
            elif 0 < self.speed_x < MIN_SPEED_X:  self.speed_x =  MIN_SPEED_X
            elif -MIN_SPEED_X < self.speed_x < 0: self.speed_x = -MIN_SPEED_X

    def draw(self):
        pygame.draw.circle(screen, WHITE, (int(self.x), int(self.y)), self.radius)


class Brick:
    def __init__(self, row, col):
        self.x     = col * (BRICK_WIDTH + BRICK_GAP)
        self.y     = BRICK_TOP_MARGIN + row * (BRICK_HEIGHT + BRICK_GAP)
        self.color = [RED, GREEN, BLUE, CYAN, YELLOW][row % 5]

    def draw(self):
        pygame.draw.rect(screen, self.color, (self.x, self.y, BRICK_WIDTH, BRICK_HEIGHT))

    def is_hit(self, ball):
        return (
            self.x              <= ball.x + ball.radius and
            self.x + BRICK_WIDTH >= ball.x - ball.radius and
            self.y               <= ball.y + ball.radius and
            self.y + BRICK_HEIGHT >= ball.y - ball.radius
        )


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_bricks():
    return [Brick(r, c) for r in range(BRICK_ROWS) for c in range(BRICK_COLS)]

def reset_game():
    return Paddle(), Ball(), make_bricks(), False, False, 0, 3


# ── Game state ────────────────────────────────────────────────────────────────

paddle, ball, bricks, game_over, won, score, lives = reset_game()

# ── Main loop ─────────────────────────────────────────────────────────────────

running = True
while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_SPACE and game_over:
                paddle, ball, bricks, game_over, won, score, lives = reset_game()

    if not game_over:
        keys = pygame.key.get_pressed()
        if keys[pygame.K_LEFT]:
            paddle.move(-paddle.speed)
        if keys[pygame.K_RIGHT]:
            paddle.move(paddle.speed)

        ball.move(paddle)

        # Brick collisions
        for brick in bricks[:]:
            if brick.is_hit(ball):
                bricks.remove(brick)
                score += 10
                ball.speed_y = -ball.speed_y
                break

        # Ball out of bounds
        if ball.y > HEIGHT:
            lives -= 1
            if lives <= 0:
                game_over = True
                won       = False
            else:
                ball = Ball()

        # Win condition
        if not bricks:
            game_over = True
            won       = True

    # ── Render ────────────────────────────────────────────────────────────────
    screen.fill(BLACK)

    paddle.draw()
    ball.draw()
    for brick in bricks:
        brick.draw()

    # Score and lives — always visible
    screen.blit(font.render(f'Score: {score}', True, WHITE), (10, 10))
    screen.blit(font.render(f'Lives: {lives}', True, WHITE), (10, 40))

    if game_over:
        if won:
            msg   = f'YOU WIN!  Score: {score}  — SPACE to play again'
            color = GREEN
        else:
            msg   = f'GAME OVER  Score: {score}  — SPACE to restart'
            color = RED
        surf = font.render(msg, True, color)
        screen.blit(surf, (WIDTH // 2 - surf.get_width() // 2, HEIGHT // 2))

    pygame.display.flip()
    clock.tick(FPS)

pygame.quit()
sys.exit()
