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

# Colors (80s retro palette)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
CYAN = (0, 255, 255)
YELLOW = (255, 255, 0)
MAGENTA = (255, 0, 255)

# Screen setup
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption('Breakout 80s')

# Clock for controlling frame rate
clock = pygame.time.Clock()
FPS = 60

# Game objects
class Paddle:
    def __init__(self):
        self.width = PADDLE_WIDTH
        self.height = PADDLE_HEIGHT
        self.x = (WIDTH - self.width) // 2
        self.y = HEIGHT - 50
        self.speed = 8

    def move(self, dx):
        self.x += dx
        # Keep paddle within screen bounds
        if self.x < 0:
            self.x = 0
        if self.x > WIDTH - self.width:
            self.x = WIDTH - self.width

    def draw(self):
        pygame.draw.rect(screen, WHITE, (self.x, self.y, self.width, self.height))

class Ball:
    def __init__(self):
        self.radius = BALL_SIZE // 2
        self.x = WIDTH // 2
        self.y = HEIGHT // 2
        self.speed_x = random.choice([-3, 3])
        self.speed_y = -3

    def move(self):
        self.x += self.speed_x
        self.y += self.speed_y
        # Wall collisions
        if self.x <= self.radius or self.x >= WIDTH - self.radius:
            self.speed_x = -self.speed_x
        if self.y <= self.radius:
            self.speed_y = -self.speed_y
        # Paddle collision
        if self.y >= HEIGHT - 50 - self.radius and self.x >= paddle.x and self.x <= paddle.x + paddle.width:
            # Check if ball hits the paddle
            if self.y >= HEIGHT - 50 - self.radius and self.x >= paddle.x and self.x <= paddle.x + paddle.width:
                # Ball hits paddle, reverse y direction and adjust x speed
                self.speed_y = -self.speed_y
                # Adjust x speed based on where it hits the paddle
                hit_pos = (self.x - (paddle.x + paddle.width / 2)) / (paddle.width / 2)
                self.speed_x = hit_pos * 3
                # Ensure speed_x is within bounds
                if self.speed_x > 3:
                    self.speed_x = 3
                if self.speed_x < -3:
                    self.speed_x = -3

    def draw(self):
        pygame.draw.circle(screen, WHITE, (int(self.x), int(self.y)), self.radius)

class Brick:
    def __init__(self, row, col):
        self.row = row
        self.col = col
        self.x = col * (BRICK_WIDTH + BRICK_GAP)
        self.y = BRICK_TOP_MARGIN + row * (BRICK_HEIGHT + BRICK_GAP)
        self.color = self.get_color(row)

    def get_color(self, row):
        # Use a simple color pattern for retro feel
        colors = [RED, GREEN, BLUE, CYAN, YELLOW]
        return colors[row % len(colors)]

    def draw(self):
        pygame.draw.rect(screen, self.color, (self.x, self.y, BRICK_WIDTH, BRICK_HEIGHT))

    def is_hit(self):
        # Return True if the ball has hit this brick
        return (self.x <= ball.x + ball.radius and self.x + BRICK_WIDTH >= ball.x - ball.radius and 
                self.y <= ball.y + ball.radius and self.y + BRICK_HEIGHT >= ball.y - ball.radius)

# Game initialization
paddle = Paddle()
ball = Ball()
bricks = []

# Create bricks
for row in range(BRICK_ROWS):
    for col in range(BRICK_COLS):
        bricks.append(Brick(row, col))

# Game state
game_over = False
score = 0
lives = 3

# Main game loop
running = True
while running:
    # Event handling
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_SPACE and game_over:
                # Reset game
                game_over = False
                score = 0
                lives = 3
                ball.__init__()
                paddle.__init__()
                bricks = []
                for row in range(BRICK_ROWS):
                    for col in range(BRICK_COLS):
                        bricks.append(Brick(row, col))

    # Update game state
    if not game_over:
        # Move paddle with keys
        keys = pygame.key.get_pressed()
        if keys[pygame.K_LEFT]:
            paddle.move(-paddle.speed)
        if keys[pygame.K_RIGHT]:
            paddle.move(paddle.speed)

        # Move ball
        ball.move()

        # Check for brick collisions
        for brick in bricks[:]:
            if brick.is_hit():
                bricks.remove(brick)
                score += 10
                ball.speed_y = -ball.speed_y
                break

        # Check for game over conditions
        if ball.y > HEIGHT:
            lives -= 1
            if lives <= 0:
                game_over = True
            else:
                # Reset ball position
                ball.x = WIDTH // 2
                ball.y = HEIGHT // 2
                ball.speed_x = random.choice([-3, 3])
                ball.speed_y = -3

        # Check for win condition
        if len(bricks) == 0:
            game_over = True

    # Clear screen
    screen.fill(BLACK)

    # Draw game objects
    paddle.draw()
    ball.draw()
    for brick in bricks:
        brick.draw()

    # Draw UI
    font = pygame.font.SysFont('Arial', 24)
    score_text = font.render(f'Score: {score}', True, WHITE)
    lives_text = font.render(f'Lives: {lives}', True, WHITE)
    if game_over:
        game_over_text = font.render('Game Over! Press SPACE to restart.', True, RED)
        screen.blit(game_over_text, (WIDTH // 2 - 150, HEIGHT // 2))
    else:
        screen.blit(score_text, (10, 10))
        screen.blit(lives_text, (10, 50))

    # Update display
    pygame.display.flip()
    clock.tick(FPS)

# Quit Pygame
pygame.quit()
sys.exit()
