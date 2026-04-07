"""
ASCII Robot Coding Animation for RetroTV.

A charming retro robot that types code during generation and fixing phases.
"""

from __future__ import annotations

from textual.reactive import reactive
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Static


# ─────────────────────────────────────────────────────────────────────────────
# Robot Animation Frames
# ─────────────────────────────────────────────────────────────────────────────

# The robot has 4 frames showing different typing poses
ROBOT_FRAMES = [
    # Frame 0: Left hand typing
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ◉   ◉ ║           │  import pygame               │      │
    │       ║   ▽   ║  ◄────    │  class Robot:                │      │
    │       ╚══╦═╦══╝           │      def code(self):         │      │
    │      ┌───╨─╨───┐          │          while True:  █      │      │
    │      │ ◈  ◈  ◈ │          │              self.type()     │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ░░░░░░░  ║         ┌────┤  ████████████    │             │
    │    ╔╝           ╚╗       ╱│    │  ░░░░░░░░░░░░    │             │
    │   ╱    [  ]      ╲──────╱ │    └──────────────────┘             │
    │  │░░░░░░░░░░░░░░░░│      ─┘        ◄ KEYBOARD ►                 │
    │  └────────────────┘                                             │
    │                          ◄◄◄ GENERATING CODE ◄◄◄                │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 1: Right hand typing
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ◉   ◉ ║           │  import pygame               │      │
    │       ║   ▽   ║  ◄────    │  class Robot:                │      │
    │       ╚══╦═╦══╝           │      def code(self):         │      │
    │      ┌───╨─╨───┐          │          while True:         │      │
    │      │ ◈  ◈  ◈ │          │              self.type() █   │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ░░░░░░░  ║              │    ████████████  ├────┐        │
    │    ╔╝           ╚╗             │    ░░░░░░░░░░░░  │    │╲       │
    │   ╱      [  ]    ╲─────────────┤                  │   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│            └──────────────────┘  ─  │       │
    │  └────────────────┘                                             │
    │                          ◄◄◄ GENERATING CODE ◄◄◄                │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 2: Both hands, looking at screen
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ●   ● ║           │  import pygame               │      │
    │       ║   ▽   ║  ◄────    │  class Robot:                │      │
    │       ╚══╦═╦══╝           │      def code(self):         │      │
    │      ┌───╨─╨───┐          │          while True:         │      │
    │      │ ◈  ◈  ◈ │          │              self.type()     │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                    █                           │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ░░░░░░░  ║         ┌────┤  ████████████    ├────┐        │
    │    ╔╝           ╚╗       ╱│    │  ░░░░░░░░░░░░    │    │╲       │
    │   ╱    [  ]      ╲──────╱ │    └──────────────────┘   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│      ─┘                          ─  │       │
    │  └────────────────┘                                             │
    │                          ◄◄◄ GENERATING CODE ◄◄◄                │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 3: Thinking pose (hand on chin)
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ◉   ◉ ║           │  import pygame               │      │
    │    ┌──║   ◡   ║  ◄────    │  class Robot:                │      │
    │    │  ╚══╦═╦══╝           │      def code(self):         │      │
    │    │ ┌───╨─╨───┐          │          while True:   ...   │      │
    │    └─│ ◈  ◈  ◈ │          │              self.type()     │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ░░░░░░░  ║              │    ████████████  ├────┐        │
    │    ╔╝           ╚╗             │    ░░░░░░░░░░░░  │    │╲       │
    │   ╱      [  ]    ╲─────────────┤                  │   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│            └──────────────────┘  ─  │       │
    │  └────────────────┘                                             │
    │                           ◄◄◄ THINKING... ◄◄◄                   │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
]

# Fixing mode frames (robot with wrench/debugging)
ROBOT_FIX_FRAMES = [
    # Frame 0: Examining error
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ◉   ◉ ║           │  ERROR: NameError            │      │
    │       ║   △   ║  ◄──!     │  Traceback:                  │      │
    │       ╚══╦═╦══╝           │    line 42: undefined var    │      │
    │      ┌───╨─╨───┐          │  ─────────────────────────   │      │
    │      │ ◈  ◈  ◈ │          │  Analyzing... █              │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ▓▓▓▓▓▓▓  ║         ┌────┤  ████████████    │             │
    │    ╔╝   ⚠ ⚠     ╚╗       ╱│    │  ░░░░░░░░░░░░    │             │
    │   ╱    [🔧]      ╲──────╱ │    └──────────────────┘             │
    │  │░░░░░░░░░░░░░░░░│      ─┘        ◄ KEYBOARD ►                 │
    │  └────────────────┘                                             │
    │                          ◄◄◄ DEBUGGING CODE ◄◄◄                 │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 1: Applying fix
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ●   ● ║           │  <<<SEARCH>>>                │      │
    │       ║   ▽   ║  ◄────    │    broken_code()             │      │
    │       ╚══╦═╦══╝           │  <<<REPLACE>>>               │      │
    │      ┌───╨─╨───┐          │    fixed_code()    █         │      │
    │      │ ◈  ◈  ◈ │          │  <<<END>>>                   │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ░░░░░░░  ║         ┌────┤  ████████████    ├────┐        │
    │    ╔╝   ✓ ✓     ╚╗       ╱│    │  ░░░░░░░░░░░░    │    │╲       │
    │   ╱    [🔧]      ╲──────╱ │    └──────────────────┘   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│      ─┘                          ─  │       │
    │  └────────────────┘                                             │
    │                          ◄◄◄ APPLYING FIX ◄◄◄                   │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 2: Testing fix
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗           ┌──────────────────────────────┐      │
    │       ║ ◉   ◉ ║           │  > Testing patch...          │      │
    │       ║   ◡   ║  ◄────    │  > Running game...           │      │
    │       ╚══╦═╦══╝           │  > Checking for crashes...   │      │
    │      ┌───╨─╨───┐          │  ─────────────────────────   │      │
    │      │ ◈  ◈  ◈ │          │  Status: TESTING █           │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ▒▒▒▒▒▒▒  ║              │    ████████████  ├────┐        │
    │    ╔╝   ◈ ◈     ╚╗             │    ░░░░░░░░░░░░  │    │╲       │
    │   ╱    [  ]      ╲─────────────┤                  │   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│            └──────────────────┘  ─  │       │
    │  └────────────────┘                                             │
    │                          ◄◄◄ VERIFYING FIX ◄◄◄                  │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
    # Frame 3: Scratching head
    r"""
    ┌─────────────────────────────────────────────────────────────────┐
    │                                                                 │
    │       ╔═══════╗ ?         ┌──────────────────────────────┐      │
    │       ║ ◎   ◎ ║ ?         │  ERROR: Still failing        │      │
    │   ╭───║   ~   ║  ◄──??    │  Hmm, let me try another     │      │
    │   │   ╚══╦═╦══╝           │  approach... █               │      │
    │   │  ┌───╨─╨───┐          │  ─────────────────────────   │      │
    │   └──│ ◈  ◈  ◈ │          │  Attempt: 2 / 3              │      │
    │      │ RETRO-1 │          └──────────────────────────────┘      │
    │      └────┬────┘                                                │
    │     ╔═════╧═════╗              ┌──────────────────┐             │
    │     ║  ▓▓▓▓▓▓▓  ║              │    ████████████  ├────┐        │
    │    ╔╝   ⚠ ⚠     ╚╗             │    ░░░░░░░░░░░░  │    │╲       │
    │   ╱    [🔧]      ╲─────────────┤                  │   ╱ │       │
    │  │░░░░░░░░░░░░░░░░│            └──────────────────┘  ─  │       │
    │  └────────────────┘                                             │
    │                          ◄◄◄ RETRYING FIX ◄◄◄                   │
    │                                                                 │
    └─────────────────────────────────────────────────────────────────┘
""",
]

# Compact robot for smaller displays
ROBOT_COMPACT_FRAMES = [
    r"""
      ╔═══════╗        ┌────────────────┐
      ║ ◉   ◉ ║  ◄──   │ while True:  █ │
      ║   ▽   ║        │   code()       │
      ╚══╦═╦══╝        └────────────────┘
     ╔═══╧─╧═══╗     ┌─────────────────┐
    ╱  ░░░░░░░  ╲───╱│   ██████████    │
    │ ░░░░░░░░░░ │   │   ░░░░░░░░░░    │
    └────────────┘   └─────────────────┘
         ◄◄◄ GENERATING CODE ◄◄◄
""",
    r"""
      ╔═══════╗        ┌────────────────┐
      ║ ●   ● ║  ◄──   │ while True:    │
      ║   ▽   ║        │   code()     █ │
      ╚══╦═╦══╝        └────────────────┘
     ╔═══╧─╧═══╗     ┌─────────────────┐
    ╱  ░░░░░░░  ╲────│   ██████████    │╲
    │ ░░░░░░░░░░ │   │   ░░░░░░░░░░    │ │
    └────────────┘   └─────────────────┘─┘
         ◄◄◄ GENERATING CODE ◄◄◄
""",
    r"""
      ╔═══════╗        ┌────────────────┐
      ║ ◉   ◉ ║  ◄──   │ while True:    │
      ║   ◡   ║        │   code()       │
      ╚══╦═╦══╝        └────────────────┘
     ╔═══╧─╧═══╗     ┌─────────────────┐
    ╱  ░░░░░░░  ╲───╱│   ██████████    │╲
    │ ░░░░░░░░░░ │  ╱│   ░░░░░░░░░░    │ │
    └────────────┘ ─ └─────────────────┘─┘
         ◄◄◄ GENERATING CODE ◄◄◄
""",
    r"""
      ╔═══════╗ ?      ┌────────────────┐
   ╭──║ ◎   ◎ ║  ◄──   │ while True:    │
   │  ║   ~   ║        │   ...    █     │
   │  ╚══╦═╦══╝        └────────────────┘
   │ ╔═══╧─╧═══╗     ┌─────────────────┐
   └╱  ░░░░░░░  ╲────│   ██████████    │╲
    │ ░░░░░░░░░░ │   │   ░░░░░░░░░░    │ │
    └────────────┘   └─────────────────┘─┘
          ◄◄◄ THINKING... ◄◄◄
""",
]

# Mini robot for status bar area
ROBOT_MINI = [
    " [◉_◉] ",
    " [●_●] ",
    " [◉_◉]⌨",
    " [◎_◎]?",
]


class RobotAnimation(Static):
    """
    Animated ASCII robot widget for RetroTV.

    Displays a coding robot that cycles through animation frames.
    Can be shown during code generation and fix phases.
    """

    # Reactive property for current frame index
    frame_index: reactive[int] = reactive(0)
    is_fixing: reactive[bool] = reactive(False)
    is_visible: reactive[bool] = reactive(False)
    use_compact: reactive[bool] = reactive(False)

    def __init__(
        self,
        *,
        compact: bool = False,
        interval: float = 0.4,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._interval = interval
        self._timer: Timer | None = None
        self.use_compact = compact

    def on_mount(self) -> None:
        """Start the animation timer when mounted."""
        self._timer = self.set_interval(self._interval, self._advance_frame)
        self._timer.pause()  # Start paused
        self.display = False

    def _advance_frame(self) -> None:
        """Move to the next animation frame."""
        frames = self._get_frames()
        self.frame_index = (self.frame_index + 1) % len(frames)

    def _get_frames(self) -> list[str]:
        """Get the appropriate frame set based on current mode."""
        if self.use_compact:
            return ROBOT_COMPACT_FRAMES
        return ROBOT_FIX_FRAMES if self.is_fixing else ROBOT_FRAMES

    def watch_frame_index(self, new_index: int) -> None:
        """Update the display when the frame changes."""
        frames = self._get_frames()
        if 0 <= new_index < len(frames):
            self.update(frames[new_index])

    def watch_is_fixing(self, fixing: bool) -> None:
        """Switch frame sets when mode changes."""
        self.frame_index = 0
        frames = self._get_frames()
        self.update(frames[0])

    def watch_is_visible(self, visible: bool) -> None:
        """Control visibility and timer."""
        self.display = visible
        if self._timer:
            if visible:
                self._timer.resume()
            else:
                self._timer.pause()

    def start_coding(self) -> None:
        """Start the animation in coding/generation mode."""
        self.is_fixing = False
        self.frame_index = 0
        self.is_visible = True

    def start_fixing(self) -> None:
        """Start the animation in fixing/debugging mode."""
        self.is_fixing = True
        self.frame_index = 0
        self.is_visible = True

    def stop(self) -> None:
        """Stop and hide the animation."""
        self.is_visible = False
        self.frame_index = 0


class MiniRobotAnimation(Static):
    """
    Tiny animated robot for inline use (e.g., in status bar).
    """

    frame_index: reactive[int] = reactive(0)
    is_visible: reactive[bool] = reactive(False)

    def __init__(
        self,
        *,
        interval: float = 0.3,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._interval = interval
        self._timer: Timer | None = None

    def on_mount(self) -> None:
        self._timer = self.set_interval(self._interval, self._advance)
        self._timer.pause()
        self.display = False

    def _advance(self) -> None:
        self.frame_index = (self.frame_index + 1) % len(ROBOT_MINI)

    def watch_frame_index(self, idx: int) -> None:
        if 0 <= idx < len(ROBOT_MINI):
            self.update(ROBOT_MINI[idx])

    def watch_is_visible(self, visible: bool) -> None:
        self.display = visible
        if self._timer:
            if visible:
                self._timer.resume()
            else:
                self._timer.pause()

    def start(self) -> None:
        self.is_visible = True

    def stop(self) -> None:
        self.is_visible = False
        self.frame_index = 0


# ─────────────────────────────────────────────────────────────────────────────
# Progress bar with robot character
# ─────────────────────────────────────────────────────────────────────────────

class RobotProgressBar(Static):
    """
    An ASCII progress indicator with a robot walking across.
    """

    progress: reactive[float] = reactive(0.0)  # 0.0 to 1.0
    is_visible: reactive[bool] = reactive(False)

    WIDTH = 40

    def __init__(
        self,
        *,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._frame = 0
        self._timer: Timer | None = None

    def on_mount(self) -> None:
        self._timer = self.set_interval(0.15, self._tick)
        self._timer.pause()
        self.display = False

    def _tick(self) -> None:
        self._frame = (self._frame + 1) % 4
        self._render_bar()

    def _render_bar(self) -> None:
        robots = ["[◉_◉]>", "[●_●]>", "[◉_◉]»", "[●_●]»"]
        robot = robots[self._frame]

        pos = int(self.progress * (self.WIDTH - len(robot)))
        pos = max(0, min(pos, self.WIDTH - len(robot)))

        filled = "█" * pos
        empty = "░" * (self.WIDTH - pos - len(robot))

        bar = f"│{filled}{robot}{empty}│"
        self.update(bar)

    def watch_progress(self, value: float) -> None:
        self._render_bar()

    def watch_is_visible(self, visible: bool) -> None:
        self.display = visible
        if self._timer:
            if visible:
                self._timer.resume()
            else:
                self._timer.pause()

    def start(self) -> None:
        self.progress = 0.0
        self.is_visible = True

    def stop(self) -> None:
        self.is_visible = False
        self.progress = 0.0
