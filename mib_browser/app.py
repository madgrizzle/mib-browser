"""Textual console GUI for the MIB browser."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    Select,
    Static,
    Tree,
)
from textual.widgets.option_list import Option
from textual.widgets.tree import TreeNode

from mib_browser.clipboard import copy_text as system_copy_text
from mib_browser.host_policy import (
    HostPolicy,
    check_snmp_target,
    is_broad_walk_oid,
    load_host_policy,
)
from mib_browser.mib_store import MibNodeInfo, MibStore
from mib_browser.results_table import ResultsTable
from mib_browser.snmp_client import SnmpClient
from mib_browser.splitters import HorizontalSplitHandle, VerticalSplitHandle

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _detail_markup(node: MibNodeInfo) -> Text:
    """Build rich detail text for a selected MIB node."""
    t = Text()

    def row(key: str, val: str, style_val: str = "bold cyan") -> None:
        t.append(f"{key:14}", style="bold dim")
        t.append(f"{val}\n", style=style_val)

    row("Name", node.name, "bold bright_cyan")
    row("OID", node.oid_str, "bright_green")
    row("Module", node.module)
    row("Type", node.kind)
    if node.syntax:
        row("Syntax", node.syntax)
    if node.max_access:
        row("Max-Access", node.max_access, "yellow")
    if node.status:
        row("Status", node.status)
    if node.units:
        row("Units", node.units)
    if node.reference:
        row("Reference", node.reference)
    row("Children", str(len(node.children)))
    t.append("\n")
    t.append("Description\n", style="bold dim")
    if node.description:
        t.append(node.description + "\n", style="white")
    else:
        t.append("(no description available in loaded MIB sources)\n", style="dim italic")

    if node.is_leafish:
        t.append("\n")
        t.append(
            "Tip: press G to SNMP GET  or  W to WALK this OID against the target.\n",
            style="dim",
        )
    return t


class LoadMibScreen(ModalScreen[Optional[str]]):
    """Modal prompt for a MIB file or directory path."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="load_dialog"):
            yield Label("Load MIB file or directory")
            yield Label(
                "Enter path to an ASN.1 MIB (.mib/.txt) or a folder of MIBs:",
                id="load_help",
            )
            yield Input(
                placeholder="/path/to/MIBs or MODULE.mib",
                id="load_path",
            )
            with Horizontal(id="load_buttons"):
                yield Button("Load", variant="primary", id="load_ok")
                yield Button("Cancel", id="load_cancel")

    def on_mount(self) -> None:
        self.query_one("#load_path", Input).focus()

    @on(Input.Submitted, "#load_path")
    def _submit_input(self) -> None:
        self._accept()

    @on(Button.Pressed, "#load_ok")
    def _ok(self) -> None:
        self._accept()

    @on(Button.Pressed, "#load_cancel")
    def _cancel_btn(self) -> None:
        self.action_cancel()

    def _accept(self) -> None:
        path = self.query_one("#load_path", Input).value.strip()
        self.dismiss(path or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SearchScreen(ModalScreen[Optional[str]]):
    """Search OIDs / names and jump to a hit."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=True),
    ]

    def __init__(self, store: MibStore) -> None:
        super().__init__()
        self._store = store

    def compose(self) -> ComposeResult:
        with Vertical(id="search_dialog"):
            yield Label("Find OID / name / module / description")
            yield Input(placeholder="e.g. sysDescr, 1.3.6.1.2.1.1, IF-MIB", id="search_q")
            yield OptionList(id="search_hits")
            with Horizontal(id="load_buttons"):
                yield Button("Go", variant="primary", id="search_go")
                yield Button("Cancel", id="search_cancel")

    def on_mount(self) -> None:
        self.query_one("#search_q", Input).focus()

    @on(Input.Changed, "#search_q")
    def _on_query(self, event: Input.Changed) -> None:
        self._refresh_hits(event.value)

    def _refresh_hits(self, query: str) -> None:
        hits = self._store.find(query, limit=80)
        options = self.query_one("#search_hits", OptionList)
        options.clear_options()
        for node in hits:
            label = f"{node.oid_str:28} {node.name}  [{node.module}]"
            options.add_option(Option(label, id=node.oid_str))

    @on(OptionList.OptionSelected, "#search_hits")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id:
            self.dismiss(str(event.option_id))

    @on(Input.Submitted, "#search_q")
    def _submit(self) -> None:
        options = self.query_one("#search_hits", OptionList)
        if options.option_count:
            highlighted = options.highlighted
            if highlighted is not None:
                opt = options.get_option_at_index(highlighted)
                if opt and opt.id:
                    self.dismiss(str(opt.id))
                    return
        hits = self._store.find(self.query_one("#search_q", Input).value, limit=1)
        if hits:
            self.dismiss(hits[0].oid_str)

    @on(Button.Pressed, "#search_go")
    def _go(self) -> None:
        self._submit()

    @on(Button.Pressed, "#search_cancel")
    def _cancel_btn(self) -> None:
        self.action_cancel()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmWalkScreen(ModalScreen[bool]):
    """Confirm a potentially heavy SNMP WALK before it runs."""

    BINDINGS = [
        Binding("escape", "no", "Cancel", show=True),
        Binding("enter", "yes", "Confirm", show=True),
        Binding("y", "yes", "Confirm", show=False),
        Binding("n", "no", "Cancel", show=False),
    ]

    def __init__(self, host: str, oid: str, *, broad: bool) -> None:
        super().__init__()
        self._host = host
        self._oid = oid
        self._broad = broad

    def compose(self) -> ComposeResult:
        title = "Confirm broad SNMP WALK" if self._broad else "Confirm SNMP WALK"
        warn = (
            "This OID is a high root (e.g. 1 / 1.3 / 1.3.6). "
            "Walking it can generate many requests and load the agent."
            if self._broad
            else "A WALK may send many SNMP requests to this host."
        )
        with Vertical(id="confirm_walk_dialog"):
            yield Label(title, id="confirm_title")
            yield Label(warn, id="confirm_warn")
            yield Label(f"Host: {self._host}", id="confirm_host")
            yield Label(f"OID:  {self._oid}", id="confirm_oid")
            yield Label(
                "Read-only: GET/WALK only — this app never sends SNMP SET.",
                id="confirm_readonly",
            )
            with Horizontal(id="confirm_buttons"):
                yield Button("Walk", variant="success", id="confirm_yes")
                yield Button("Cancel", id="confirm_no")

    def on_mount(self) -> None:
        self.query_one("#confirm_no", Button).focus()

    @on(Button.Pressed, "#confirm_yes")
    def _yes_btn(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#confirm_no")
    def _no_btn(self) -> None:
        self.dismiss(False)

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class MibBrowserApp(App[None]):
    """ASCII console MIB browser with mouse support."""

    TITLE = "MIB Browser"
    SUB_TITLE = "Read-only · GET/WALK only · no SNMP SET"
    CSS_PATH = "app.tcss"
    BINDINGS = [
        Binding("q", "quit", "Quit", show=True),
        Binding("ctrl+o", "load_mib", "Load MIB", show=True),
        Binding("slash", "search", "Search", show=True),
        Binding("ctrl+f", "search", "Search", show=False),
        Binding("g", "snmp_get", "GET", show=True),
        Binding("w", "snmp_walk", "WALK", show=True),
        Binding("r", "reload_tree", "Reload", show=True),
        Binding("c", "clear_results", "Clear", show=True),
        Binding("ctrl+c,super+c", "copy_result_selection", "Copy sel", show=True),
        Binding("ctrl+shift+c", "copy_all_results", "Copy all", show=True),
        Binding("ctrl+a", "select_all_results", "Select all", show=False),
        Binding("e", "expand_selected", "Expand", show=False),
        Binding("question_mark", "help_overlay", "Help", show=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.store = MibStore()
        self.snmp = SnmpClient()
        self.host_policy: HostPolicy = load_host_policy(PROJECT_ROOT)
        self._selected: Optional[MibNodeInfo] = None
        self._node_index: dict[str, TreeNode] = {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(
            " READ-ONLY — SNMP GET/WALK only · never SET · "
            "public Internet targets blocked · allowlist: mib_browser.conf",
            id="safety_banner",
        )
        with Horizontal(id="main"):
            with Vertical(id="left_pane"):
                yield Static(
                    " OID Tree  (drag ┃ edge to resize)",
                    id="tree_title",
                )
                yield Tree("MIB", id="oid_tree")
            yield VerticalSplitHandle(
                "#left_pane",
                min_size=18,
                reserve=28,
                id="vsplit",
            )
            with Vertical(id="right_pane"):
                yield Static(" Node Details", id="detail_title")
                with VerticalScroll(id="detail_scroll"):
                    yield Static(
                        "Select a node in the OID tree to view details.",
                        id="detail_body",
                    )
        with Vertical(id="query_bar"):
            yield Static(" SNMP Target", id="query_title")
            with Horizontal(id="query_row"):
                yield Input(value="127.0.0.1", placeholder="Host", id="host", classes="host")
                yield Input(value="161", placeholder="Port", id="port")
                yield Input(value="public", placeholder="Community", id="community")
                yield Select(
                    options=[("v2c", 2), ("v1", 1)],
                    value=2,
                    id="version",
                    allow_blank=False,
                )
                yield Input(
                    value="",
                    placeholder="OID (defaults to selection)",
                    id="oid_input",
                )
            with Horizontal(id="query_buttons"):
                yield Button("GET", variant="primary", id="btn_get")
                yield Button("WALK", variant="success", id="btn_walk")
                yield Button("Load MIB…", id="btn_load")
                yield Button("Search…", id="btn_search")
                yield Button("Copy sel", id="btn_copy_sel")
                yield Button("Copy all", id="btn_copy_all")
        yield HorizontalSplitHandle(
            "#results_pane",
            min_size=4,
            reserve=18,
            grow_direction="down",
            id="hsplit",
        )
        with Vertical(id="results_pane"):
            yield Static(
                " Results  (drag to select · right-click Copy · Ctrl+C)",
                id="results_title",
            )
            yield ResultsTable(id="results_table")
        yield Static("Ready.", id="status_line")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#results_table", ResultsTable)
        table.add_column("Name", key="name", width=36)
        table.add_column("OID", key="oid", width=28)
        table.add_column("Value", key="value")
        self.set_status("Loading standard MIBs…")
        self.call_after_refresh(self._bootstrap)

    def _bootstrap(self) -> None:
        # Reload policy in case config appeared after start
        self.host_policy = load_host_policy(PROJECT_ROOT)
        # Local project mibs/ if present
        local_mibs = PROJECT_ROOT / "mibs"
        if local_mibs.is_dir():
            self.store.add_mib_source(local_mibs)
            mib_suffixes = {".mib", ".txt", ".my"}
            for f in sorted(local_mibs.iterdir()):
                if f.is_file() and f.suffix.lower() in mib_suffixes:
                    self.store.load_mib_file(f)

        loaded = self.store.load_default_modules()
        self._populate_tree()
        tree = self.query_one("#oid_tree", Tree)
        tree.root.expand()
        # Expand iso → org → dod → internet → mgmt → mib-2 when present
        self._expand_path("1.3.6.1.2.1")
        n = len(self.store.nodes)
        mods = ", ".join(loaded[:6])
        extra = f" +{len(loaded) - 6} more" if len(loaded) > 6 else ""
        policy_note = self.host_policy.describe()
        status = (
            f"Loaded {n} OID nodes from {len(loaded)} modules ({mods}{extra}). "
            f"Read-only. Allowlist: {policy_note}"
        )
        if self.host_policy.errors:
            status += " · " + "; ".join(self.host_policy.errors)
        self.set_status(status)
        tree.focus()

    def set_status(self, message: str) -> None:
        self.query_one("#status_line", Static).update(message)

    def add_result_row(self, name: str, oid: str, value: str) -> None:
        """Append one SNMP result to the 3-column results table."""
        from textual.coordinate import Coordinate

        table = self._results_table()
        table.add_row(name, oid, value)
        # Keep the latest row visible and select it.
        if table.row_count:
            row = table.row_count - 1
            table.move_cursor(row=row, column=0)
            table._set_selection(Coordinate(row, 0), Coordinate(row, 0))

    def add_result_varbinds(self, var_binds) -> None:
        for vb in var_binds:
            name = self.store.resolve_label(vb.oid)
            self.add_result_row(name, vb.oid, vb.value)

    def _results_table(self) -> ResultsTable:
        return self.query_one("#results_table", ResultsTable)

    def _copy_text(self, text: str, status: str) -> None:
        """Copy text to the system clipboard (with terminal OSC 52 fallback)."""
        if not text:
            self.set_status("Nothing to copy.")
            return
        # Always keep Textual's in-app clipboard + OSC 52 for terminals that honor it.
        try:
            self.copy_to_clipboard(text)
        except Exception:
            pass
        ok, detail = system_copy_text(text)
        if ok:
            self.set_status(f"{status}  [system clipboard via {detail}]")
        else:
            self.set_status(
                f"{status}  [warning: system clipboard failed ({detail}); "
                f"install xclip/xsel or wl-clipboard if paste still fails]"
            )

    def _populate_tree(self) -> None:
        tree = self.query_one("#oid_tree", Tree)
        tree.clear()
        tree.root.set_label("MIB roots")
        self._node_index.clear()
        for root in self.store.roots:
            self._add_tree_node(tree.root, root)
        tree.root.expand()

    def _add_tree_node(self, parent: TreeNode, info: MibNodeInfo) -> TreeNode:
        label = Text()
        label.append(info.name, style="bold")
        label.append(f"  {info.oid_str}", style="dim")
        node = parent.add(label, data=info, allow_expand=bool(info.children))
        self._node_index[info.oid_str] = node
        # Lazy children: add on expand for large trees — but pre-add for simplicity
        # and snappy expand. For very large MIBs we could lazy-load.
        for child in info.children:
            self._add_tree_node(node, child)
        return node

    def _expand_path(self, oid_str: str) -> None:
        parts = oid_str.split(".")
        for i in range(1, len(parts) + 1):
            prefix = ".".join(parts[:i])
            tn = self._node_index.get(prefix)
            if tn is not None:
                tn.expand()

    def _select_oid(self, oid_str: str) -> None:
        tn = self._node_index.get(oid_str)
        if tn is None:
            self.set_status(f"OID not in tree: {oid_str}")
            return
        self._expand_path(oid_str)
        tree = self.query_one("#oid_tree", Tree)
        tree.select_node(tn)
        tree.scroll_to_node(tn)
        self._show_node(tn.data)

    def _show_node(self, info: Optional[MibNodeInfo]) -> None:
        self._selected = info
        body = self.query_one("#detail_body", Static)
        oid_input = self.query_one("#oid_input", Input)
        if info is None:
            body.update("Select a node in the OID tree to view details.")
            return
        body.update(_detail_markup(info))
        # Prefer instance OID for scalars (.0)
        if info.kind == "MibScalar":
            oid_input.value = info.oid_str + ".0"
        else:
            oid_input.value = info.oid_str
        self.set_status(f"{info.module}::{info.name}  ({info.oid_str})")

    @on(Tree.NodeSelected, "#oid_tree")
    def _on_tree_selected(self, event: Tree.NodeSelected) -> None:
        data = event.node.data
        if isinstance(data, MibNodeInfo):
            self._show_node(data)

    @on(Tree.NodeHighlighted, "#oid_tree")
    def _on_tree_highlighted(self, event: Tree.NodeHighlighted) -> None:
        data = event.node.data
        if isinstance(data, MibNodeInfo):
            self._show_node(data)

    def _target_params(self) -> dict:
        host = self.query_one("#host", Input).value.strip() or "127.0.0.1"
        port_s = self.query_one("#port", Input).value.strip() or "161"
        community = self.query_one("#community", Input).value.strip() or "public"
        version = self.query_one("#version", Select).value
        oid = self.query_one("#oid_input", Input).value.strip()
        if not oid and self._selected:
            oid = self._selected.oid_str
            if self._selected.kind == "MibScalar":
                oid = oid + ".0"
        try:
            port = int(port_s)
        except ValueError:
            port = 161
        try:
            ver = int(version) if version is not None else 2
        except (TypeError, ValueError):
            ver = 2
        return {
            "host": host,
            "port": port,
            "community": community,
            "version": ver,
            "oid": oid,
        }

    @on(Button.Pressed, "#btn_get")
    def _btn_get(self) -> None:
        self.action_snmp_get()

    @on(Button.Pressed, "#btn_walk")
    def _btn_walk(self) -> None:
        self.action_snmp_walk()

    @on(Button.Pressed, "#btn_load")
    def _btn_load(self) -> None:
        self.action_load_mib()

    @on(Button.Pressed, "#btn_search")
    def _btn_search(self) -> None:
        self.action_search()

    @on(Button.Pressed, "#btn_copy_sel")
    def _btn_copy_sel(self) -> None:
        self.action_copy_result_selection()

    @on(Button.Pressed, "#btn_copy_all")
    def _btn_copy_all(self) -> None:
        self.action_copy_all_results()

    def _guard_target(self, host: str) -> bool:
        """Return True if host is allowed; update status and block otherwise.

        Never includes community strings in status messages.
        """
        ok, message = check_snmp_target(host, self.host_policy)
        if not ok:
            self.set_status(f"Blocked: {message}")
            return False
        return True

    def action_snmp_get(self) -> None:
        params = self._target_params()
        if not params["oid"]:
            self.set_status("No OID selected — pick a node or enter an OID.")
            return
        if not self._guard_target(params["host"]):
            return
        # Status shows host + OID only — never the community string.
        self.set_status(f"GET {params['oid']} @ {params['host']}…")
        self._run_get(params)

    def action_snmp_walk(self) -> None:
        params = self._target_params()
        if not params["oid"]:
            self.set_status("No OID selected — pick a node or enter an OID.")
            return
        # WALK uses object base (strip trailing .0 for scalars)
        oid = params["oid"]
        if oid.endswith(".0") and self._selected and self._selected.kind == "MibScalar":
            oid = oid[:-2]
            params = {**params, "oid": oid}
        if not self._guard_target(params["host"]):
            return

        broad = is_broad_walk_oid(params["oid"])

        def _after_confirm(confirmed: bool | None) -> None:
            if not confirmed:
                self.set_status("WALK cancelled.")
                return
            self.set_status(f"WALK {params['oid']} @ {params['host']}…")
            self._run_walk(params)

        self.push_screen(
            ConfirmWalkScreen(params["host"], params["oid"], broad=broad),
            _after_confirm,
        )

    @work(exclusive=True, group="snmp")
    async def _run_get(self, params: dict) -> None:
        # Re-check policy in the worker (host field could change).
        ok, message = check_snmp_target(params["host"], self.host_policy)
        if not ok:
            self.set_status(f"Blocked: {message}")
            return
        result = await self.snmp.get(
            params["host"],
            params["oid"],
            community=params["community"],
            port=params["port"],
            version=params["version"],
        )
        if not result.ok:
            self.set_status(f"GET failed: {result.message}")
            return
        self.add_result_varbinds(result.var_binds)
        self.set_status(f"GET ok — {len(result.var_binds)} varBind(s)")

    @work(exclusive=True, group="snmp")
    async def _run_walk(self, params: dict) -> None:
        ok, message = check_snmp_target(params["host"], self.host_policy)
        if not ok:
            self.set_status(f"Blocked: {message}")
            return
        result = await self.snmp.walk(
            params["host"],
            params["oid"],
            community=params["community"],
            port=params["port"],
            version=params["version"],
            pace_seconds=0.05,
        )
        if not result.ok:
            self.set_status(f"WALK failed: {result.message}")
            return
        self.add_result_varbinds(result.var_binds)
        self.set_status(result.message)

    def action_load_mib(self) -> None:
        def _done(path: Optional[str]) -> None:
            if not path:
                return
            p = Path(path).expanduser()
            if p.is_dir():
                self.store.add_mib_source(p)
                count_ok = 0
                for f in sorted(p.iterdir()):
                    if f.is_file() and f.suffix.lower() in {".mib", ".txt", ".my"}:
                        ok, msg = self.store.load_mib_file(f)
                        if ok:
                            count_ok += 1
                self._populate_tree()
                self.set_status(f"Loaded from directory {p} ({count_ok} files)")
            elif p.is_file():
                ok, msg = self.store.load_mib_file(p)
                self._populate_tree()
                self.set_status(msg if ok else f"Load failed: {msg}")
            else:
                # Treat as module name
                loaded = self.store.load_modules([path])
                self._populate_tree()
                if loaded:
                    self.set_status(f"Loaded module(s): {', '.join(loaded)}")
                else:
                    self.set_status(f"Could not load: {path}")

        self.push_screen(LoadMibScreen(), _done)

    def action_search(self) -> None:
        def _done(oid: Optional[str]) -> None:
            if oid:
                self._select_oid(oid)
                self.query_one("#oid_tree", Tree).focus()

        self.push_screen(SearchScreen(self.store), _done)

    def action_reload_tree(self) -> None:
        self.store.rebuild_tree()
        self._populate_tree()
        self.set_status(f"Tree rebuilt — {len(self.store.nodes)} nodes")

    def action_clear_results(self) -> None:
        table = self._results_table()
        table.clear()
        self.set_status("Results cleared.")

    def action_copy_result_selection(self) -> None:
        """Copy the selected cell rectangle as TSV (data only — no headers)."""
        table = self._results_table()
        if table.row_count == 0:
            self.set_status("No results to copy.")
            return
        text = table.selection_as_tsv(include_header=False)
        if not text.strip():
            self.set_status("No cells selected.")
            return
        self._copy_text(
            text,
            f"Copied selection to clipboard: {table.selection_summary()}",
        )

    def action_copy_all_results(self) -> None:
        """Copy the entire results table as TSV (data only — no headers)."""
        table = self._results_table()
        if table.row_count == 0:
            self.set_status("No results to copy.")
            return
        text = table.all_as_tsv(include_header=False)
        self._copy_text(
            text,
            f"Copied all {table.row_count} result row(s) to clipboard (TSV)",
        )

    def action_select_all_results(self) -> None:
        self._results_table().action_select_all_cells()
        self.set_status("Selected all result cells.")

    def action_expand_selected(self) -> None:
        tree = self.query_one("#oid_tree", Tree)
        if tree.cursor_node is not None:
            tree.cursor_node.expand()

    def action_help_overlay(self) -> None:
        self.set_status(
            "Help: READ-ONLY (no SET) · public Internet blocked · "
            "allowlist mib_browser.conf · W confirms walk · "
            "drag/right-click copy · G GET · W WALK · C clear · Q quit"
        )

    @on(VerticalSplitHandle.Resized)
    def _on_vsplit(self, event: VerticalSplitHandle.Resized) -> None:
        self.set_status(f"Tree pane width: {event.width} cols")

    @on(HorizontalSplitHandle.Resized)
    def _on_hsplit(self, event: HorizontalSplitHandle.Resized) -> None:
        self.set_status(f"Results pane height: {event.height} rows")


def main() -> None:
    app = MibBrowserApp()
    app.run()


if __name__ == "__main__":
    main()
