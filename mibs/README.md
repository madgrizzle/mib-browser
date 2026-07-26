# Local MIB sources

Place ASN.1 MIB files here (`.mib`, `.txt`, or `.my`).

The browser loads this directory on startup and uses it when resolving
imports. You can also load more paths at runtime with **Ctrl+O** / **Load MIB…**.

Standard modules (SNMPv2-MIB, IF-MIB, IP-MIB, …) ship with `pysnmp` and are
loaded automatically even when this folder is empty.
