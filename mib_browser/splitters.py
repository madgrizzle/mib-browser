"""Mouse-draggable split handles for resizing adjacent panels."""

from __future__ import annotations

from typing import Optional

from rich.console import RenderableType
from rich.text import Text
from textual import events
from textual.geometry import Size
from textual.message import Message
from textual.widget import Widget


class VerticalSplitHandle(Widget):
    """1-cell-wide handle: drag left/right to resize a target pane's width.

    ``target`` is a CSS selector for the panel to the left of this handle
    (its width is adjusted). The sibling to the right should use ``width: 1fr``
    so it absorbs the remainder.
    """

    DEFAULT_CSS = """
    VerticalSplitHandle {
        width: 1;
        height: 1fr;
        background: #21262d;
        color: #6e7681;
        min-width: 1;
        max-width: 1;
    }
    VerticalSplitHandle:hover {
        background: #58a6ff;
        color: #ffffff;
    }
    VerticalSplitHandle.-dragging {
        background: #1f6feb;
        color: #ffffff;
    }
    """

    class Resized(Message):
        """Posted after a drag updates the target width."""

        def __init__(self, target_id: str, width: int) -> None:
            self.target_id = target_id
            self.width = width
            super().__init__()

    def __init__(
        self,
        target: str,
        *,
        min_size: int = 20,
        max_size: Optional[int] = None,
        reserve: int = 24,
        id: Optional[str] = None,
        classes: Optional[str] = None,
    ) -> None:
        super().__init__(id=id, classes=classes)
        self._target = target
        self._min_size = min_size
        self._max_size = max_size
        self._reserve = reserve  # minimum space left for the other pane + handle
        self._dragging = False
        self._start_screen_x = 0
        self._start_width = 0

    def render(self) -> RenderableType:
        # Full-height bar of box-drawing glyphs so the grip is obvious.
        height = max(1, self.size.height)
        glyph = "┃" if self._dragging or self.mouse_hover else "│"
        return Text("\n".join(glyph for _ in range(height)), style="bold")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        try:
            target = self.app.query_one(self._target)
        except Exception:
            return
        self._dragging = True
        self._start_screen_x = event.screen_x
        self._start_width = target.outer_size.width
        self.add_class("-dragging")
        self.capture_mouse()
        self.refresh()
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self.remove_class("-dragging")
        self.release_mouse()
        self.refresh()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        try:
            target = self.app.query_one(self._target)
        except Exception:
            return
        delta = event.screen_x - self._start_screen_x
        parent = target.parent
        parent_width = parent.size.width if parent is not None else self.app.size.width
        upper = self._max_size
        if upper is None:
            upper = max(self._min_size, parent_width - self._reserve)
        new_width = int(self._start_width + delta)
        new_width = max(self._min_size, min(upper, new_width))
        target.styles.width = new_width
        self.post_message(self.Resized(self._target.lstrip("#"), new_width))
        event.stop()

    def on_mouse_release(self, event: events.MouseRelease) -> None:
        if self._dragging:
            self._dragging = False
            self.remove_class("-dragging")
            self.refresh()


class HorizontalSplitHandle(Widget):
    """1-cell-tall handle: drag up/down to resize a target pane's height.

    ``target`` is a CSS selector for the panel whose height is adjusted.
    Use ``grow_up=True`` when the target sits *above* the handle (dragging
    the handle down grows the target). Use ``grow_up=False`` (default) when
    the target sits *below* the handle (dragging down grows the target).
    """

    DEFAULT_CSS = """
    HorizontalSplitHandle {
        height: 1;
        width: 1fr;
        background: #21262d;
        color: #6e7681;
        min-height: 1;
        max-height: 1;
        content-align: center middle;
    }
    HorizontalSplitHandle:hover {
        background: #58a6ff;
        color: #ffffff;
    }
    HorizontalSplitHandle.-dragging {
        background: #1f6feb;
        color: #ffffff;
    }
    """

    class Resized(Message):
        """Posted after a drag updates the target height."""

        def __init__(self, target_id: str, height: int) -> None:
            self.target_id = target_id
            self.height = height
            super().__init__()

    def __init__(
        self,
        target: str,
        *,
        min_size: int = 4,
        max_size: Optional[int] = None,
        reserve: int = 10,
        grow_direction: str = "down",
        id: Optional[str] = None,
        classes: Optional[str] = None,
    ) -> None:
        super().__init__(id=id, classes=classes)
        self._target = target
        self._min_size = min_size
        self._max_size = max_size
        self._reserve = reserve
        # "down": target is below handle — mouse down increases height
        # "up":   target is above handle — mouse down increases height
        self._grow_direction = grow_direction
        self._dragging = False
        self._start_screen_y = 0
        self._start_height = 0

    def render(self) -> RenderableType:
        width = max(1, self.size.width)
        glyph = "═" if self._dragging or self.mouse_hover else "─"
        # Center a grip marker
        if width >= 11:
            bar = glyph * ((width - 5) // 2) + " ═══ " + glyph * ((width - 5) // 2)
            bar = bar[:width].ljust(width, glyph)
        else:
            bar = glyph * width
        return Text(bar, style="bold")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        try:
            target = self.app.query_one(self._target)
        except Exception:
            return
        self._dragging = True
        self._start_screen_y = event.screen_y
        self._start_height = target.outer_size.height
        self.add_class("-dragging")
        self.capture_mouse()
        self.refresh()
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self.remove_class("-dragging")
        self.release_mouse()
        self.refresh()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        try:
            target = self.app.query_one(self._target)
        except Exception:
            return
        delta = event.screen_y - self._start_screen_y
        if self._grow_direction == "up":
            # Target is above the handle: drag down grows the target
            # (handle follows the mouse downward).
            new_height = int(self._start_height + delta)
        else:
            # Target is below the handle: drag up grows the target,
            # drag down shrinks it so the handle tracks the pointer.
            new_height = int(self._start_height - delta)

        parent = target.parent
        parent_height = (
            parent.size.height if parent is not None else self.app.size.height
        )
        upper = self._max_size
        if upper is None:
            upper = max(self._min_size, parent_height - self._reserve)
        new_height = max(self._min_size, min(upper, new_height))
        target.styles.height = new_height
        self.post_message(self.Resized(self._target.lstrip("#"), new_height))
        event.stop()

    def on_mouse_release(self, event: events.MouseRelease) -> None:
        if self._dragging:
            self._dragging = False
            self.remove_class("-dragging")
            self.refresh()

    def get_content_width(self, container: Size, viewport: Size) -> int:
        return container.width

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        return 1
