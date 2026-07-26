# Local MIB sources

Place ASN.1 MIB files here (`.mib`, `.txt`, or `.my`).

The browser loads this directory on startup and uses it when resolving
imports. You can also load more paths at runtime with **Ctrl+O** / **Load MIB…**.

**No remote HTTP fetch:** the app only reads MIBs from local paths and from
pysnmp’s built-in compiled modules. Drop any extra vendor MIBs into this
folder (or another directory you load) yourself.

A set of common IETF MIBs (IF-MIB, IP-MIB, etc.) is included for offline use.
