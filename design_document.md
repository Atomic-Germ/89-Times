# Design Document: RetroTV Game Generator

## Overview

This document outlines the design of a retro-inspired application that leverages the Textual library to create a user interface reminiscent of green-on-black scanlined TV-attached computers from the late 1980s. The app will present a pseudo-command prompt where users can type commands like "run BreakOut" to generate a custom, retro-styled game using Pygame, powered by a local OpenAI-compatible LLM running on a backend server.

## Interface Design (Textual)

### Aesthetic
- **Color Scheme**: Green text on a black background, mimicking the CRT TV aesthetic.
- **Font**: Use a monospaced, low-resolution font (e.g., 'Courier New' or 'Terminal') with a scanline effect.
- **Scanline Effect**: Simulate scanlines by drawing thin horizontal lines across the screen, creating a CRT-like texture.
- **UI Elements**: Minimalist, with only essential components:
  - A command prompt at the bottom (e.g., `> `)
  - A status bar at the top (e.g., `System: Ready`)
  - A small game preview area (optional, for showing generated game concept)

### Layout
- **Top**: Status bar with system information (e.g., `System: Ready | Model: llama.cpp`)
- **Middle**: Main screen with a green text prompt (`> `) where the user types commands.
- **Bottom**: Optional game preview or loading indicator.

### User Interaction
- User types a command such as `run BreakOut`, `create SpaceInvaders`, or `generate a maze game`.
- The command is parsed with extremely loose syntax (e.g., `run`, `start`, `make`, `create`, `generate`, `play`, `new`, etc.)
- The app sends the command to the backend server (running on `http://localhost:8080`) for processing.

## Backend Processing

### Local LLM Server
- Runs on `http://localhost:8080`
- Uses a local LLM such as:
  - `llama.cpp` (with GGUF model)
  - `mlx-lm` (with MLX model)
  - `lemonade` (if available)
- Model selected based on performance, size, and compatibility.

### Prompt Engineering
The backend receives the user's input and processes it with a carefully crafted prompt:

> You are a game designer with expertise in retro 80s-style games. Generate a complete, self-contained Pygame game using only built-in Pygame modules and no external assets. The game must be fun, playable, and obey game theory principles (e.g., balance, player agency, clear objectives).
>
> User request: [user input]
>
> Output format:
> - A complete Python script in Pygame
> - No external assets (no images, sounds, or fonts)
> - Use only Pygame's built-in capabilities
> - Include a clear game loop, input handling, and rendering
> - The game should be playable in a standard Python environment
> - The game should be fun and engaging, with a retro 80s aesthetic (e.g., blocky, simple, pixelated)

### Output
- The LLM generates a complete, valid Pygame script.
- The script is returned as a string in the response.

## Game Generation & Execution

1. User types a command (e.g., `run BreakOut`)
2. The app parses the command and extracts the game name (e.g., `BreakOut`)
3. The app sends the game name to the backend via an HTTP POST request to `http://localhost:8080/generate`
4. The backend generates a Pygame script based on the prompt
5. The app receives the script and executes it in a separate thread or process
6. The game is displayed in a new window with the retro aesthetic

## Technical Implementation

### Textual App Structure
- `main.py`: Entry point for the Textual app
- `ui.py`: Contains UI components (prompt, status bar, etc.)
- `backend_client.py`: Handles HTTP communication with the LLM server

### Textual Features Used
- `Text` widget for the command prompt
- `Label` for status messages
- `Button` (optional) for actions
- `Screen` layout with top, middle, and bottom sections
- Custom CSS for scanline effect

### Scanline Effect Implementation
- Use a custom drawing function to render scanlines:
  ```python
  def draw_scanlines(self, screen):
      for i in range(0, 720, 10):
          pygame.draw.line(screen, (0, 0, 0), (0, i), (1024, i), 1)
  ```
- Apply this in the render loop to create the CRT effect

### Command Parsing
- Use a simple regex or keyword-based parser:
  ```python
  if re.search(r'run|start|create|make|generate|play|new', command):
      game_name = re.search(r'([a-zA-Z]+)', command)
      if game_name:
          return game_name.group(1)
  ```
- If no game name is found, default to `RetroGame`

## Example User Flow
1. User opens the app
2. App displays: `> ` (prompt)
3. User types: `run BreakOut`
4. App sends request to `http://localhost:8080/generate?name=BreakOut`
5. Backend generates a Breakout-style game with Pygame
6. App displays the game in a new window with scanline effect

## Future Enhancements
- Add game saving/loading
- Allow user to modify game parameters (e.g., difficulty)
- Add a game library with pre-defined games
- Support for multiple LLMs (switch based on user preference)
- Add a 'help' command to show available commands

## Dependencies
- Python 3.10+
- Textual (>=0.25)
- Pygame (>=2.5)
- requests (for HTTP)
- Pygments (optional, for syntax highlighting)

## Notes
- The retro aesthetic is not just visual — it's a design philosophy. The interface should feel like a real 80s computer, with limited feedback, simple commands, and a sense of immediacy.
- The game generation must be robust and handle edge cases (e.g., invalid commands, missing models)
- The app should be lightweight and run on low-end hardware

---
*Designed for a retro computing experience with modern AI capabilities.*