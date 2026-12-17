import json
import os
import re
import datetime as dt
from typing import Any, Optional

import httpx


# =============================================================================
# Common Fields — post-response field filtering
# =============================================================================
#
# COMMON_FIELDS defines the "common case" field set for every resource type.
# When include_all_fields=False, _filter_fields() strips the response down
# to only these fields before returning to the caller.
# Filtering is ALWAYS done here, never via API query parameters.
#
# Deliberate exception: bookings keep start/end in the common set because
# they are the core scheduling payload of a booking.

COMMON_FIELDS: dict[str, set[str]] = {
    "me": {"id", "email", "name", "username", "timeZone", "defaultScheduleId"},
    "event_type": {"id", "title", "slug", "lengthInMinutes", "ownerId", "scheduleId", "hidden"},
    "event_type_private_link": {"linkId", "eventTypeId", "isExpired", "bookingUrl", "maxUsageCount"},
    "event_type_webhook": {"id", "subscriberUrl", "active", "triggers", "eventTypeId"},
    "booking": {"id", "uid", "title", "status", "start", "end", "eventTypeId"},
    "booking_attendee": {"id", "name", "email", "timeZone", "absent"},
    "schedule": {"id", "name", "ownerId", "timeZone", "isDefault"},
    "reservation": {
        "reservationUid", "eventTypeId", "slotStart", "slotEnd",
        "slotDuration", "reservationDuration", "reservationUntil",
    },
    "webhook": {"id", "subscriberUrl", "active", "triggers", "userId"},
    "conferencing_app": {"id", "appId", "type", "userId"},
    "timezone": {"city", "timezone"},
    "calendar_link": {"label", "link"},
    "booking_reference": {"id", "type", "eventUid"},
}


def _filter_fields(data: Any, common_set: set[str]) -> Any:
    """Filter a dict or list of dicts to only the common field set.
    Applied post-response — never touches the API request."""
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if k in common_set}
    if isinstance(data, list):
        return [_filter_fields(item, common_set) for item in data]
    return data


def _normalize_datetime(value: str) -> str:
    """Validate ISO 8601 datetime with explicit UTC offset and convert to UTC ISO 8601."""
    if re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?[+-]\d{2}:\d{2}$', value):
        parsed = dt.datetime.fromisoformat(value)
        parsed = parsed.astimezone(dt.timezone.utc)
        return parsed.strftime('%Y-%m-%dT%H:%M:%S+00:00')
    if re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', value):
        raise ValueError(
            f"Invalid datetime: {value}. Timezone offset is required. "
            "Must use format: 2026-06-22T15:00:00-04:00"
        )
    return value


def _denormalize_datetime(value: str) -> str:
    """Convert UTC storage format back to ISO 8601 with timezone offset."""
    if re.match(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$', value):
        parsed = dt.datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.strftime('%Y-%m-%dT%H:%M:%S+00:00')
    return value


def _denormalize_response(data: Any) -> Any:
    """Recursively convert UTC datetime strings in responses back to ISO 8601."""
    if isinstance(data, dict):
        return {k: _denormalize_response(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_denormalize_response(item) for item in data]
    if isinstance(data, str):
        return _denormalize_datetime(data)
    return data


def _clean_params(params: dict[str, Any]) -> dict[str, Any]:
    """Drop unset/empty query parameters."""
    out: dict[str, Any] = {}
    for k, v in params.items():
        if v is None or v == "" or v == 0 or v == [] or v is False:
            continue
        out[k] = v
    return out


# API versions pinned per resource (NestJS custom versioning via cal-api-version header)
VERSION_EVENT_TYPES = "2024-06-14"
VERSION_BOOKINGS = "2024-08-13"
VERSION_BOOKINGS_LEGACY = "2024-04-15"
VERSION_SCHEDULES = "2024-06-11"
VERSION_SLOTS = "2024-09-04"


class CaldiyClient:
    """Client for Caldiy API with auth passthrough."""

    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or os.getenv("CALDIY_BASE_URL", "")).rstrip("/")
        if not self.base_url:
            raise ValueError(
                "Caldiy URL required. Set CALDIY_BASE_URL env var or pass base_url."
            )

    def _get_headers(self, api_key: Optional[str] = None, api_version: Optional[str] = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if api_version:
            headers["cal-api-version"] = api_version
        return headers

    def _normalize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate datetime strings in a request payload."""
        return {
            k: _normalize_datetime(v) if isinstance(v, str) else v
            for k, v in payload.items()
        }

    def _prune_value(self, v: Any) -> Any:
        if isinstance(v, dict):
            nested = self._prune_create_payload(v)
            return nested
        return v

    def _prune_create_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Drop empty-string / zero / empty-list optional values on create payloads
        so API validators (e.g. @Min(1)) never reject unset sentinels.
        Booleans are always kept (False is meaningful). Nested dicts are pruned too."""
        out: dict[str, Any] = {}
        for k, v in payload.items():
            if v is None:
                continue
            if isinstance(v, str) and v == "":
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0:
                continue
            if isinstance(v, list) and len(v) == 0:
                continue
            if isinstance(v, dict):
                nested = self._prune_create_payload(v)
                if not nested:
                    continue
                out[k] = nested
                continue
            out[k] = v
        return out

    async def request(
        self,
        method: str,
        path: str,
        api_key: Optional[str] = None,
        api_version: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        url = f"{self.base_url}{path}"
        headers = self._get_headers(api_key, api_version)
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.request(method, url, headers=headers, **kwargs)
            if response.status_code >= 400:
                message = response.text
                try:
                    body = response.json()
                    err = body.get("error", {})
                    if isinstance(err, dict):
                        message = err.get("message", message)
                        details = err.get("details", {})
                        if isinstance(details, dict) and details.get("errors"):
                            message = message + " " + json.dumps(details["errors"])[:800]
                except Exception:
                    pass
                raise ValueError(f"HTTP {response.status_code}: {message}")
            if response.status_code == 204:
                return {}
            if response.headers.get("content-type", "").startswith("application/json"):
                return response.json()
            return {"text": response.text}

    async def get(self, path: str, api_key: Optional[str] = None, api_version: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("GET", path, api_key, api_version, **kwargs)

    async def post(self, path: str, api_key: Optional[str] = None, api_version: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("POST", path, api_key, api_version, **kwargs)

    async def put(self, path: str, api_key: Optional[str] = None, api_version: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("PUT", path, api_key, api_version, **kwargs)

    async def patch(self, path: str, api_key: Optional[str] = None, api_version: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, api_key, api_version, **kwargs)

    async def delete(self, path: str, api_key: Optional[str] = None, api_version: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, api_key, api_version, **kwargs)

    @staticmethod
    def _unwrap(response: Any) -> Any:
        """Unwrap the Caldiy {status, data} envelope, returning the data payload."""
        if isinstance(response, dict) and "status" in response and "data" in response:
            return response["data"]
        if isinstance(response, dict) and response.get("status") == "success" and "data" not in response:
            return {}
        return response

    # =========================================================================
    # System
    # =========================================================================

    async def check_server_status(self) -> Any:
        return await self.get("/health")

    # =========================================================================
    # Me
    # =========================================================================

    async def get_me(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(await self.get("/api/v2/me", api_key))
        if not isinstance(data, dict):
            return _denormalize_response(data)
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["me"])
        return _denormalize_response(data)

    async def update_me(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch("/api/v2/me", api_key, json=self._normalize_payload(payload))
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["me"])
        return _denormalize_response(data)

    # =========================================================================
    # Event Types (cal-api-version 2024-06-14)
    # =========================================================================

    async def list_all_event_types(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
        **filters: Any,
    ) -> Any:
        params = _clean_params(filters)
        data = self._unwrap(
            await self.get("/api/v2/event-types", api_key, VERSION_EVENT_TYPES, params=params or None)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type"])
        return _denormalize_response(data)

    async def get_event_type_by_id(
        self,
        eventTypeId: int,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/event-types/{eventTypeId}", api_key, VERSION_EVENT_TYPES)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type"])
        return _denormalize_response(data)

    async def create_event_type(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post("/api/v2/event-types", api_key, VERSION_EVENT_TYPES, json=clean)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type"])
        return _denormalize_response(data)

    async def update_event_type(
        self,
        eventTypeId: int,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/event-types/{eventTypeId}",
                api_key,
                VERSION_EVENT_TYPES,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type"])
        return _denormalize_response(data)

    async def delete_event_type(self, eventTypeId: int, api_key: Optional[str] = None) -> Any:
        return self._unwrap(
            await self.delete(f"/api/v2/event-types/{eventTypeId}", api_key, VERSION_EVENT_TYPES)
        )

    # =========================================================================
    # Event Type Private Links (UNVERSIONED controller — no cal-api-version header)
    # =========================================================================

    async def list_event_type_private_links(
        self,
        eventTypeId: int,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/event-types/{eventTypeId}/private-links", api_key)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_private_link"])
        return _denormalize_response(data)

    async def create_event_type_private_link(
        self,
        eventTypeId: int,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post(
                f"/api/v2/event-types/{eventTypeId}/private-links", api_key, json=clean
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_private_link"])
        return _denormalize_response(data)

    async def update_event_type_private_link(
        self,
        eventTypeId: int,
        linkId: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/event-types/{eventTypeId}/private-links/{linkId}",
                api_key,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_private_link"])
        return _denormalize_response(data)

    async def delete_event_type_private_link(
        self, eventTypeId: int, linkId: str, api_key: Optional[str] = None
    ) -> Any:
        return self._unwrap(
            await self.delete(
                f"/api/v2/event-types/{eventTypeId}/private-links/{linkId}", api_key
            )
        )

    # =========================================================================
    # Event Type Webhooks (API_VERSIONS_VALUES — any version, no header needed)
    # =========================================================================

    async def list_event_type_webhooks(
        self,
        eventTypeId: int,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/event-types/{eventTypeId}/webhooks", api_key)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_webhook"])
        return _denormalize_response(data)

    async def get_event_type_webhook_by_id(
        self,
        eventTypeId: int,
        webhookId: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/event-types/{eventTypeId}/webhooks/{webhookId}", api_key
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_webhook"])
        return _denormalize_response(data)

    async def create_event_type_webhook(
        self,
        eventTypeId: int,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post(
                f"/api/v2/event-types/{eventTypeId}/webhooks", api_key, json=clean
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_webhook"])
        return _denormalize_response(data)

    async def update_event_type_webhook(
        self,
        eventTypeId: int,
        webhookId: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/event-types/{eventTypeId}/webhooks/{webhookId}",
                api_key,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["event_type_webhook"])
        return _denormalize_response(data)

    async def delete_event_type_webhook(
        self, eventTypeId: int, webhookId: str, api_key: Optional[str] = None
    ) -> Any:
        return self._unwrap(
            await self.delete(
                f"/api/v2/event-types/{eventTypeId}/webhooks/{webhookId}", api_key
            )
        )

    async def delete_all_event_type_webhooks(
        self, eventTypeId: int, api_key: Optional[str] = None
    ) -> Any:
        return self._unwrap(
            await self.delete(f"/api/v2/event-types/{eventTypeId}/webhooks", api_key)
        )

    # =========================================================================
    # Bookings (cal-api-version 2024-08-13; legacy reschedule lookup 2024-04-15)
    # =========================================================================

    async def list_all_bookings(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
        **filters: Any,
    ) -> Any:
        params = _clean_params(filters)
        data = self._unwrap(
            await self.get("/api/v2/bookings", api_key, VERSION_BOOKINGS, params=params or None)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def get_booking_by_uid(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/bookings/{bookingUid}", api_key, VERSION_BOOKINGS)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def create_booking(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post("/api/v2/bookings", api_key, VERSION_BOOKINGS, json=clean)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def cancel_booking(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.post(
                f"/api/v2/bookings/{bookingUid}/cancel",
                api_key,
                VERSION_BOOKINGS,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def delete_booking(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
    ) -> Any:
        return self._unwrap(
            await self.delete(
                f"/api/v2/bookings/{bookingUid}", api_key, VERSION_BOOKINGS
            )
        )

    async def reschedule_booking(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.post(
                f"/api/v2/bookings/{bookingUid}/reschedule",
                api_key,
                VERSION_BOOKINGS,
                json=self._normalize_payload(self._prune_create_payload(payload)),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def get_booking_for_reschedule(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/bookings/{bookingUid}/reschedule", api_key, VERSION_BOOKINGS_LEGACY
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def mark_booking_absent(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.post(
                f"/api/v2/bookings/{bookingUid}/mark-absent",
                api_key,
                VERSION_BOOKINGS,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def list_booking_attendees(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/bookings/{bookingUid}/attendees", api_key, VERSION_BOOKINGS
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking_attendee"])
        return _denormalize_response(data)

    async def get_booking_attendee_by_id(
        self,
        bookingUid: str,
        attendeeId: int,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/bookings/{bookingUid}/attendees/{attendeeId}",
                api_key,
                VERSION_BOOKINGS,
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking_attendee"])
        return _denormalize_response(data)

    async def add_booking_attendee(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post(
                f"/api/v2/bookings/{bookingUid}/attendees",
                api_key,
                VERSION_BOOKINGS,
                json=clean,
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking_attendee"])
        return _denormalize_response(data)

    async def remove_booking_attendee(
        self, bookingUid: str, attendeeId: int, api_key: Optional[str] = None
    ) -> Any:
        return self._unwrap(
            await self.delete(
                f"/api/v2/bookings/{bookingUid}/attendees/{attendeeId}",
                api_key,
                VERSION_BOOKINGS,
            )
        )

    async def add_booking_guests(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.post(
                f"/api/v2/bookings/{bookingUid}/guests",
                api_key,
                VERSION_BOOKINGS,
                json=payload,
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def update_booking_location(
        self,
        bookingUid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/bookings/{bookingUid}/location",
                api_key,
                VERSION_BOOKINGS,
                json=payload,
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking"])
        return _denormalize_response(data)

    async def get_booking_calendar_links(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/bookings/{bookingUid}/calendar-links", api_key, VERSION_BOOKINGS
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["calendar_link"])
        return _denormalize_response(data)

    async def get_booking_references(
        self,
        bookingUid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(
                f"/api/v2/bookings/{bookingUid}/references", api_key, VERSION_BOOKINGS
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["booking_reference"])
        return _denormalize_response(data)

    # =========================================================================
    # Schedules (cal-api-version 2024-06-11)
    # =========================================================================

    async def list_all_schedules(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get("/api/v2/schedules", api_key, VERSION_SCHEDULES)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["schedule"])
        return _denormalize_response(data)

    async def get_schedule_by_id(
        self,
        scheduleId: int,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/schedules/{scheduleId}", api_key, VERSION_SCHEDULES)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["schedule"])
        return _denormalize_response(data)

    async def get_default_schedule(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get("/api/v2/schedules/default", api_key, VERSION_SCHEDULES)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["schedule"])
        return _denormalize_response(data)

    async def create_schedule(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.post(
                "/api/v2/schedules",
                api_key,
                VERSION_SCHEDULES,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["schedule"])
        return _denormalize_response(data)

    async def update_schedule(
        self,
        scheduleId: int,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/schedules/{scheduleId}",
                api_key,
                VERSION_SCHEDULES,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["schedule"])
        return _denormalize_response(data)

    async def delete_schedule(self, scheduleId: int, api_key: Optional[str] = None) -> Any:
        return self._unwrap(
            await self.delete(f"/api/v2/schedules/{scheduleId}", api_key, VERSION_SCHEDULES)
        )

    # =========================================================================
    # Slots & Reservations (cal-api-version 2024-09-04)
    # =========================================================================

    async def get_available_slots(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
        **filters: Any,
    ) -> Any:
        params = _clean_params(filters)
        data = self._unwrap(
            await self.get("/api/v2/slots", api_key, VERSION_SLOTS, params=params or None)
        )
        return _denormalize_response(data)

    async def reserve_slot(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post(
                "/api/v2/slots/reservations", api_key, VERSION_SLOTS, json=clean
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reservation"])
        return _denormalize_response(data)

    async def get_reserved_slot(
        self,
        uid: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/slots/reservations/{uid}", api_key, VERSION_SLOTS)
        )
        if data is None:
            raise ValueError(f"Reserved slot with uid={uid} was not found")
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reservation"])
        return _denormalize_response(data)

    async def update_reserved_slot(
        self,
        uid: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/slots/reservations/{uid}",
                api_key,
                VERSION_SLOTS,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["reservation"])
        return _denormalize_response(data)

    async def delete_reserved_slot(self, uid: str, api_key: Optional[str] = None) -> Any:
        return self._unwrap(
            await self.delete(f"/api/v2/slots/reservations/{uid}", api_key, VERSION_SLOTS)
        )

    # =========================================================================
    # Webhooks (API_VERSIONS_VALUES — any version)
    # =========================================================================

    async def list_all_webhooks(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
        skip: Optional[int] = None,
        take: Optional[int] = None,
    ) -> Any:
        params = _clean_params({"skip": skip, "take": take})
        data = self._unwrap(
            await self.get("/api/v2/webhooks", api_key, params=params or None)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["webhook"])
        return _denormalize_response(data)

    async def get_webhook_by_id(
        self,
        webhookId: str,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.get(f"/api/v2/webhooks/{webhookId}", api_key)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["webhook"])
        return _denormalize_response(data)

    async def create_webhook(
        self,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        clean = self._normalize_payload(self._prune_create_payload(payload))
        data = self._unwrap(
            await self.post("/api/v2/webhooks", api_key, json=clean)
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["webhook"])
        return _denormalize_response(data)

    async def update_webhook(
        self,
        webhookId: str,
        payload: dict[str, Any],
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(
            await self.patch(
                f"/api/v2/webhooks/{webhookId}",
                api_key,
                json=self._normalize_payload(payload),
            )
        )
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["webhook"])
        return _denormalize_response(data)

    async def delete_webhook(self, webhookId: str, api_key: Optional[str] = None) -> Any:
        return self._unwrap(await self.delete(f"/api/v2/webhooks/{webhookId}", api_key))

    # =========================================================================
    # Conferencing (API_VERSIONS_VALUES — any version)
    # =========================================================================

    async def list_installed_conferencing_apps(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(await self.get("/api/v2/conferencing", api_key))
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["conferencing_app"])
        return _denormalize_response(data)

    async def get_default_conferencing_app(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(await self.get("/api/v2/conferencing/default", api_key))
        return _denormalize_response(data)

    # =========================================================================
    # Timezones (API_VERSIONS_VALUES — any version)
    # =========================================================================

    async def get_timezones(
        self,
        api_key: Optional[str] = None,
        include_all_fields: bool = False,
    ) -> Any:
        data = self._unwrap(await self.get("/api/v2/timezones", api_key))
        if not include_all_fields:
            data = _filter_fields(data, COMMON_FIELDS["timezone"])
        return _denormalize_response(data)
