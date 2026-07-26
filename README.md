# MIB Browser

A **console-based SNMP MIB browser** written in **100% Python**.

It provides an ASCII terminal UI (TUI) with full **mouse** and keyboard
support so you can explore OID trees, inspect node metadata, load custom
MIB files, and run SNMPv1/v2c **GET** / **WALK** against live agents.

## Features

- Expandable **OID tree** (click or keyboard)
- **Node details**: name, OID, module, type, syntax, max-access, status, description
- **Search** by name, OID, module, or description (`/` or `Ctrl+F`)
- **Load** ASN.1 MIB files or directories (`Ctrl+O`)
- **SNMP GET / WALK** (v1 and v2c community security)
- Pure Python stack: [Textual](https://textual.textualize.io/), [pysnmp](https://github.com/lextudio/pysnmp), [pysmi](https://github.com/lextudio/pysmi)

## Requirements

- Python 3.10+
- A terminal that supports mouse reporting (most modern terminals: GNOME Terminal, Konsole, xterm, Windows Terminal, iTerm2, …)

## Install

```bash
cd snmper
pip install -r requirements.txt
```

## Run

```bash
python -m mib_browser
```

Or:

```bash
./run.sh
```

## Keyboard shortcuts

| Key        | Action                          |
|------------|---------------------------------|
| Mouse      | Click tree, buttons, inputs     |
| Drag `│`   | Resize tree / details width     |
| Drag `─`   | Resize results pane height      |
| Arrows     | Move in the OID tree            |
| Enter      | Expand / collapse / activate    |
| `/`        | Search                          |
| `Ctrl+O`   | Load MIB file or directory      |
| `G`        | SNMP GET selected / entered OID |
| `W`        | SNMP WALK selected OID          |
| `R`        | Rebuild tree from loaded MIBs   |
| `C`        | Clear results log               |
| `?`        | Help (printed in results)       |
| `Q`        | Quit                            |

## SNMP target bar

| Field     | Meaning                                      |
|-----------|----------------------------------------------|
| Host      | Agent address (default `127.0.0.1`)          |
| Port      | UDP port (default `161`)                     |
| Community | SNMPv1/v2c community (default `public`)      |
| Version   | `v2c` or `v1`                                |
| OID       | Filled from tree selection; editable         |

Scalar objects automatically append `.0` for GET.

## Loading custom MIBs

1. Drop files into the `mibs/` directory, **or**
2. Press **Ctrl+O** and enter a path to a file or folder, **or**
3. Enter a module name (e.g. `IF-MIB`) if it is already available as a built-in compiled module or can be resolved from **local** MIB directories you have loaded (no remote HTTP fetch).

An example enterprise MIB is included as `mibs/EXAMPLE-MIB.mib`.

## Project layout

```
snmper/
├── mib_browser/
│   ├── __main__.py      # python -m mib_browser
│   ├── app.py           # Textual TUI
│   ├── app.tcss         # Styles
│   ├── mib_store.py     # MIB load / OID tree
│   └── snmp_client.py   # Async GET / WALK
├── mibs/                # Optional local ASN.1 sources
├── requirements.txt
└── run.sh
```

## Notes

- Precompiled MIBs shipped with pysnmp often omit `DESCRIPTION` text; the
  app supplies common MIB-II fallbacks and extracts descriptions from any
  ASN.1 sources you load.
- Network GET/WALK requires a reachable SNMP agent and correct community.
- All application code and dependencies used here are pure Python.

## License

MIT
