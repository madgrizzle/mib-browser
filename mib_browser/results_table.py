"""Selectable results DataTable with rectangular mouse/keyboard selection."""

from __future__ import annotations

from typing import Iterable, Optional, Tuple

from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Label

COLUMN_HEADERS = ("Name", "OID", "Value")


class ResultsContextMenu(ModalScreen[Optional[str]]):
    """Right-click menu for the results table."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=True),
    ]

    def __init__(self, *, has_rows: bool, selection_summary: str) -> None:
        super().__init__()
        self._has_rows = has_rows
        self._selection_summary = selection_summary

    def compose(self) -> ComposeResult:
        with Vertical(id="results_context_menu"):
            yield Label("Results", id="ctx_title")
            yield Label(
                f"Selection: {self._selection_summary}",
                id="ctx_summary",
            )
            yield Button(
                "Copy selection",
                id="ctx_copy_sel",
                variant="primary",
                disabled=not self._has_rows,
            )
            yield Button(
                "Copy all",
                id="ctx_copy_all",
                disabled=not self._has_rows,
            )
            yield Button(
                "Select all",
                id="ctx_select_all",
                disabled=not self._has_rows,
            )
            yield Button("Cancel", id="ctx_cancel")

    def on_mount(self) -> None:
        if self._has_rows:
            self.query_one("#ctx_copy_sel", Button).focus()
        else:
            self.query_one("#ctx_cancel", Button).focus()

    @on(Button.Pressed, "#ctx_copy_sel")
    def _copy_sel(self) -> None:
        self.dismiss("copy_selection")

    @on(Button.Pressed, "#ctx_copy_all")
    def _copy_all(self) -> None:
        self.dismiss("copy_all")

    @on(Button.Pressed, "#ctx_select_all")
    def _select_all(self) -> None:
        self.dismiss("select_all")

    @on(Button.Pressed, "#ctx_cancel")
    def _cancel_btn(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        # Click outside the menu panel dismisses it.
        if event.button != 1:
            return
        try:
            menu = self.query_one("#results_context_menu")
        except Exception:
            return
        # Ignore presses that land on the menu or its children.
        widget = event.widget
        if widget is not None and (widget is menu or menu in widget.ancestors):
            return
        x, y = int(event.screen_x), int(event.screen_y)
        if not menu.region.contains(x, y):
            self.dismiss(None)
            event.stop()

def cells_to_tsv(cells: Iterable[object]) -> str:
    """Format cells as one TSV line (tabs/newlines sanitized)."""
    parts: list[str] = []
    for cell in cells:
        text = str(cell) if cell is not None else ""
        text = text.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        parts.append(text)
    return "\t".join(parts)


class ResultsTable(DataTable):
    """Results grid with rectangular multi-cell selection for clipboard copy.

    Selection is a rectangle of cells (rows × columns):

    * **Click** a cell — select that cell
    * **Drag** — expand the rectangle
    * **Shift+click** — extend from the anchor cell
    * **Click a column header** — select that whole column
    * **Shift+click header** — extend column range across all rows
    * **Shift+arrows** — extend the selection from the keyboard
    * **Ctrl+A** — select the entire table
    * **Ctrl+C** — copy the selection as TSV
    """

    BINDINGS = [
        Binding("ctrl+c,super+c", "copy_selection", "Copy sel", show=True),
        Binding("ctrl+shift+c", "copy_all", "Copy all", show=True),
        Binding("ctrl+a,super+a", "select_all_cells", "Select all", show=True),
        Binding("escape", "clear_selection", "Clear sel", show=False),
        Binding("y", "copy_selection", "Copy sel", show=False),
        Binding("Y", "copy_all", "Copy all", show=False),
        Binding("shift+up", "extend_up", "Extend up", show=False),
        Binding("shift+down", "extend_down", "Extend down", show=False),
        Binding("shift+left", "extend_left", "Extend left", show=False),
        Binding("shift+right", "extend_right", "Extend right", show=False),
    ]

    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("cursor_type", "cell")
        kwargs.setdefault("zebra_stripes", True)
        super().__init__(*args, **kwargs)
        self._sel_anchor: Optional[Coordinate] = None
        self._sel_end: Optional[Coordinate] = None
        self._dragging = False
        self._dragged = False
        self._extending = False

    # ── selection geometry ──────────────────────────────────────────────

    @property
    def col_count(self) -> int:
        return len(self.ordered_columns)

    def selection_bounds(self) -> Optional[Tuple[int, int, int, int]]:
        """Inclusive (row_min, row_max, col_min, col_max), or None if empty table."""
        if self.row_count == 0 or self.col_count == 0:
            return None
        if self._sel_anchor is None or self._sel_end is None:
            c = self.cursor_coordinate
            if c.row < 0 or c.column < 0:
                return None
            row = max(0, min(c.row, self.row_count - 1))
            col = max(0, min(c.column, self.col_count - 1))
            return row, row, col, col
        r0 = max(0, min(self._sel_anchor.row, self._sel_end.row))
        r1 = min(self.row_count - 1, max(self._sel_anchor.row, self._sel_end.row))
        c0 = max(0, min(self._sel_anchor.column, self._sel_end.column))
        c1 = min(self.col_count - 1, max(self._sel_anchor.column, self._sel_end.column))
        if r1 < r0 or c1 < c0:
            return None
        return r0, r1, c0, c1

    @property
    def selection_cell_count(self) -> int:
        bounds = self.selection_bounds()
        if not bounds:
            return 0
        r0, r1, c0, c1 = bounds
        return (r1 - r0 + 1) * (c1 - c0 + 1)

    def _coord_in_selection(self, cell: Coordinate) -> bool:
        bounds = self.selection_bounds()
        if not bounds or cell.row < 0 or cell.column < 0:
            return False
        r0, r1, c0, c1 = bounds
        return r0 <= cell.row <= r1 and c0 <= cell.column <= c1

    def _set_selection(self, anchor: Coordinate, end: Coordinate) -> None:
        self._sel_anchor = anchor
        self._sel_end = end
        self._refresh_selection()

    def _collapse_selection_to(self, coord: Coordinate) -> None:
        self._sel_anchor = coord
        self._sel_end = coord
        self._refresh_selection()

    def _refresh_selection(self) -> None:
        # Cursor-style cache keys include a bool; clear so multi-cell styles update.
        try:
            self._get_styles_to_render_cell.cache_clear()
        except Exception:
            pass
        self.refresh()

    def clear_cell_selection(self) -> None:
        self._sel_anchor = None
        self._sel_end = None
        self._dragging = False
        self._dragged = False
        self._refresh_selection()

    # ── highlight integration ───────────────────────────────────────────

    def _should_highlight(
        self,
        cursor: Coordinate,
        target_cell: Coordinate,
        type_of_cursor: str,
    ) -> bool:
        if target_cell.row >= 0 and target_cell.column >= 0:
            if self._coord_in_selection(target_cell):
                return True
        return super()._should_highlight(cursor, target_cell, type_of_cursor)

    # ── mouse selection ─────────────────────────────────────────────────

    def _meta_coord(self, event: events.MouseEvent) -> Optional[Coordinate]:
        meta = event.style.meta if event.style is not None else None
        if not meta:
            return None
        if "row" not in meta or "column" not in meta:
            return None
        return Coordinate(int(meta["row"]), int(meta["column"]))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        # Right-click → context menu (Copy selection / Copy all / …)
        if event.button == 3:
            self._open_context_menu(event)
            event.stop()
            return

        if event.button != 1:
            return
        coord = self._meta_coord(event)
        if coord is None:
            return

        # Header click/drag starts column selection (finalized on click/up).
        if coord.row < 0 and coord.column >= 0:
            if self.row_count == 0:
                return
            col = coord.column
            if event.shift and self._sel_anchor is not None:
                anchor_col = self._sel_anchor.column
                self._set_selection(
                    Coordinate(0, anchor_col),
                    Coordinate(self.row_count - 1, col),
                )
            else:
                self._set_selection(
                    Coordinate(0, col),
                    Coordinate(self.row_count - 1, col),
                )
            self.cursor_coordinate = Coordinate(0, col)
            self._dragging = True
            self._dragged = False
            self.capture_mouse()
            event.stop()
            return

        if coord.row < 0 or coord.column < 0:
            return

        if event.shift and self._sel_anchor is not None:
            self._sel_end = coord
            self.cursor_coordinate = coord
            self._refresh_selection()
        else:
            self._set_selection(coord, coord)
            self.cursor_coordinate = coord

        self._dragging = True
        self._dragged = False
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        coord = self._meta_coord(event)
        if coord is None:
            return

        # Dragging across header: treat as column index with full row span.
        if coord.row < 0 and coord.column >= 0 and self.row_count > 0:
            col = coord.column
            anchor_col = (
                self._sel_anchor.column if self._sel_anchor is not None else col
            )
            new_anchor = Coordinate(0, anchor_col)
            new_end = Coordinate(self.row_count - 1, col)
            if (new_anchor, new_end) != (self._sel_anchor, self._sel_end):
                self._sel_anchor = new_anchor
                self._sel_end = new_end
                self._dragged = True
                self.cursor_coordinate = Coordinate(0, col)
                self._refresh_selection()
            event.stop()
            return

        if coord.row < 0 or coord.column < 0:
            return

        if self._sel_end != coord:
            # If the drag began on a header (full-column mode), keep full rows.
            if (
                self._sel_anchor is not None
                and self._sel_end is not None
                and self._sel_anchor.row == 0
                and self._sel_end.row == self.row_count - 1
                and self.row_count > 1
                and self._dragged
                and self._sel_anchor.column == self._sel_end.column
            ):
                # Still free to shrink to cell rect once user hits a body cell.
                pass
            self._sel_end = coord
            if self._sel_anchor is None:
                self._sel_anchor = coord
            self._dragged = True
            self.cursor_coordinate = coord
            self._refresh_selection()
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self.release_mouse()
        event.stop()

    async def _on_click(self, event: events.Click) -> None:
        # Click fires after mouse-up; selection was already set on mouse-down/drag.
        if self._dragged:
            self._dragged = False
            event.stop()
            return

        coord = self._meta_coord(event)
        if coord is None:
            return

        if coord.row < 0 and coord.column >= 0:
            # Header click — select entire column (or extend with Shift).
            if self.row_count == 0:
                event.stop()
                return
            col = coord.column
            if event.shift and self._sel_anchor is not None:
                self._set_selection(
                    Coordinate(0, self._sel_anchor.column),
                    Coordinate(self.row_count - 1, col),
                )
            else:
                self._set_selection(
                    Coordinate(0, col),
                    Coordinate(self.row_count - 1, col),
                )
            self.cursor_coordinate = Coordinate(0, col)
            event.stop()
            return

        if coord.row < 0 or coord.column < 0:
            return

        if event.shift and self._sel_anchor is not None:
            self._sel_end = coord
            self.cursor_coordinate = coord
            self._refresh_selection()
        else:
            self._set_selection(coord, coord)
            self.cursor_coordinate = coord
        event.stop()

    # ── keyboard navigation keeps selection in sync ─────────────────────

    def action_cursor_up(self) -> None:
        super().action_cursor_up()
        if not self._extending:
            self._collapse_selection_to(self.cursor_coordinate)

    def action_cursor_down(self) -> None:
        super().action_cursor_down()
        if not self._extending:
            self._collapse_selection_to(self.cursor_coordinate)

    def action_cursor_left(self) -> None:
        super().action_cursor_left()
        if not self._extending:
            self._collapse_selection_to(self.cursor_coordinate)

    def action_cursor_right(self) -> None:
        super().action_cursor_right()
        if not self._extending:
            self._collapse_selection_to(self.cursor_coordinate)

    def _extend_to_cursor(self) -> None:
        if self._sel_anchor is None:
            self._sel_anchor = self.cursor_coordinate
        self._sel_end = self.cursor_coordinate
        self._refresh_selection()

    def action_extend_up(self) -> None:
        self._extending = True
        try:
            if self._sel_anchor is None:
                self._sel_anchor = self.cursor_coordinate
            super().action_cursor_up()
            self._extend_to_cursor()
        finally:
            self._extending = False

    def action_extend_down(self) -> None:
        self._extending = True
        try:
            if self._sel_anchor is None:
                self._sel_anchor = self.cursor_coordinate
            super().action_cursor_down()
            self._extend_to_cursor()
        finally:
            self._extending = False

    def action_extend_left(self) -> None:
        self._extending = True
        try:
            if self._sel_anchor is None:
                self._sel_anchor = self.cursor_coordinate
            super().action_cursor_left()
            self._extend_to_cursor()
        finally:
            self._extending = False

    def action_extend_right(self) -> None:
        self._extending = True
        try:
            if self._sel_anchor is None:
                self._sel_anchor = self.cursor_coordinate
            super().action_cursor_right()
            self._extend_to_cursor()
        finally:
            self._extending = False

    def action_select_all_cells(self) -> None:
        if self.row_count == 0 or self.col_count == 0:
            return
        self._set_selection(
            Coordinate(0, 0),
            Coordinate(self.row_count - 1, self.col_count - 1),
        )
        self.cursor_coordinate = Coordinate(0, 0)

    def action_clear_selection(self) -> None:
        self.clear_cell_selection()

    # ── clipboard text extraction ───────────────────────────────────────

    def selection_as_tsv(self, *, include_header: bool = False) -> str:
        """Return the selected rectangle as TSV text (data only by default)."""
        bounds = self.selection_bounds()
        if not bounds:
            return ""
        r0, r1, c0, c1 = bounds
        lines: list[str] = []
        if include_header:
            headers = [
                COLUMN_HEADERS[c] if c < len(COLUMN_HEADERS) else f"Col{c}"
                for c in range(c0, c1 + 1)
            ]
            lines.append(cells_to_tsv(headers))
        for r in range(r0, r1 + 1):
            row_cells = [
                self.get_cell_at(Coordinate(r, c)) for c in range(c0, c1 + 1)
            ]
            lines.append(cells_to_tsv(row_cells))
        body = "\n".join(lines)
        if not body:
            return ""
        # Multi-line selections keep a trailing newline; single line does not.
        if r1 > r0:
            return body + "\n"
        return body

    def all_as_tsv(self, *, include_header: bool = False) -> str:
        """Return the full table as TSV (data only by default)."""
        if self.row_count == 0:
            return ""
        lines: list[str] = []
        if include_header:
            lines.append(cells_to_tsv(COLUMN_HEADERS[: self.col_count]))
        for r in range(self.row_count):
            row_cells = [
                self.get_cell_at(Coordinate(r, c)) for c in range(self.col_count)
            ]
            lines.append(cells_to_tsv(row_cells))
        return "\n".join(lines) + ("\n" if self.row_count > 1 else "")

    def selection_summary(self) -> str:
        bounds = self.selection_bounds()
        if not bounds:
            return "nothing"
        r0, r1, c0, c1 = bounds
        rows = r1 - r0 + 1
        cols = c1 - c0 + 1
        col_names = [
            COLUMN_HEADERS[c] if c < len(COLUMN_HEADERS) else str(c)
            for c in range(c0, c1 + 1)
        ]
        return f"{rows}×{cols} ({', '.join(col_names)})"

    # ── context menu ────────────────────────────────────────────────────

    def _open_context_menu(self, event: events.MouseDown) -> None:
        coord = self._meta_coord(event)
        # Right-click on a cell outside the current selection → select that cell.
        if (
            coord is not None
            and coord.row >= 0
            and coord.column >= 0
            and not self._coord_in_selection(coord)
        ):
            self._set_selection(coord, coord)
            self.cursor_coordinate = coord
        elif (
            coord is not None
            and coord.row < 0
            and coord.column >= 0
            and self.row_count > 0
        ):
            # Right-click header → select that column if not already covered.
            col = coord.column
            bounds = self.selection_bounds()
            col_fully_selected = (
                bounds is not None
                and bounds[0] == 0
                and bounds[1] == self.row_count - 1
                and bounds[2] <= col <= bounds[3]
            )
            if not col_fully_selected:
                self._set_selection(
                    Coordinate(0, col),
                    Coordinate(self.row_count - 1, col),
                )
                self.cursor_coordinate = Coordinate(0, col)

        def _done(action: Optional[str]) -> None:
            if action == "copy_selection":
                self.action_copy_selection()
            elif action == "copy_all":
                self.action_copy_all()
            elif action == "select_all":
                self.action_select_all_cells()
                if hasattr(self.app, "set_status"):
                    self.app.set_status("Selected all result cells.")  # type: ignore[attr-defined]

        self.app.push_screen(
            ResultsContextMenu(
                has_rows=self.row_count > 0,
                selection_summary=self.selection_summary(),
            ),
            _done,
        )

    # ── actions that delegate to the app when present ───────────────────

    def action_copy_selection(self) -> None:
        app = self.app
        if hasattr(app, "action_copy_result_selection"):
            app.action_copy_result_selection()  # type: ignore[attr-defined]
            return
        text = self.selection_as_tsv(include_header=False)
        if text:
            from mib_browser.clipboard import copy_text

            copy_text(text)
            try:
                self.app.copy_to_clipboard(text)
            except Exception:
                pass

    def action_copy_all(self) -> None:
        app = self.app
        if hasattr(app, "action_copy_all_results"):
            app.action_copy_all_results()  # type: ignore[attr-defined]
            return
        text = self.all_as_tsv(include_header=False)
        if text:
            from mib_browser.clipboard import copy_text

            copy_text(text)
            try:
                self.app.copy_to_clipboard(text)
            except Exception:
                pass

    def clear(self, columns: bool = False) -> None:
        self.clear_cell_selection()
        return super().clear(columns=columns)
