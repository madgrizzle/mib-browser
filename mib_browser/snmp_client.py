"""Async SNMPv1/v2c GET and WALK helpers (pysnmp)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import List

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    bulk_cmd,
    get_cmd,
    next_cmd,
)


@dataclass
class SnmpVarBind:
    oid: str
    value: str
    value_type: str = ""


@dataclass
class SnmpResult:
    ok: bool
    message: str
    var_binds: List[SnmpVarBind]

    @classmethod
    def error(cls, message: str) -> "SnmpResult":
        return cls(ok=False, message=message, var_binds=[])


def _oid_to_numeric(name) -> str:
    """Extract a dotted-numeric OID string from a pysnmp name object."""
    for attr in ("get_oid", "getOid", "asTuple", "as_tuple"):
        getter = getattr(name, attr, None)
        if getter is None:
            continue
        try:
            parts = getter() if callable(getter) else getter
            if parts is not None:
                return ".".join(str(int(x)) for x in parts)
        except Exception:
            continue
    try:
        text = name.prettyPrint()
    except Exception:
        text = str(name)
    # Already numeric?
    cleaned = text.strip().lstrip(".")
    if cleaned and all(p.isdigit() for p in cleaned.split(".")):
        return cleaned
    return text


def _format_value(var_bind) -> SnmpVarBind:
    oid = _oid_to_numeric(var_bind[0])
    val = var_bind[1]
    value_type = type(val).__name__
    try:
        pretty = val.prettyPrint()
    except Exception:
        pretty = str(val)
    return SnmpVarBind(oid=oid, value=pretty, value_type=value_type)


class SnmpClient:
    """Thin wrapper around pysnmp asyncio high-level API."""

    def __init__(self) -> None:
        self._engine = SnmpEngine()

    async def get(
        self,
        host: str,
        oid: str,
        *,
        community: str = "public",
        port: int = 161,
        version: int = 2,
        timeout: float = 2.0,
        retries: int = 1,
    ) -> SnmpResult:
        try:
            target = await UdpTransportTarget.create(
                (host, int(port)), timeout=timeout, retries=retries
            )
            mp_model = 0 if version == 1 else 1
            error_indication, error_status, error_index, var_binds = await get_cmd(
                self._engine,
                CommunityData(community, mpModel=mp_model),
                target,
                ContextData(),
                ObjectType(ObjectIdentity(oid)),
            )
            if error_indication:
                return SnmpResult.error(str(error_indication))
            if error_status:
                return SnmpResult.error(
                    f"{error_status.prettyPrint()} at index {error_index}"
                )
            binds = [_format_value(vb) for vb in var_binds]
            return SnmpResult(ok=True, message="GET ok", var_binds=binds)
        except Exception as exc:
            return SnmpResult.error(f"GET failed: {exc}")

    async def walk(
        self,
        host: str,
        oid: str,
        *,
        community: str = "public",
        port: int = 161,
        version: int = 2,
        timeout: float = 2.0,
        retries: int = 1,
        max_results: int = 500,
        use_bulk: bool = True,
        pace_seconds: float = 0.05,
    ) -> SnmpResult:
        try:
            target = await UdpTransportTarget.create(
                (host, int(port)), timeout=timeout, retries=retries
            )
            mp_model = 0 if version == 1 else 1
            community_data = CommunityData(community, mpModel=mp_model)
            start_oid = oid
            results: List[SnmpVarBind] = []

            if version >= 2 and use_bulk:
                results = await self._bulk_walk(
                    community_data,
                    target,
                    start_oid,
                    max_results=max_results,
                    pace_seconds=pace_seconds,
                )
            else:
                results = await self._next_walk(
                    community_data,
                    target,
                    start_oid,
                    max_results=max_results,
                    pace_seconds=pace_seconds,
                )

            if not results:
                return SnmpResult(
                    ok=True,
                    message="WALK completed (no variables under OID)",
                    var_binds=[],
                )
            return SnmpResult(
                ok=True,
                message=f"WALK ok ({len(results)} variables)",
                var_binds=results,
            )
        except Exception as exc:
            return SnmpResult.error(f"WALK failed: {exc}")

    async def _next_walk(
        self,
        community_data: CommunityData,
        target: UdpTransportTarget,
        start_oid: str,
        *,
        max_results: int,
        pace_seconds: float = 0.05,
    ) -> List[SnmpVarBind]:
        results: List[SnmpVarBind] = []
        current = ObjectType(ObjectIdentity(start_oid))
        first = True
        while len(results) < max_results:
            if not first and pace_seconds > 0:
                await asyncio.sleep(pace_seconds)
            first = False
            error_indication, error_status, error_index, var_binds = await next_cmd(
                self._engine,
                community_data,
                target,
                ContextData(),
                current,
            )
            if error_indication:
                raise RuntimeError(str(error_indication))
            if error_status:
                # endOfMibView etc.
                break
            if not var_binds:
                break
            vb = var_binds[0]
            oid_str = str(vb[0])
            if not oid_str.startswith(start_oid.rstrip(".") + ".") and oid_str != start_oid:
                # Left the subtree
                if not (
                    oid_str == start_oid
                    or oid_str.startswith(start_oid + ".")
                    or start_oid.startswith(oid_str)
                ):
                    # Still accept if still under prefix numerically
                    if not _oid_under(oid_str, start_oid):
                        break
            # endOfMibView sentinel
            if vb[1].__class__.__name__ in {"EndOfMibView", "NoSuchObject", "NoSuchInstance"}:
                break
            if not _oid_under(oid_str, start_oid) and oid_str != start_oid:
                break
            results.append(_format_value(vb))
            # Prefer numeric OID for the next request when possible
            try:
                current = ObjectType(ObjectIdentity(_oid_to_numeric(vb[0])))
            except Exception:
                current = ObjectType(ObjectIdentity(oid_str))
        return results

    async def _bulk_walk(
        self,
        community_data: CommunityData,
        target: UdpTransportTarget,
        start_oid: str,
        *,
        max_results: int,
        pace_seconds: float = 0.05,
    ) -> List[SnmpVarBind]:
        results: List[SnmpVarBind] = []
        current_oid = start_oid
        first = True
        while len(results) < max_results:
            if not first and pace_seconds > 0:
                await asyncio.sleep(pace_seconds)
            first = False
            error_indication, error_status, error_index, var_binds = await bulk_cmd(
                self._engine,
                community_data,
                target,
                ContextData(),
                0,
                25,
                ObjectType(ObjectIdentity(current_oid)),
            )
            if error_indication:
                raise RuntimeError(str(error_indication))
            if error_status:
                break
            if not var_binds:
                break
            finished = False
            for vb in var_binds:
                oid_str = _oid_to_numeric(vb[0])
                if vb[1].__class__.__name__ in {
                    "EndOfMibView",
                    "NoSuchObject",
                    "NoSuchInstance",
                }:
                    finished = True
                    break
                if not _oid_under(oid_str, start_oid) and oid_str != start_oid:
                    finished = True
                    break
                results.append(_format_value(vb))
                current_oid = oid_str
                if len(results) >= max_results:
                    finished = True
                    break
            if finished:
                break
        return results


def _oid_under(oid: str, root: str) -> bool:
    """True if oid is root or a descendant of root."""
    o = oid.strip(".")
    r = root.strip(".")
    return o == r or o.startswith(r + ".")


def run_async(coro):
    """Run a coroutine from sync code, reusing a loop when possible."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Textual runs its own loop; schedule via create_task from caller.
            raise RuntimeError("event loop already running")
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)
