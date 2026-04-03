import pygame
import sys
import random

pygame.init()

# Constants
WIDTH, HEIGHT = 480, 480
BLOCK_SIZE = 32
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (200, 0, 0)
GREEN = (0, 200, 0)
BLUE = (0, 0, 255)

# Game settings
BLOCKS = [
    [1,1,1,1,1,1,1,1],
    [1,0,0,0,0,0,0,1],
    [1,0,1,1,1,1,0,1],
    [1,0,1,0,0,0,0,1],
    [1,0,1,0,1,1,0,1],
    [1,0,0,0,0,0,0,1],
    [1,1,1,1,1,1,1,1],
]

ROWS, COLS = len(BLOCKS), len(BLOCKS[0])
PLAYER = 0
BLOCKS_TO_EAT = 5
FONT_SIZE = 48

screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Retro Puckman (8-bit Style)")

clock = pygame.time.Clock()
move_speed = 3
food_cooldown = 0
food_pos = None
score = 0
game_over = False

def draw_block(x, y, color=BLACK):
    rect = pygame.Rect(x*BLOCK_SIZE, y*BLOCK_SIZE, BLOCK_SIZE, BLOCK_SIZE)
    pygame.draw.rect(screen, color, rect)
    pygame.draw.rect(screen, BLACK, rect, 1)

def spawn_food():
    global food_pos, food_cooldown
    if not food_cooldown:
        x = random.randint(1, COLS - 2)
        y = random.randint(1, ROWS - 2)
        food_pos = (x, y)
        food_cooldown = 120  # cooldown in frames (~2 seconds at 60 FPS)
    else:
        food_cooldown -= 1

def draw_food():
    if food_pos:
        x, y = food_pos
        rect = pygame.Rect(x*BLOCK_SIZE, y*BLOCK_SIZE, BLOCK_SIZE, BLOCK_SIZE)
        pygame.draw.rect(screen, RED, rect)
        pygame.draw.rect(screen, BLACK, rect, 1)

def update_player_pos(pos):
    x, y = pos
    if 0 <= x < COLS and 0 <= y < ROWS:
        x = max(0, min(COLS - 1, x))
        y = max(0, min(ROWS - 1, y))
        return x, y
    return pos

def check_collision(player, block_pos):
    px, py = player
    bx, by = block_pos
    return px == bx and py == by

def draw_player(x, y):
    pygame.draw.circle(
        screen,
        BLUE,
        (x*BLOCK_SIZE + BLOCK_SIZE//2, y*BLOCK_SIZE + BLOCK_SIZE//2),
        BLOCK_SIZE//3
    )

def game_over_text(text, size):
    font = pygame.font.SysFont(None, size)
    surf = font.render(text, True, BLACK)
    screen.blit(surf, (WIDTH//2 - surf.get_width()//2, HEIGHT//2 - 30))

def main():
    global PLAYER, food_pos, score, game_over

    player_pos = (1, 1)
    spawn_food()

    while True:
        screen.fill(WHITE)
        
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

            if not game_over:
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_LEFT:
                        player_pos = update_player_pos((player_pos[0] - 1) % COLS, player_pos[1])
                    elif event.key == pygame.K_RIGHT:
                        player_pos = update_player_pos((player_pos[0] + 1) % COLS, player_pos[1])
                    elif event.key == pygame.K_UP:
                        player_pos = update_player_pos(player_pos[0], (player_pos[1] - 1) % ROWS)
                    elif event.key == pygame.K_DOWN:
                        player_pos = update_player_pos(player_pos[0], (player_pos[1] + 1) % ROWS)
                    elif event.key == pygame.K_SPACE and not game_over:
                        # Eat food if on position
                        if player_pos == food_pos:
                            score += 1
                            spawn_food()
                            food_pos = None
                            food_cooldown = 120

        if not game_over:
            x, y = player_pos
            draw_block(x, y)
            draw_food()

            if food_pos:
                px, py = food_pos
                if x == px and y == py:
                    game_over = True

            # Draw player
            draw_player(x, y)

            # Score display
            score_text = f"Score: {score} ({BLOCKS_TO_EAT - score})"
            font = pygame.font.SysFont(None, FONT_SIZE)
            textsurf = font.render(score_text, True, BLACK)
            screen.blit(surf, (10, 10))
            screen.blit(tsurf, (10, 40))

        else:
            game_over_text("GAME OVER", FONT_SIZE)
            if food_pos:
                px, py = food_pos
                rect = pygame.Rect(px*BLOCK_SIZE, py*BLOCK_SIZE, BLOCK_SIZE, BLOCK_SIZE)
                screen.blit(BLACK, rect)
                font = pygame.font.SysFont(None, FONT_SIZE)
                text = f"Food: {score}/{BLOCKS_TO_EAT}"
                surf = font.render(text, True, BLACK)
                screen.blit(surf, (WIDTH//2 - surf.get_width()//2, HEIGHT//2 - 40))

        pygame.display.flip()
        clock.tick(60)

        # Respawn food if cooldown ends
        if food_pos and not food_cooldown:
            spawn_food()

if __name__ == "__main__":
    main()