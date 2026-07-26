"""MIB loading, OID tree construction, and metadata lookup."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from pysnmp.smi import builder, view
from pysnmp.smi import compiler as mib_compiler
from pysnmp.smi.error import SmiError


@dataclass
class MibNodeInfo:
    """Normalized metadata for one OID node."""

    oid: Tuple[int, ...]
    oid_str: str
    name: str
    module: str
    kind: str  # MibScalar, ObjectIdentity, MibTable, etc.
    max_access: str = ""
    status: str = ""
    syntax: str = ""
    units: str = ""
    reference: str = ""
    description: str = ""
    children: List["MibNodeInfo"] = field(default_factory=list)

    @property
    def label(self) -> str:
        short = self.kind.replace("Mib", "").replace("Object", "Obj")
        return f"{self.name}  ({short})"

    @property
    def is_leafish(self) -> bool:
        return self.kind in {"MibScalar", "MibTableColumn", "NotificationType"}


# Well-known fallback descriptions when compiled MIBs strip DESCRIPTION clauses.
_FALLBACK_DESCRIPTIONS: Dict[str, str] = {
    "1.3.6.1.2.1.1": "The system group of MIB-II. System-level information about the managed node.",
    "1.3.6.1.2.1.1.1": "A textual description of the entity. This value should include the full name and version identification of the system's hardware type, software operating-system, and networking software.",
    "1.3.6.1.2.1.1.2": "The vendor's authoritative identification of the network management subsystem contained in the entity. This value is allocated within the SMI enterprises subtree (1.3.6.1.4.1).",
    "1.3.6.1.2.1.1.3": "The time (in hundredths of a second) since the network management portion of the system was last re-initialized.",
    "1.3.6.1.2.1.1.4": "The textual identification of the contact person for this managed node, together with information on how to contact this person.",
    "1.3.6.1.2.1.1.5": "An administratively-assigned name for this managed node. By convention, this is the node's fully-qualified domain name.",
    "1.3.6.1.2.1.1.6": "The physical location of this node (e.g., 'telephone closet, 3rd floor').",
    "1.3.6.1.2.1.1.7": "A value which indicates the set of services that this entity may potentially offer. The value is a sum of layer bits.",
    "1.3.6.1.2.1.2": "The interfaces group. Information about each interface on a managed device.",
    "1.3.6.1.2.1.2.1": "The number of network interfaces (regardless of their current state) present on this system.",
    "1.3.6.1.2.1.2.2": "A list of interface entries. The number of entries is given by ifNumber.",
    "1.3.6.1.2.1.11": "The SNMP group. Instrumentation for the SNMP entity.",
    "1.3.6.1.2.1": "MIB-II management information base root (RFC 1213 / SNMPv2-MIB).",
    "1.3.6.1": "Internet OID branch (ISO identified organization DOD Internet).",
}


_DESC_RE = re.compile(
    r"""
    (?P<name>[A-Za-z][\w-]*)
    \s+OBJECT-(?:TYPE|IDENTITY|GROUP|COMPLIANCE)
    .*?
    (?:DESCRIPTION\s+"(?P<desc>(?:[^"\\]|\\.)*)")
    """,
    re.VERBOSE | re.DOTALL | re.IGNORECASE,
)

_OID_ASSIGN_RE = re.compile(
    r"""
    (?P<name>[A-Za-z][\w-]*)
    \s+OBJECT\s+IDENTIFIER\s*::=\s*\{\s*
    (?P<parent>[A-Za-z][\w-]*)\s+(?P<sub>\d+)\s*\}
    """,
    re.VERBOSE,
)


def _clean_description(text: str) -> str:
    text = text.replace('\\"', '"').replace("\\n", "\n")
    lines = [ln.strip() for ln in text.splitlines()]
    return " ".join(ln for ln in lines if ln).strip()


def parse_mib_text_descriptions(text: str) -> Dict[str, str]:
    """Extract symbol -> DESCRIPTION from ASN.1 MIB source text."""
    out: Dict[str, str] = {}
    for match in _DESC_RE.finditer(text):
        name = match.group("name")
        desc = _clean_description(match.group("desc") or "")
        if name and desc:
            out[name] = desc
    return out


class MibStore:
    """Holds a loaded OID forest and resolves metadata for the UI."""

    DEFAULT_MODULES = (
        "SNMPv2-MIB",
        "SNMP-FRAMEWORK-MIB",
        "SNMP-MPD-MIB",
        "SNMP-TARGET-MIB",
        "SNMP-NOTIFICATION-MIB",
        "SNMP-USER-BASED-SM-MIB",
        "SNMP-VIEW-BASED-ACM-MIB",
        "IF-MIB",
        "IP-MIB",
        "TCP-MIB",
        "UDP-MIB",
        "HOST-RESOURCES-MIB",
        "ENTITY-MIB",
    )

    def __init__(self) -> None:
        self._builder = builder.MibBuilder()
        self._view: Optional[view.MibViewController] = None
        self._nodes: Dict[str, MibNodeInfo] = {}
        self._roots: List[MibNodeInfo] = []
        self._extra_descriptions: Dict[str, str] = dict(_FALLBACK_DESCRIPTIONS)
        self._name_descriptions: Dict[str, str] = {}
        self._loaded_modules: List[str] = []
        self._mib_sources: List[str] = []
        self._compiler_ready = False

    @property
    def roots(self) -> List[MibNodeInfo]:
        return self._roots

    @property
    def nodes(self) -> Dict[str, MibNodeInfo]:
        return self._nodes

    @property
    def loaded_modules(self) -> List[str]:
        return list(self._loaded_modules)

    def add_mib_source(self, path: str | Path) -> None:
        """Register a directory (or parent of a file) as a MIB search path."""
        p = Path(path).expanduser().resolve()
        if p.is_file():
            p = p.parent
        src = str(p)
        if src not in self._mib_sources:
            self._mib_sources.append(src)
            self._compiler_ready = False

    def _ensure_compiler(self) -> None:
        if self._compiler_ready:
            return
        # Local directories only — never fetch MIBs over HTTP(S).
        sources: List[str] = list(self._mib_sources)
        if not sources:
            # No local paths yet; skip compiler setup. Built-in pysnmp
            # compiled modules still load without a compiler.
            self._compiler_ready = True
            return
        try:
            mib_compiler.add_mib_compiler(self._builder, sources=sources)
        except Exception:
            # Compiler is optional; built-in compiled modules still work.
            pass
        self._compiler_ready = True

    def load_default_modules(self) -> List[str]:
        """Load a useful set of standard MIBs. Returns names that loaded."""
        return self.load_modules(self.DEFAULT_MODULES)

    def load_modules(self, modules: Iterable[str]) -> List[str]:
        self._ensure_compiler()
        loaded: List[str] = []
        for name in modules:
            try:
                self._builder.load_modules(name)
                if name not in self._loaded_modules:
                    self._loaded_modules.append(name)
                loaded.append(name)
            except Exception:
                continue
        self.rebuild_tree()
        return loaded

    def load_mib_file(self, path: str | Path) -> Tuple[bool, str]:
        """Load one ASN.1 MIB file by path. Returns (ok, message)."""
        p = Path(path).expanduser().resolve()
        if not p.is_file():
            return False, f"Not a file: {p}"

        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return False, f"Cannot read {p}: {exc}"

        # Harvest DESCRIPTION text keyed by symbol name.
        for sym, desc in parse_mib_text_descriptions(text).items():
            self._name_descriptions[sym] = desc

        self.add_mib_source(p)
        self._ensure_compiler()

        # Module name is usually the first token before DEFINITIONS.
        mod_match = re.search(
            r"^\s*([A-Za-z][\w-]*)\s+DEFINITIONS\s*::=\s*BEGIN",
            text,
            re.MULTILINE,
        )
        module_name = mod_match.group(1) if mod_match else p.stem

        try:
            self._builder.load_modules(module_name)
            if module_name not in self._loaded_modules:
                self._loaded_modules.append(module_name)
            self.rebuild_tree()
            # Attach name-based descriptions onto matching nodes.
            self._apply_name_descriptions()
            return True, f"Loaded module {module_name} from {p.name}"
        except Exception as exc:
            # Still keep descriptions even if compile fails; try stem variants.
            alt = p.stem.replace("-", "_").upper()
            for candidate in {module_name, p.stem, alt}:
                try:
                    self._builder.load_modules(candidate)
                    if candidate not in self._loaded_modules:
                        self._loaded_modules.append(candidate)
                    self.rebuild_tree()
                    self._apply_name_descriptions()
                    return True, f"Loaded module {candidate} from {p.name}"
                except Exception:
                    continue
            self.rebuild_tree()
            self._apply_name_descriptions()
            return False, f"Could not compile {p.name}: {exc}"

    def _apply_name_descriptions(self) -> None:
        for node in self._nodes.values():
            if not node.description and node.name in self._name_descriptions:
                node.description = self._name_descriptions[node.name]
            if not node.description and node.oid_str in self._extra_descriptions:
                node.description = self._extra_descriptions[node.oid_str]

    def rebuild_tree(self) -> None:
        """Enumerate all known symbols and rebuild a parent/child forest."""
        self._view = view.MibViewController(self._builder)
        flat: Dict[str, MibNodeInfo] = {}

        try:
            oid, _label, _suffix = self._view.get_first_node_name()
        except SmiError:
            self._nodes = {}
            self._roots = []
            return

        while True:
            try:
                mod_name, sym_name, _sfx = self._view.get_node_location(oid)
                mib_node, = self._builder.import_symbols(mod_name, sym_name)
                oid_str = ".".join(str(x) for x in oid)
                kind = type(mib_node).__name__
                syntax = getattr(mib_node, "syntax", None)
                syntax_str = ""
                if syntax is not None:
                    syntax_str = type(syntax).__name__
                    # Prefer prettier type name when available.
                    pretty = getattr(syntax, "__class__", None)
                    if pretty is not None:
                        syntax_str = pretty.__name__

                desc = getattr(mib_node, "description", "") or ""
                if not desc and oid_str in self._extra_descriptions:
                    desc = self._extra_descriptions[oid_str]
                if not desc and sym_name in self._name_descriptions:
                    desc = self._name_descriptions[sym_name]

                info = MibNodeInfo(
                    oid=tuple(int(x) for x in oid),
                    oid_str=oid_str,
                    name=sym_name,
                    module=mod_name,
                    kind=kind,
                    max_access=str(getattr(mib_node, "maxAccess", "") or ""),
                    status=str(getattr(mib_node, "status", "") or ""),
                    syntax=syntax_str,
                    units=str(getattr(mib_node, "units", "") or ""),
                    reference=str(getattr(mib_node, "reference", "") or ""),
                    description=desc,
                )
                flat[oid_str] = info
                try:
                    oid, _label, _suffix = self._view.get_next_node_name(oid)
                except SmiError:
                    break
            except SmiError:
                break

        # Link parents by longest existing prefix.
        for oid_str, node in flat.items():
            parts = oid_str.split(".")
            parent = None
            for i in range(len(parts) - 1, 0, -1):
                candidate = ".".join(parts[:i])
                if candidate in flat:
                    parent = flat[candidate]
                    break
            if parent is not None:
                parent.children.append(node)

        for node in flat.values():
            node.children.sort(key=lambda c: c.oid)

        # True roots = nodes with no parent present in the set.
        true_roots: List[MibNodeInfo] = []
        for n in flat.values():
            parts = n.oid_str.split(".")
            has_parent = any(
                ".".join(parts[:i]) in flat for i in range(len(parts) - 1, 0, -1)
            )
            if not has_parent:
                true_roots.append(n)
        true_roots.sort(key=lambda c: c.oid)

        self._nodes = flat
        self._roots = true_roots
        self._apply_name_descriptions()

    def get(self, oid_str: str) -> Optional[MibNodeInfo]:
        return self._nodes.get(oid_str)

    def find(self, query: str, limit: int = 100) -> List[MibNodeInfo]:
        """Case-insensitive search by name, OID, or module."""
        q = query.strip().lower()
        if not q:
            return []
        hits: List[MibNodeInfo] = []
        for node in self._nodes.values():
            if (
                q in node.name.lower()
                or q in node.oid_str
                or q in node.module.lower()
                or q in node.description.lower()
            ):
                hits.append(node)
                if len(hits) >= limit:
                    break
        hits.sort(key=lambda n: (len(n.oid), n.oid))
        return hits

    def resolve_label(self, oid_str: str) -> str:
        """Return best-effort symbolic path for an OID string."""
        if not self._view:
            return oid_str
        try:
            parts = tuple(int(x) for x in oid_str.strip(".").split(".") if x != "")
        except ValueError:
            return oid_str
        try:
            mod, sym, suffix = self._view.get_node_location(parts)
            if suffix:
                return f"{mod}::{sym}." + ".".join(str(x) for x in suffix)
            return f"{mod}::{sym}"
        except Exception:
            # Walk up to nearest known parent.
            for i in range(len(parts), 0, -1):
                parent = ".".join(str(x) for x in parts[:i])
                node = self._nodes.get(parent)
                if node:
                    rest = parts[i:]
                    if rest:
                        return f"{node.module}::{node.name}." + ".".join(
                            str(x) for x in rest
                        )
                    return f"{node.module}::{node.name}"
            return oid_str
