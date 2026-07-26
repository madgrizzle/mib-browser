# MIB Browser

A **console-based SNMP MIB browser** written in **100% Python**.

It provides an ASCII terminal UI (TUI) with full **mouse** and keyboard
support so you can explore OID trees, inspect node metadata, load custom
MIB files, and run SNMPv1/v2c **GET** / **WALK** against live agents.

## No remote MIB download

**Remote HTTP(S) fetch of MIB files has been deliberately removed.**

The app will **not** download MIBs from the network (including public
repositories such as `mibs.pysnmp.com`). MIB definitions come only from:

1. **Local files** you place under `mibs/` or load via **Ctrl+O**, and  
2. **Built-in compiled modules** shipped with the local `pysnmp` install.

This is intentional: no surprise outbound requests for MIB content, offline
use stays offline for browsing definitions, and you control every ASN.1
source the compiler sees. Common IETF MIBs are included under `mibs/` so
defaults work without any HTTP.

> SNMP **GET** / **WALK** still contact the agent host you configure in the
> target bar. That is separate from MIB file loading and is under your control.

## Features

- Expandable **OID tree** (click or keyboard)
- **Node details**: name, OID, module, type, syntax, max-access, status, description
- **Search** by name, OID, module, or description (`/` or `Ctrl+F`)
- **Load** local ASN.1 MIB files or directories only (`Ctrl+O`) — no HTTP fetch
- **SNMP GET / WALK** only (v1 and v2c) — **never SET**
- Target **allowlist** + hard block of **public Internet** addresses
- **WALK confirmation** (extra warning for very broad OIDs)
- **Paced walks** to reduce burst load on agents
- Pure Python stack: [Textual](https://textual.textualize.io/), [pysnmp](https://github.com/lextudio/pysnmp), [pysmi](https://github.com/lextudio/pysmi)

## Safety (network + offline)

| Control | Behavior |
|---------|----------|
| SNMP writes | **None** — GET/WALK only; no SET |
| Public Internet targets | **Always rejected** (even if listed in config) |
| Allowed targets | Must match **`mib_browser.conf`** allowlist (hosts/CIDRs) |
| WALK | Requires **confirmation**; high roots (`1`, `1.3`, `1.3.6`, …) warned as broad |
| Walk pacing | Small delay between SNMP PDUs |
| Concurrent SNMP ops | Exclusive worker (no stacked walks) |
| Community string | Never written to the status line |
| MIB files | Local only — no remote HTTP MIB fetch |

### Allowlist config (`mib_browser.conf`)

Edit the project’s `mib_browser.conf` (or set `MIB_BROWSER_CONFIG`, or use
`~/.config/mib-browser/mib_browser.conf`). One host, hostname, or CIDR per line.

Public / globally-routable addresses are **always blocked**. Defaults cover
loopback, RFC1918, link-local, and IPv6 ULA.

## Requirements

- Python 3.10+
- A terminal that supports mouse reporting (most modern terminals: GNOME Terminal, Konsole, xterm, Windows Terminal, iTerm2, …)

## Install

```bash
cd snmper
pip install -r requirements.txt
```

### Offline / air-gapped install

On a connected machine:

```bash
./scripts/make_offline_bundle.sh
```

Copy the whole project (including `offline_wheels/`) to the disconnected host,
then:

```bash
pip install --no-index --find-links=offline_wheels -r requirements-lock.txt
python -m mib_browser
```

Pinned versions live in `requirements.txt` and `requirements-lock.txt`.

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
| `W`        | SNMP WALK (asks for confirmation) |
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

MIBs are resolved **only from local sources** (see [No remote MIB download](#no-remote-mib-download) above).

1. Drop files into the `mibs/` directory, **or**
2. Press **Ctrl+O** and enter a path to a file or folder, **or**
3. Enter a module name (e.g. `IF-MIB`) if it is already available as a
   built-in compiled module or can be compiled from a **local** MIB directory
   you have loaded.

There is **no** fallback that pulls missing modules over HTTP. If a module
cannot be found locally or in pysnmp’s built-ins, load its `.mib` file
yourself.

An example enterprise MIB is included as `mibs/EXAMPLE-MIB.mib`. Common
IETF modules (IF-MIB, IP-MIB, etc.) ship under `mibs/` for offline use.

## Project layout

```
snmper/
├── mib_browser/
│   ├── __main__.py      # python -m mib_browser
│   ├── app.py           # Textual TUI
│   ├── app.tcss         # Styles
│   ├── host_policy.py   # Allowlist + public-Internet block
│   ├── mib_store.py     # MIB load / OID tree (local only)
│   └── snmp_client.py   # Async GET / WALK (paced)
├── mibs/                # Local ASN.1 sources only (no HTTP fetch)
├── mib_browser.conf     # SNMP target allowlist
├── requirements.txt
├── requirements-lock.txt
├── scripts/make_offline_bundle.sh
└── run.sh
```

## Notes

- **MIB loading never uses HTTP.** Remote MIB download was specifically
  removed from the application; keep definitions under `mibs/` or other
  local paths you choose.
- **SNMP targets are constrained** by `mib_browser.conf` and a hard ban on
  public Internet addresses so casual queries cannot aim at the open net.
- Precompiled MIBs shipped with pysnmp often omit `DESCRIPTION` text; the
  app supplies common MIB-II fallbacks and extracts descriptions from any
  ASN.1 sources you load.
- Network GET/WALK requires a reachable SNMP agent on an **allowed** host
  and a correct community. That is the only intentional network use.
- Community strings are not echoed in the status bar.
- All application code and dependencies used here are pure Python.

## License

MIT
