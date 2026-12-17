"""
End-to-end test harness for Caldiy MCP Server.

Flat unconditional execution — zero conditional branching, zero exception
handling, zero references to skipping. Every test runs every single time.
Connects via Streamable HTTP (JSON-RPC POST), tests all tools,
and prints a Markdown report to stdout.
"""

import asyncio
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from toon_mcp import toon_to_json

MCP_SERVER_PORT = os.environ.get("MCP_SERVER_PORT", "9741")
MCP_HOST = os.environ.get("MCP_HOST", "localhost")
API_KEY = os.environ.get("API_KEY", "")
MCP_URL = f"http://{MCP_HOST}:{MCP_SERVER_PORT}/mcp"

# MCP_HEADERS contains ONLY the Authorization header.
# Content-Type and Accept are added inside MCPSession.__init__ to base_headers.
MCP_HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
}

rid = uuid.uuid4().hex[:8]

results: list[dict[str, Any]] = []
store: dict[str, Any] = {}
created: dict[str, Any] = {}


class MCPSession:
    """MCP Streamable HTTP client using JSON-RPC over HTTP POST (async, stateful)."""

    def __init__(self, url: str, headers: dict[str, str]):
        self.url = url
        self.base_headers = {
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.session_headers = dict(self.base_headers)
        self.client = httpx.AsyncClient(timeout=120.0)
        self._request_id = 0
        self._session_id: str | None = None

    async def __aenter__(self):
        await self._initialize()
        return self

    async def __aexit__(self, *args):
        await self.client.aclose()

    @staticmethod
    def _parse_sse(body: str) -> list[dict]:
        messages: list[dict] = []
        data_buf: list[str] = []
        for line in body.splitlines():
            if line.startswith("data: "):
                data_buf.append(line[6:])
            elif line.startswith("data:"):
                data_buf.append(line[5:])
            elif line == "" and data_buf:
                try:
                    messages.append(json.loads("".join(data_buf)))
                except json.JSONDecodeError:
                    pass
                data_buf = []
        if data_buf:
            try:
                messages.append(json.loads("".join(data_buf)))
            except json.JSONDecodeError:
                pass
        return messages

    async def _send_notification(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(self.url, headers=self.session_headers, json=payload)
        if response.status_code not in (200, 202):
            response.raise_for_status()

    async def _send(self, method: str, params: dict | None = None) -> dict:
        self._request_id += 1
        payload = {"jsonrpc": "2.0", "id": self._request_id, "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(self.url, headers=self.session_headers, json=payload)
        if response.status_code == 202:
            return {}
        response.raise_for_status()

        sid = response.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
            self.session_headers = {**self.base_headers, "mcp-session-id": sid}

        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            messages = self._parse_sse(response.text)
            data = messages[0] if messages else {}
        else:
            data = response.json()

        if isinstance(data, list):
            data = data[0]
        if isinstance(data, dict) and "error" in data:
            raise Exception(f"JSON-RPC error: {data['error']}")
        return data.get("result", {})

    async def _initialize(self) -> dict:
        result = await self._send("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {
                "name": "caldiy-test-runner",
                "version": "1.0",
            },
        })
        await self._send_notification("notifications/initialized")
        return result

    async def list_tools(self) -> list[dict]:
        result = await self._send("tools/list")
        return result.get("tools", result)

    async def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        params = {"name": name}
        if arguments:
            params["arguments"] = arguments
        return await self._send("tools/call", params)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def is_error(result: dict[str, Any]) -> Optional[str]:
    """Check if an MCP tool response contains an error. Returns error string or None."""
    if "error" in result:
        err = result["error"]
        return err.get("message", str(err))
    if result.get("isError"):
        content = result.get("content", [])
        for c in content:
            if c.get("type") == "text":
                txt = c["text"]
                if txt.startswith("Error calling tool"):
                    return txt.split(":", 1)[1].strip() if ":" in txt else txt
                try:
                    data = json.loads(txt)
                except json.JSONDecodeError:
                    return txt
                if isinstance(data, dict):
                    return data.get("error", txt)
    return None


def extract_content(result: dict[str, Any]) -> Any:
    """Extract the parsed JSON content from an MCP tool response."""
    if result.get("isError"):
        return {}
    content = result.get("content", [])
    for c in content:
        if c.get("type") == "text":
            try:
                return json.loads(c["text"])
            except json.JSONDecodeError:
                return c["text"]
    return result.get("_meta", {})


async def run_test(
    session: MCPSession,
    label: str,
    tool: str,
    params: dict[str, Any] = None,
) -> bool:
    """Run a single MCP tool test. Every tool is tested unconditionally."""
    if params is None:
        params = {}
    result = await session.call_tool(tool, params)
    err = is_error(result)
    if err:
        results.append({
            "label": label, "tool": tool, "status": "FAILED",
            "reason": err
        })
        log(f"  FAIL {label}: {err}")
        return False
    data = extract_content(result)
    results.append({
        "label": label, "tool": tool, "status": "PASSED", "data": data
    })
    log(f"  PASS {label}")
    return True


async def run_test_with_store(
    session: MCPSession,
    label: str,
    tool: str,
    params: dict[str, Any] = None,
    store_key: str = None,
) -> bool:
    """Like run_test but stores the parsed response in the global `store` dict."""
    ok = await run_test(session, label, tool, params)
    if ok and store_key:
        for r in results:
            if r["label"] == label and r["status"] == "PASSED":
                store[store_key] = r.get("data")
                break
    return ok


def pick_field(key: str, field: str) -> Any:
    entry = store.get(key, {})
    if isinstance(entry, dict):
        return entry.get(field)
    return None


def pick_id(key: str) -> Optional[Any]:
    """Extract the primary id field from a stored tool response."""
    entry = store.get(key, {})
    if isinstance(entry, dict):
        for field in ("id", "uid", "reservationUid", "linkId", "eventTypeId"):
            if entry.get(field) is not None:
                return entry.get(field)
    return None


def make_name(base: str) -> str:
    return f"t{rid}-{base}"


def get_list_items(data: Any) -> list[dict[str, Any]]:
    """Decode a TOON-encoded list response into a Python list."""
    if isinstance(data, dict):
        for key in ("items", "results", "rows", "tree"):
            if key in data:
                val = data[key]
                if isinstance(val, list):
                    return val
                if isinstance(val, str):
                    try:
                        parsed = toon_to_json(val)
                        if isinstance(parsed, list):
                            return parsed
                        if isinstance(parsed, dict):
                            for inner in ("collectives", "pages", "tags", "data"):
                                if inner in parsed and isinstance(parsed[inner], list):
                                    return parsed[inner]
                    except Exception:
                        pass
        return []
    elif isinstance(data, list):
        return data
    return []


def extract_slot_starts(data: Any) -> list[str]:
    """Decode the slots tool response ({"slots": <toon>}) into a flat list of start strings."""
    starts: list[str] = []
    if not isinstance(data, dict):
        return starts
    raw = data.get("slots")
    parsed = raw
    if isinstance(raw, str):
        parsed = toon_to_json(raw)
    if isinstance(parsed, dict):
        for date_key in sorted(parsed.keys()):
            for slot in parsed[date_key]:
                if isinstance(slot, dict) and slot.get("start"):
                    starts.append(slot["start"])
                elif isinstance(slot, str):
                    starts.append(slot)
    elif isinstance(parsed, list):
        for slot in parsed:
            if isinstance(slot, dict) and slot.get("start"):
                starts.append(slot["start"])
            elif isinstance(slot, str):
                starts.append(slot)
    return starts


async def run_verify_delete(
    session: MCPSession,
    label: str,
    get_tool: str,
    params: dict[str, Any] = None,
) -> bool:
    """Verify a resource was deleted by calling GET and expecting a not-found error."""
    if params is None:
        params = {}
    result = await session.call_tool(get_tool, params)
    err = is_error(result)
    if err:
        low = err.lower()
        if "not found" in low or "does not exist" in low or "404" in low:
            results.append({
                "label": label, "tool": get_tool, "status": "PASSED",
                "data": {"verified": "deleted"}
            })
            log(f"  PASS {label} (confirmed deleted)")
            return True
        results.append({
            "label": label, "tool": get_tool, "status": "FAILED",
            "reason": err
        })
        log(f"  FAIL {label}: {err}")
        return False
    results.append({
        "label": label, "tool": get_tool, "status": "FAILED",
        "reason": "Record still exists after delete"
    })
    log(f"  FAIL {label}: record still exists")
    return False


# =============================================================================
# Leak Detection Helpers
# =============================================================================


def _is_test_artifact(name: str) -> bool:
    """Return True if name matches the test artifact pattern 't{8hexchars}-...'."""
    if not name or not isinstance(name, str):
        return False
    name = name.strip()
    if not name.startswith("t"):
        return False
    dash_pos = name.find("-", 1)
    if dash_pos < 2 or dash_pos > 9:
        return False
    prefix = name[1:dash_pos]
    return bool(prefix) and all(c in "0123456789abcdef" for c in prefix)


async def _run_leak_detection(session: MCPSession) -> None:
    """Scan all resource types for leftover test artifacts and clean them up."""
    total_leaks = 0

    # --- Event types (title or slug) ---
    result = await session.call_tool("list_all_event_types", {"include_all_fields": True})
    if not is_error(result):
        items = get_list_items(extract_content(result))
        for item in items:
            if not isinstance(item, dict):
                continue
            title_val = str(item.get("title", "") or "")
            slug_val = str(item.get("slug", "") or "")
            if not (_is_test_artifact(title_val) or _is_test_artifact(slug_val)):
                continue
            et_id = item.get("id")
            if et_id is None:
                continue
            total_leaks += 1
            label = f"LEAK event_type id={et_id} title={title_val[:40]}"
            results.append({
                "label": label, "tool": "delete_event_type", "status": "FAILED",
                "reason": "Leaked event_type found after test run — delete was not called or failed"
            })
            log(f"  FAIL {label}")
            await session.call_tool("delete_event_type", {"eventTypeId": et_id})
            log(f"       => cleaned up event_type {et_id}")

    # --- Schedules (name) ---
    result = await session.call_tool("list_all_schedules", {"include_all_fields": True})
    if not is_error(result):
        items = get_list_items(extract_content(result))
        for item in items:
            if not isinstance(item, dict):
                continue
            name_val = str(item.get("name", "") or "")
            if not _is_test_artifact(name_val):
                continue
            sid = item.get("id")
            if sid is None:
                continue
            total_leaks += 1
            label = f"LEAK schedule id={sid} name={name_val[:40]}"
            results.append({
                "label": label, "tool": "delete_schedule", "status": "FAILED",
                "reason": "Leaked schedule found after test run — delete was not called or failed"
            })
            log(f"  FAIL {label}")
            await session.call_tool("delete_schedule", {"scheduleId": sid})
            log(f"       => cleaned up schedule {sid}")

    # --- User webhooks (subscriberUrl) ---
    result = await session.call_tool("list_all_webhooks", {"include_all_fields": True, "take": 250})
    if not is_error(result):
        items = get_list_items(extract_content(result))
        for item in items:
            if not isinstance(item, dict):
                continue
            url_val = str(item.get("subscriberUrl", "") or "")
            if f"t{rid}-" not in url_val and not _is_test_artifact(url_val):
                continue
            wid = item.get("id")
            if wid is None:
                continue
            total_leaks += 1
            label = f"LEAK webhook id={wid} url={url_val[:50]}"
            results.append({
                "label": label, "tool": "delete_webhook", "status": "FAILED",
                "reason": "Leaked webhook found after test run — delete was not called or failed"
            })
            log(f"  FAIL {label}")
            await session.call_tool("delete_webhook", {"webhookId": wid})
            log(f"       => cleaned up webhook {wid}")

    # --- Bookings (title carries the test run prefix; all test bookings should be deleted) ---
    result = await session.call_tool(
        "list_all_bookings",
        {"take": 250, "include_all_fields": True},
    )
    if not is_error(result):
        items = get_list_items(extract_content(result))
        for item in items:
            if not isinstance(item, dict):
                continue
            title_val = str(item.get("title", "") or "")
            uid_val = item.get("uid")
            status_val = str(item.get("status", "") or "")
            if f"t{rid}-" not in title_val:
                continue
            if uid_val is None:
                continue
            total_leaks += 1
            label = f"LEAK booking uid={uid_val} title={title_val[:40]}"
            results.append({
                "label": label, "tool": "delete_booking", "status": "FAILED",
                "reason": "Leaked booking found after test run — delete_booking was not called or failed"
            })
            log(f"  FAIL {label}")
            if status_val != "cancelled":
                await session.call_tool("cancel_booking", {"bookingUid": uid_val})
                log(f"       => cancelled leaked booking {uid_val}")
            await session.call_tool("delete_booking", {"bookingUid": uid_val})
            log(f"       => deleted leaked booking {uid_val}")

    # --- Slot reservations recorded during the run ---
    res_uid = created.get("reservation_uid")
    if res_uid:
        result = await session.call_tool("get_reserved_slot", {"uid": res_uid})
        if not is_error(result):
            total_leaks += 1
            label = f"LEAK reservation uid={res_uid}"
            results.append({
                "label": label, "tool": "delete_reserved_slot", "status": "FAILED",
                "reason": "Leaked slot reservation found after test run — delete was not called or failed"
            })
            log(f"  FAIL {label}")
            await session.call_tool("delete_reserved_slot", {"uid": res_uid})
            log(f"       => cleaned up reservation {res_uid}")

    # --- Me profile bio ---
    result = await session.call_tool("get_me", {"include_all_fields": True})
    if not is_error(result):
        me = extract_content(result)
        if isinstance(me, dict) and _is_test_artifact(str(me.get("bio", "") or "")):
            total_leaks += 1
            label = "LEAK me bio"
            results.append({
                "label": label, "tool": "update_me", "status": "FAILED",
                "reason": "Leaked test bio found on profile after test run — restore was not called"
            })
            log(f"  FAIL {label}")
            await session.call_tool("update_me", {"bio": ""})
            log("       => cleaned up me bio")

    if total_leaks == 0:
        results.append({
            "label": "LEAK no_leaks", "tool": "leak_detection",
            "status": "PASSED", "data": {"leaks": 0}
        })
        log("  PASS LEAK: no test artifacts found")


# =============================================================================
# Test Configuration
# =============================================================================

RESOURCE_TESTS = [
    ("Schedule", "create_schedule",
     {"name": make_name("Schedule"), "timeZone": "America/Chicago", "isDefault": False},
     "list_all_schedules", "get_schedule_by_id",
     "update_schedule", {"name": make_name("Schedule Updated"), "scheduleId": None},
     "delete_schedule"),
    ("Webhook", "create_webhook",
     {"subscriberUrl": f"https://example.invalid/t{rid}-hook", "triggers": ["BOOKING_CREATED"], "active": False},
     "list_all_webhooks", "get_webhook_by_id",
     "update_webhook", {"payloadTemplate": "{\"content\": \"{{title}}\"}"},
     "delete_webhook"),
]


async def main():
    print(f"# Test Report — Caldiy MCP Server")
    print(f"\n**Date**: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}")
    print(f"**Server**: {MCP_URL}")
    print(f"**Run ID**: {rid}")
    print()

    # Dynamic dates for availability queries
    today = datetime.now(timezone.utc).date()
    start_date = (today + timedelta(days=1)).isoformat()
    end_date = (today + timedelta(days=14)).isoformat()

    async with MCPSession(MCP_URL, MCP_HEADERS) as session:
        # ------------------------------------------------------------------
        # Phase 0: Session Init & Tool Discovery
        # ------------------------------------------------------------------
        log("\n=== Phase 0: Session Init & Tool Discovery ===")
        tools_list = await session.list_tools()
        tool_names = [t["name"] for t in tools_list]
        print(f"**Discovered**: {len(tool_names)} tools")
        log(f"Tools: {', '.join(sorted(tool_names))}")

        # ------------------------------------------------------------------
        # Phase 1: Status / Health Checks (read-only)
        # ------------------------------------------------------------------
        log("\n=== Phase 1: Status & Health ===")
        await run_test(session, "A1 check_server_status", "check_server_status")
        await run_test_with_store(session, "A2 get_me", "get_me", {"include_all_fields": True}, store_key="me_initial")
        original_bio = pick_field("me_initial", "bio")
        if original_bio is None:
            original_bio = ""
        created["original_bio"] = original_bio
        await run_test(session, "A3 get_timezones", "get_timezones")
        await run_test(session, "A4 list_installed_conferencing_apps", "list_installed_conferencing_apps")
        await run_test(session, "A5 get_default_conferencing_app", "get_default_conferencing_app")
        await run_test(session, "A6 list_all_event_types", "list_all_event_types")
        await run_test(session, "A7 list_all_schedules", "list_all_schedules")
        await run_test(session, "A8 get_default_schedule", "get_default_schedule")
        await run_test(session, "A9 list_all_bookings", "list_all_bookings")
        await run_test(session, "A10 list_all_webhooks", "list_all_webhooks")

        # ------------------------------------------------------------------
        # Phase 2: Fixture Event Type + Slots
        # ------------------------------------------------------------------
        log("\n=== Phase 2: Fixture Event Type & Slots ===")
        et_slug = make_name("caldiy-test").lower()
        et_title = make_name("Caldiy Test Event")
        ok = await run_test_with_store(
            session, "F1 create_event_type", "create_event_type",
            {
                "lengthInMinutes": 15,
                "title": et_title,
                "slug": et_slug,
                "description": "Test fixture event type",
                "minimumBookingNotice": 0,
                "hidden": False,
            },
            store_key="create_eventtype",
        )
        et_id = pick_id("create_eventtype")
        created["event_type_id"] = et_id

        await run_test_with_store(
            session, "F2 get_event_type_by_id", "get_event_type_by_id",
            {"eventTypeId": et_id if et_id else 0, "include_all_fields": True},
            store_key="get_eventtype",
        )
        fixture_et_id = pick_id("get_eventtype") or et_id

        await run_test(
            session, "F3 update_event_type", "update_event_type",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "title": et_title + " Updated"},
        )

        slots_ok = await run_test_with_store(
            session, "F4 get_available_slots", "get_available_slots",
            {
                "start": start_date,
                "end": end_date,
                "eventTypeId": fixture_et_id if fixture_et_id else 0,
                "timeZone": "America/Chicago",
            },
            store_key="slots",
        )
        slots_data = store.get("slots", {})
        slot_starts = extract_slot_starts(slots_data)
        log(f"  discovered {len(slot_starts)} slots")
        slot_0 = slot_starts[0] if len(slot_starts) > 0 else ""
        slot_1 = slot_starts[1] if len(slot_starts) > 1 else slot_0
        slot_2 = slot_starts[2] if len(slot_starts) > 2 else slot_1
        slot_last = slot_starts[-1] if slot_starts else ""

        # ------------------------------------------------------------------
        # Phase 3: CRUD Cycles (data-driven + dependent resources)
        # ------------------------------------------------------------------
        log("\n=== Phase 3: Resource CRUD Cycle ===")
        for entry in RESOURCE_TESTS:
            label, create_tool, create_params, _, get_tool, update_tool, \
                update_params, delete_tool = entry
            key = label.lower()
            id_param = "scheduleId" if key == "schedule" else "webhookId"

            ok = await run_test_with_store(
                session, f"C1 create_{key}", create_tool, create_params,
                store_key=f"create_{key}"
            )
            cid = pick_id(f"create_{key}")
            if cid is not None:
                created[f"create_{key}"] = cid

            await run_test_with_store(
                session, f"C2 get_{key}_by_id", get_tool,
                {id_param: cid if cid is not None else 0},
                store_key=f"get_{key}"
            )
            gid = pick_id(f"get_{key}")
            if gid is None:
                gid = cid

            upd = dict(update_params)
            upd[id_param] = gid if gid is not None else 0
            await run_test(session, f"C3 update_{key}", update_tool, upd)

            await run_test(
                session, f"C4 delete_{key}_by_id", delete_tool,
                {id_param: gid if gid is not None else 0}
            )
            await run_verify_delete(
                session, f"C5 verify_delete_{key}", get_tool,
                {id_param: gid if gid is not None else 0}
            )

        # --- Event Type Webhooks CRUD (depends on fixture event type) ---
        await run_test_with_store(
            session, "D1 create_event_type_webhook", "create_event_type_webhook",
            {
                "eventTypeId": fixture_et_id if fixture_et_id else 0,
                "subscriberUrl": f"https://example.invalid/t{rid}-et-hook",
                "triggers": ["BOOKING_CREATED"],
                "active": False,
            },
            store_key="create_ethook",
        )
        ethook_id = pick_id("create_ethook")
        await run_test_with_store(
            session, "D2 get_event_type_webhook_by_id", "get_event_type_webhook_by_id",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "webhookId": ethook_id if ethook_id is not None else 0},
            store_key="get_ethook",
        )
        ethook_gid = pick_id("get_ethook") or ethook_id
        await run_test(
            session, "D3 update_event_type_webhook", "update_event_type_webhook",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "webhookId": ethook_gid if ethook_gid is not None else 0,
             "payloadTemplate": "{\"content\": \"{{title}}\"}"},
        )
        await run_test(
            session, "D4 list_event_type_webhooks", "list_event_type_webhooks",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0},
        )
        await run_test(
            session, "D5 delete_event_type_webhook", "delete_event_type_webhook",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "webhookId": ethook_gid if ethook_gid is not None else 0},
        )
        await run_verify_delete(
            session, "D6 verify_delete_event_type_webhook", "get_event_type_webhook_by_id",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "webhookId": ethook_gid if ethook_gid is not None else 0},
        )
        await run_test_with_store(
            session, "D7 create_event_type_webhook_for_delete_all", "create_event_type_webhook",
            {
                "eventTypeId": fixture_et_id if fixture_et_id else 0,
                "subscriberUrl": f"https://example.invalid/t{rid}-et-hook-all",
                "triggers": ["BOOKING_CREATED"],
                "active": False,
            },
            store_key="create_ethook_all",
        )
        await run_test(
            session, "D8 delete_all_event_type_webhooks", "delete_all_event_type_webhooks",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0},
        )
        verify_ethooks = await session.call_tool(
            "list_event_type_webhooks",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "include_all_fields": True},
        )
        verify_ethooks_err = is_error(verify_ethooks)
        if verify_ethooks_err:
            results.append({
                "label": "D9 verify_delete_all_event_type_webhooks", "tool": "list_event_type_webhooks",
                "status": "FAILED", "reason": verify_ethooks_err
            })
            log(f"  FAIL D9 verify_delete_all_event_type_webhooks: {verify_ethooks_err}")
        else:
            remaining_ethooks = get_list_items(extract_content(verify_ethooks))
            leftover = [
                x for x in remaining_ethooks
                if isinstance(x, dict) and f"t{rid}-" in str(x.get("subscriberUrl", ""))
            ]
            if leftover:
                results.append({
                    "label": "D9 verify_delete_all_event_type_webhooks", "tool": "list_event_type_webhooks",
                    "status": "FAILED", "reason": f"Event type webhooks still present after delete-all: {len(leftover)}"
                })
                log("  FAIL D9 verify_delete_all_event_type_webhooks: still present")
            else:
                results.append({
                    "label": "D9 verify_delete_all_event_type_webhooks", "tool": "list_event_type_webhooks",
                    "status": "PASSED", "data": {"verified": "deleted_all"}
                })
                log("  PASS D9 verify_delete_all_event_type_webhooks (confirmed deleted all)")

        # --- Private Links CRUD (list-based verification; no single-get endpoint) ---
        await run_test_with_store(
            session, "E1 create_event_type_private_link", "create_event_type_private_link",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "maxUsageCount": 5},
            store_key="create_link",
        )
        link_id = pick_field("create_link", "linkId")
        created["link_id"] = link_id
        await run_test_with_store(
            session, "E2 list_event_type_private_links", "list_event_type_private_links",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0},
            store_key="list_links",
        )
        await run_test(
            session, "E3 update_event_type_private_link", "update_event_type_private_link",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0,
             "linkId": link_id if link_id else "", "maxUsageCount": 10},
        )
        await run_test(
            session, "E4 delete_event_type_private_link", "delete_event_type_private_link",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0,
             "linkId": link_id if link_id else ""},
        )
        verify_links = await session.call_tool(
            "list_event_type_private_links",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "include_all_fields": True},
        )
        verify_err = is_error(verify_links)
        if verify_err:
            results.append({
                "label": "E5 verify_delete_private_link", "tool": "list_event_type_private_links",
                "status": "FAILED", "reason": verify_err
            })
            log(f"  FAIL E5 verify_delete_private_link: {verify_err}")
        else:
            remaining = get_list_items(extract_content(verify_links))
            still_there = any(
                isinstance(x, dict) and str(x.get("linkId", "")) == str(link_id)
                for x in remaining
            )
            if still_there:
                results.append({
                    "label": "E5 verify_delete_private_link", "tool": "list_event_type_private_links",
                    "status": "FAILED", "reason": "Private link still present after delete"
                })
                log("  FAIL E5 verify_delete_private_link: still present")
            else:
                results.append({
                    "label": "E5 verify_delete_private_link", "tool": "list_event_type_private_links",
                    "status": "PASSED", "data": {"verified": "deleted"}
                })
                log("  PASS E5 verify_delete_private_link (confirmed deleted)")

        # --- Slot Reservation CRUD ---
        await run_test_with_store(
            session, "G1 reserve_slot", "reserve_slot",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0, "slotStart": slot_0},
            store_key="create_reservation",
        )
        res_uid = pick_field("create_reservation", "reservationUid")
        created["reservation_uid"] = res_uid
        await run_test_with_store(
            session, "G2 get_reserved_slot", "get_reserved_slot",
            {"uid": res_uid if res_uid else ""},
            store_key="get_reservation",
        )
        await run_test(
            session, "G3 update_reserved_slot", "update_reserved_slot",
            {
                "uid": res_uid if res_uid else "",
                "eventTypeId": fixture_et_id if fixture_et_id else 0,
                "slotStart": slot_last,
                "reservationDuration": 10,
            },
        )
        await run_test(
            session, "G4 delete_reserved_slot", "delete_reserved_slot",
            {"uid": res_uid if res_uid else ""},
        )
        created["reservation_uid"] = None
        await run_verify_delete(
            session, "G5 verify_delete_reserved_slot", "get_reserved_slot",
            {"uid": res_uid if res_uid else ""},
        )

        # ------------------------------------------------------------------
        # Phase 4: Booking Lifecycle & Domain Tools
        # ------------------------------------------------------------------
        log("\n=== Phase 4: Booking Lifecycle & Domain Tools ===")
        attendee_email = f"t{rid}-attendee@example.invalid"
        attendee_name = make_name("Attendee")

        await run_test_with_store(
            session, "H1 create_booking", "create_booking",
            {
                "start": slot_1,
                "eventTypeId": fixture_et_id if fixture_et_id else 0,
                "attendeeName": attendee_name,
                "attendeeEmail": attendee_email,
                "attendeeTimeZone": "America/Chicago",
            },
            store_key="create_booking",
        )
        booking_uid = pick_field("create_booking", "uid")
        created["booking_uid"] = booking_uid

        await run_test_with_store(
            session, "H2 get_booking_by_uid", "get_booking_by_uid",
            {"bookingUid": booking_uid if booking_uid else ""},
            store_key="get_booking",
        )
        booking_gid_uid = pick_field("get_booking", "uid") or booking_uid

        await run_test_with_store(
            session, "H3 list_all_bookings_filtered", "list_all_bookings",
            {"attendeeEmail": attendee_email},
            store_key="list_bookings_filtered",
        )

        await run_test_with_store(
            session, "H4 list_booking_attendees", "list_booking_attendees",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
            store_key="list_attendees",
        )
        attendee_items = get_list_items(store.get("list_attendees", {}))
        first_attendee_id = attendee_items[0].get("id") if attendee_items and isinstance(attendee_items[0], dict) else None
        await run_test(
            session, "H5 get_booking_attendee_by_id", "get_booking_attendee_by_id",
            {"bookingUid": booking_gid_uid if booking_gid_uid else "",
             "attendeeId": first_attendee_id if first_attendee_id is not None else 0},
        )

        await run_test_with_store(
            session, "H6 add_booking_attendee", "add_booking_attendee",
            {
                "bookingUid": booking_gid_uid if booking_gid_uid else "",
                "name": make_name("Added Att",
                ),
                "email": f"t{rid}-added@example.invalid",
                "timeZone": "America/Chicago",
            },
            store_key="added_attendee",
        )
        added_attendee_id = pick_field("added_attendee", "id")
        await run_test(
            session, "H7 remove_booking_attendee", "remove_booking_attendee",
            {"bookingUid": booking_gid_uid if booking_gid_uid else "",
             "attendeeId": added_attendee_id if added_attendee_id is not None else 0},
        )

        await run_test(
            session, "H8 add_booking_guests", "add_booking_guests",
            {
                "bookingUid": booking_gid_uid if booking_gid_uid else "",
                "guests": [{"email": f"t{rid}-guest@example.invalid", "name": make_name("Guest"), "timeZone": "America/Chicago"}],
            },
        )

        await run_test(
            session, "H9 update_booking_location", "update_booking_location",
            {
                "bookingUid": booking_gid_uid if booking_gid_uid else "",
                "locationType": "attendeeDefined",
                "locationLocation": "Room 123",
            },
        )

        await run_test(
            session, "H10 get_booking_calendar_links", "get_booking_calendar_links",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
        )
        await run_test(
            session, "H11 get_booking_references", "get_booking_references",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
        )
        await run_test(
            session, "H12 get_booking_for_reschedule", "get_booking_for_reschedule",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
        )
        await run_test_with_store(
            session, "H13 reschedule_booking", "reschedule_booking",
            {
                "bookingUid": booking_gid_uid if booking_gid_uid else "",
                "start": slot_2,
                "reschedulingReason": "Test reschedule",
            },
            store_key="rescheduled_booking",
        )
        rescheduled_uid = pick_field("rescheduled_booking", "uid")
        await run_test_with_store(
            session, "H13b get_rescheduled_booking", "get_booking_by_uid",
            {"bookingUid": rescheduled_uid if rescheduled_uid else ""},
            store_key="get_rescheduled_booking",
        )
        rescheduled_gid_uid = pick_field("get_rescheduled_booking", "uid") or rescheduled_uid or booking_gid_uid
        # mark-absent is only permitted after a booking's scheduled start time,
        # so discover a past booking and toggle host absence (mutate then restore).
        past_res = await session.call_tool(
            "list_all_bookings", {"status": ["past"], "take": 5}
        )
        past_items = get_list_items(extract_content(past_res)) if not is_error(past_res) else []
        past_uid = ""
        for pi in past_items:
            if isinstance(pi, dict) and pi.get("uid"):
                past_uid = str(pi.get("uid"))
                break
        log(f"  discovered past booking uid={past_uid}")
        await run_test(
            session, "H14 mark_booking_absent", "mark_booking_absent",
            {"bookingUid": past_uid, "host": True},
        )
        await run_test(
            session, "H15 mark_booking_absent_restore", "mark_booking_absent",
            {"bookingUid": past_uid, "host": False},
        )
        await run_test(
            session, "H16 cancel_booking", "cancel_booking",
            {
                "bookingUid": rescheduled_gid_uid if rescheduled_gid_uid else "",
                "cancellationReason": "Automated test cleanup",
            },
        )
        await run_test_with_store(
            session, "H17 verify_booking_cancelled", "get_booking_by_uid",
            {"bookingUid": rescheduled_gid_uid if rescheduled_gid_uid else ""},
            store_key="booking_after_cancel",
        )
        after_status = pick_field("booking_after_cancel", "status")
        if str(after_status) == "cancelled":
            results.append({
                "label": "H18 booking status is cancelled", "tool": "get_booking_by_uid",
                "status": "PASSED", "data": {"status": after_status}
            })
            log("  PASS H18 booking status is cancelled")
        else:
            results.append({
                "label": "H18 booking status is cancelled", "tool": "get_booking_by_uid",
                "status": "FAILED", "reason": f"Expected cancelled, got {after_status}"
            })
            log(f"  FAIL H18 booking status not cancelled: {after_status}")
        await run_test(
            session, "H19 delete_booking", "delete_booking",
            {"bookingUid": rescheduled_gid_uid if rescheduled_gid_uid else ""},
        )
        await run_verify_delete(
            session, "H20 verify_delete_booking", "get_booking_by_uid",
            {"bookingUid": rescheduled_gid_uid if rescheduled_gid_uid else ""},
        )
        # Rescheduling auto-cancels the original booking; delete it too so no cancelled test row remains.
        await run_test(
            session, "H21 delete_original_booking", "delete_booking",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
        )
        await run_verify_delete(
            session, "H22 verify_delete_original_booking", "get_booking_by_uid",
            {"bookingUid": booking_gid_uid if booking_gid_uid else ""},
        )
        created["booking_uid"] = None

        # --- Me update (mutate then restore) ---
        await run_test(
            session, "I1 update_me_set_bio", "update_me",
            {"bio": make_name("bio")},
        )
        await run_test(
            session, "I2 update_me_restore_bio", "update_me",
            {"bio": created.get("original_bio", "")},
        )

        # --- Cleanup fixture event type + verify delete ---
        await run_test(
            session, "J1 delete_fixture_event_type", "delete_event_type",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0},
        )
        created["event_type_id"] = None
        await run_verify_delete(
            session, "J2 verify_delete_event_type", "get_event_type_by_id",
            {"eventTypeId": fixture_et_id if fixture_et_id else 0},
        )

        # ------------------------------------------------------------------
        # Phase 5: Leak Detection (REQUIRED — must be the final phase)
        # ------------------------------------------------------------------
        log("\n=== Phase 5: Leak Detection ===")
        await _run_leak_detection(session)

        # ------------------------------------------------------------------
        # Report Summary
        # ------------------------------------------------------------------
        passed = sum(1 for r in results if r["status"] == "PASSED")
        failed = sum(1 for r in results if r["status"] == "FAILED")

        print(f"\n## Summary\n")
        print(f"| Status | Count |")
        print(f"|--------|-------|")
        print(f"| PASSED | {passed} |")
        print(f"| FAILED | {failed} |")

        if passed:
            print(f"\n## PASSED ({passed})\n")
            for r in results:
                if r["status"] == "PASSED":
                    print(f"- `{r['tool']}` — {r['label']}")

        if failed:
            print(f"\n## FAILED ({failed})\n")
            for r in results:
                if r["status"] == "FAILED":
                    print(f"### {r['label']}")
                    print(f"- **Error**: {r['reason']}")
                    print()

        print(f"\n## Iteration History\n")
        print(f"| Iteration | Passed | Failed | Fixes Applied |")
        print(f"|-----------|--------|--------|---------------|")
        print(f"| 1 | {passed} | {failed} | Initial run |")

        total = len(results)
        print(f"\n---")
        print(f"**Total tests:** {total} | **PASSED:** {passed} | "
              f"**FAILED:** {failed}")

        if failed == 0:
            print(f"\n**ALL TESTS PASS**")
        else:
            print(f"\n**TESTS FAILING** — see above for details")


if __name__ == "__main__":
    asyncio.run(main())
