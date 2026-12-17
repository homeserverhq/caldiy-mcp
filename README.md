# Caldiy MCP Multitenant Proxy Server

This repository contains a Model Context Protocol (MCP) server that acts
as a secure, multi-tenant proxy between an AI Assistant and the
Caldiy backend API. It exposes **53 MCP tools** covering **10 resource domains** with event type, schedule, booking, webhook, private link, slot reservation, and user profile management.

## ✨ Features

- **🔑 Identity Passthrough** — Extracts the `Authorization: Bearer <token>`
  header from incoming HTTP requests and forwards it to the Caldiy
  API without server-side authentication.
- **👥 Multi-Tenancy** — Uses Python `contextvars` to maintain thread-safe
  user identity isolation, ensuring all AI-driven actions are scoped to
  the authenticated user's permissions.
- **📊 Full Caldiy Coverage** — 53 tools mapped to Caldiy
  API endpoints across 10 resource domains.
- **⚡ TOON Optimization** — Bulk list responses are automatically compressed
  using TOON (Token-Optimized Object Notation) to reduce token consumption
  and maximize context window efficiency.
- **🚀 Efficient Gets** — GET responses return only commonly used fields by
  default. Full objects are available via an `include_all_fields` flag.
- **🧪 Comprehensive Testing** — 71 automated tests covering all tool domains,
  run via the test runner pipeline.
- **🏷️ Tool Annotations** — All tools expose standard MCP ToolAnnotations hints
  (readOnlyHint, destructiveHint, idempotentHint, openWorldHint). The tags field carries
  grouping metadata (basic/primary/advanced + caldiy).

## 🔧 Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `CALDIY_BASE_URL` | Yes | Docker-internal URL of the Caldiy API (e.g. `http://caldiy-api:80`) |
| `MCP_SERVER_PORT` | Yes | Port number the MCP server listens on |
| `ALLOW_ALL_AGGREGATE` | No | When `true`, aggregate listing tools honor the `include_all_fields` parameter. When `false` (default), the parameter is silently forced to `False` for aggregate list operations. |
| `IS_STATEFUL` | No | When `true`, uses stateful Streamable HTTP with session tracking. When `false` (default), uses stateless mode. |

## 📦 Installation & Local Development

1. Ensure you have Python 3.12+ installed.
2. Install dependencies:
   ```bash
   pip install fastmcp httpx pydantic uvicorn toon-mcp-server
   ```
3. Run the server:
   ```bash
   export CALDIY_BASE_URL=http://caldiy-api:80
   export MCP_SERVER_PORT=80
   python -m src.main
   ```

## 🐳 Docker Deployment

Build and run the server using Docker:

```bash
docker build -t caldiy-mcp:latest .
docker run -d --name caldiy-mcp \
    -e CALDIY_BASE_URL="http://caldiy-api:80" \
    -e MCP_SERVER_PORT=80 \
    caldiy-mcp:latest
```

The MCP server serves at `http://caldiy-mcp:80/mcp` (Streamable HTTP).

## ⚠️ Important Notes

- **📋 `include_all_fields`** — The `include_all_fields` parameter (available on all `get_*` and `list_*` tools) controls whether all available fields are included in responses. Defaults to `False` for performance; set to `True` only when additional fields are needed.
- **🔒 `ALLOW_ALL_AGGREGATE`** — Controls whether aggregate listing tools respect the `include_all_fields` parameter. When set to `false` (default), all aggregate list operations silently return only default fields regardless of the caller's request.
- **⚡ TOON Compression** — All bulk list responses are automatically compressed using TOON (Token-Optimized Object Notation) to reduce token consumption by 30-60%.
- **📝 Required Fields & Defaults** — Each `create_*` tool requires specific key fields (e.g. `title` and `slug` for event types). All other fields default to empty strings or reasonable values.

## 🛠️ API Tool Mapping

The server implements 53 MCP tools organized into the following categories:

### 📅 Event Types (5 tools)
- `list_all_event_types` — List event types visible to the authenticated user
- `get_event_type_by_id` — Get a single event type by ID
- `create_event_type` — Create a new event type
- `update_event_type` — Update an existing event type
- `delete_event_type` — Delete an event type by ID

### 🔗 Event Type Private Links (4 tools)
- `list_event_type_private_links` — List private links for an event type
- `create_event_type_private_link` — Create a new private link for an event type
- `update_event_type_private_link` — Update a private link for an event type
- `delete_event_type_private_link` — Delete a private link for an event type

### 🪝 Event Type Webhooks (6 tools)
- `list_event_type_webhooks` — List webhooks attached to an event type
- `get_event_type_webhook_by_id` — Get a single event-type webhook by ID
- `create_event_type_webhook` — Create a new event-type webhook
- `update_event_type_webhook` — Update an event-type webhook
- `delete_event_type_webhook` — Delete a single event-type webhook
- `delete_all_event_type_webhooks` — Delete all webhooks attached to an event type

### 🗓️ Bookings (16 tools)
- `list_all_bookings` — List bookings with optional filters
- `get_booking_by_uid` — Get a single booking by uid
- `create_booking` — Create a new booking
- `cancel_booking` — Cancel a booking by uid
- `delete_booking` — Permanently delete a cancelled booking by uid
- `reschedule_booking` — Reschedule a booking to a new start time
- `get_booking_for_reschedule` — Get a booking's reschedule information
- `mark_booking_absent` — Mark a host or attendees as absent for a booking
- `list_booking_attendees` — List all attendees for a booking
- `get_booking_attendee_by_id` — Get a single attendee for a booking
- `add_booking_attendee` — Add an attendee to a booking
- `remove_booking_attendee` — Remove an attendee from a booking
- `add_booking_guests` — Add guests to a booking
- `update_booking_location` — Update the location of a booking
- `get_booking_calendar_links` — Get calendar links for a booking
- `get_booking_references` — Get references for a booking

### 🗂️ Schedules (6 tools)
- `list_all_schedules` — List all schedules for the authenticated user
- `get_schedule_by_id` — Get a single schedule by ID
- `get_default_schedule` — Get the authenticated user's default schedule
- `create_schedule` — Create a new schedule
- `update_schedule` — Update an existing schedule
- `delete_schedule` — Delete a schedule by ID

### ⏰ Slots & Reservations (5 tools)
- `get_available_slots` — Get available slots for an event type
- `reserve_slot` — Reserve a slot
- `get_reserved_slot` — Get a reserved slot by uid
- `update_reserved_slot` — Update a reserved slot
- `delete_reserved_slot` — Delete a reserved slot by uid

### 🪝 Webhooks (5 tools)
- `list_all_webhooks` — List all webhooks for the authenticated user
- `get_webhook_by_id` — Get a single webhook by ID
- `create_webhook` — Create a new webhook
- `update_webhook` — Update a webhook
- `delete_webhook` — Delete a webhook by ID

### 👤 Me (2 tools)
- `get_me` — Get the authenticated user's profile
- `update_me` — Update the authenticated user's profile

### 📹 Conferencing (2 tools)
- `list_installed_conferencing_apps` — List installed conferencing apps
- `get_default_conferencing_app` — Get the default conferencing app

### 🛠️ System (2 tools)
- `get_timezones` — List available timezones
- `check_server_status` — Check system status
