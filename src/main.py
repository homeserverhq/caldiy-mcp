import os
import sys
from contextvars import ContextVar
from typing import Any, Optional

from fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from toon_mcp import json_to_toon

from .client import CaldiyClient

# Context variable to store the current user's token
_current_user_token: ContextVar[Optional[str]] = ContextVar(
    "current_user_token", default=None
)


class AuthMiddleware:
    """ASGI middleware to extract Authorization header and set context variable."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            auth_header = headers.get(b"authorization", b"").decode()
            if auth_header.startswith("Bearer "):
                token = auth_header[7:]
                _current_user_token.set(token)
        await self.app(scope, receive, send)


# Initialize MCP server
mcp = FastMCP("Caldiy-mcp-server")

# Initialize client (URL from env)
_client: Optional[CaldiyClient] = None

ALLOW_ALL_AGGREGATE = os.getenv("ALLOW_ALL_AGGREGATE", "false").lower() in ("true", "1", "yes")
IS_STATEFUL = os.getenv("IS_STATEFUL", "false").lower() in ("true", "1", "yes")


def get_client() -> CaldiyClient:
    global _client
    if _client is None:
        _client = CaldiyClient()
    return _client


def get_user_token() -> Optional[str]:
    """Get the current user's token from context (set by AuthMiddleware)."""
    return _current_user_token.get()


# =============================================================================
# Pydantic Contract Models
# =============================================================================
# Models are internal contracts between tools and the client. They are never
# exposed as a single tool parameter; tools use individual keyword arguments
# (Pydantic models are used only for lists of structured objects).


class CreateEventTypeParam(BaseModel):
    lengthInMinutes: int
    title: str
    slug: str
    description: str = ""
    disableGuests: bool = False
    slotInterval: int = 0
    minimumBookingNotice: int = 0
    beforeEventBuffer: int = 0
    afterEventBuffer: int = 0
    scheduleId: int = 0
    onlyShowFirstAvailableSlot: bool = False
    offsetStart: int = 0
    requiresBookerEmailVerification: bool = False
    hideCalendarNotes: bool = False
    lockTimeZoneToggleOnBookingPage: bool = False
    successRedirectUrl: str = ""
    useDestinationCalendarEmail: bool = False
    hideCalendarEventDetails: bool = False
    hideOrganizerEmail: bool = False
    hidden: bool = False
    bookingRequiresAuthentication: bool = False
    allowReschedulingPastBookings: bool = False
    allowReschedulingCancelledBookings: bool = False
    showOptimizedSlots: bool = False
    interfaceLanguage: str = ""
    customName: str = ""
    lengthInMinutesOptions: list[int] = Field(default_factory=list)


class UpdateEventTypeParam(BaseModel):
    lengthInMinutes: Optional[int] = None
    title: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    disableGuests: Optional[bool] = None
    slotInterval: Optional[int] = None
    minimumBookingNotice: Optional[int] = None
    beforeEventBuffer: Optional[int] = None
    afterEventBuffer: Optional[int] = None
    scheduleId: Optional[int] = None
    onlyShowFirstAvailableSlot: Optional[bool] = None
    offsetStart: Optional[int] = None
    requiresBookerEmailVerification: Optional[bool] = None
    hideCalendarNotes: Optional[bool] = None
    lockTimeZoneToggleOnBookingPage: Optional[bool] = None
    successRedirectUrl: Optional[str] = None
    useDestinationCalendarEmail: Optional[bool] = None
    hideCalendarEventDetails: Optional[bool] = None
    hideOrganizerEmail: Optional[bool] = None
    hidden: Optional[bool] = None
    bookingRequiresAuthentication: Optional[bool] = None
    allowReschedulingPastBookings: Optional[bool] = None
    allowReschedulingCancelledBookings: Optional[bool] = None
    showOptimizedSlots: Optional[bool] = None
    interfaceLanguage: Optional[str] = None
    customName: Optional[str] = None
    lengthInMinutesOptions: Optional[list[int]] = None


class CreatePrivateLinkParam(BaseModel):
    expiresAt: str = ""
    maxUsageCount: int = 0


class UpdatePrivateLinkParam(BaseModel):
    expiresAt: Optional[str] = None
    maxUsageCount: Optional[int] = None


class CreateWebhookParam(BaseModel):
    subscriberUrl: str
    triggers: list[str]
    active: bool = True
    payloadTemplate: str = ""
    secret: str = ""


class UpdateWebhookParam(BaseModel):
    subscriberUrl: Optional[str] = None
    triggers: Optional[list[str]] = None
    active: Optional[bool] = None
    payloadTemplate: Optional[str] = None
    secret: Optional[str] = None


class ScheduleAvailability(BaseModel):
    """Availability window for a schedule. Fields: days (list of weekday names), startTime (HH:MM), endTime (HH:MM)."""

    days: list[str] = Field(description="Weekday names, e.g. ['Monday', 'Tuesday']")
    startTime: str = Field(description="Start time in HH:MM 24-hour format, e.g. '09:00'")
    endTime: str = Field(description="End time in HH:MM 24-hour format, e.g. '17:00'")


class ScheduleOverride(BaseModel):
    """Date-specific override for a schedule. Fields: date (YYYY-MM-DD), startTime (HH:MM), endTime (HH:MM)."""

    date: str = Field(description="Date in YYYY-MM-DD format, e.g. '2026-06-22'")
    startTime: str = Field(description="Start time in HH:MM 24-hour format, e.g. '12:00'")
    endTime: str = Field(description="End time in HH:MM 24-hour format, e.g. '14:00'")


class CreateScheduleParam(BaseModel):
    name: str
    timeZone: str
    isDefault: bool
    availability: Optional[list[ScheduleAvailability]] = None
    overrides: Optional[list[ScheduleOverride]] = None


class UpdateScheduleParam(BaseModel):
    name: Optional[str] = None
    timeZone: Optional[str] = None
    isDefault: Optional[bool] = None
    availability: Optional[list[ScheduleAvailability]] = None
    overrides: Optional[list[ScheduleOverride]] = None


class BookingAttendeeParam(BaseModel):
    name: str
    email: str
    timeZone: str
    phoneNumber: str = ""
    language: str = ""


class CreateBookingParam(BaseModel):
    start: str
    eventTypeId: int
    attendee: BookingAttendeeParam
    guests: list[str] = Field(default_factory=list)
    meetingUrl: str = ""
    location: str = ""
    lengthInMinutes: int = 0
    emailVerificationCode: str = ""
    rrHostSubsetIds: list[int] = Field(default_factory=list)


class CancelBookingParam(BaseModel):
    cancellationReason: str = ""
    cancelSubsequentBookings: bool = False


class RescheduleBookingParam(BaseModel):
    start: str
    rescheduledBy: str = ""
    reschedulingReason: str = ""
    emailVerificationCode: str = ""
    rrHostSubsetIds: list[int] = Field(default_factory=list)


class BookingGuest(BaseModel):
    """Guest object. Fields: email (required), name, timeZone, phoneNumber, language."""

    email: str = Field(description="Email of the guest")
    name: str = Field(default="", description="Name of the guest")
    timeZone: str = Field(default="", description="IANA time zone, e.g. 'America/Chicago'")
    phoneNumber: str = Field(default="", description="Phone number in international format")
    language: str = Field(default="", description="Language code, e.g. 'en'")


class MarkAbsentAttendee(BaseModel):
    """Attendee absence marker. Fields: email (required), absent (boolean)."""

    email: str = Field(description="Email of the attendee")
    absent: bool = Field(description="Whether the attendee was absent")


class UpdateBookingLocationParam(BaseModel):
    type: str
    address: str = ""
    link: str = ""
    phone: str = ""
    integration: str = ""
    location: str = ""


# =============================================================================
# System Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Check Server Status", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def check_server_status(
    ctx: Context = None,
) -> dict[str, Any]:
    """Check that the Caldiy backend API is reachable."""
    data = await get_client().check_server_status()
    return {"status": "ok", "health": data}


# =============================================================================
# Me Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Me", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_me(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get the authenticated user's profile.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_me(
        get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Update Me", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_me(
    email: str = None,
    name: str = None,
    timeFormat: int = None,
    defaultScheduleId: int = None,
    weekStart: str = None,
    timeZone: str = None,
    locale: str = None,
    avatarUrl: str = None,
    bio: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update the authenticated user's profile.

    Args:
        email: New email address.
        name: New display name.
        timeFormat: Time format preference (12 or 24).
        defaultScheduleId: ID of the default schedule.
        weekStart: Day the week starts on (e.g. Sunday, Monday).
        timeZone: IANA time zone (e.g. America/Chicago).
        locale: Locale code (e.g. en).
        avatarUrl: URL of the avatar image.
        bio: Short biography text.
    """
    payload = {
        k: v for k, v in {
            "email": email,
            "name": name,
            "timeFormat": timeFormat,
            "defaultScheduleId": defaultScheduleId,
            "weekStart": weekStart,
            "timeZone": timeZone,
            "locale": locale,
            "avatarUrl": avatarUrl,
            "bio": bio,
        }.items() if v is not None
    }
    return await get_client().update_me(
        payload, get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE
    )


# =============================================================================
# Event Type Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="List All Event Types", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_event_types(
    username: str = "",
    eventSlug: str = "",
    usernames: list[str] = [],
    orgSlug: str = "",
    orgId: int = 0,
    sortCreatedAt: str = "",
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List event types visible to the authenticated user.

    Args:
        username: Filter by a single owner username.
        eventSlug: Filter by event type slug.
        usernames: Filter by multiple owner usernames.
        orgSlug: Filter by organization slug.
        orgId: Filter by organization ID.
        sortCreatedAt: Order by creation date ("asc" or "desc").
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_all_event_types(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        username=username,
        eventSlug=eventSlug,
        usernames=usernames,
        orgSlug=orgSlug,
        orgId=orgId,
        sortCreatedAt=sortCreatedAt,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Event Type By Id", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_event_type_by_id(
    eventTypeId: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single event type by its ID.

    Args:
        eventTypeId: The unique ID of the event type.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_event_type_by_id(
        eventTypeId, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Create Event Type", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_event_type(
    lengthInMinutes: int,
    title: str,
    slug: str,
    description: str = "",
    disableGuests: bool = False,
    slotInterval: int = 0,
    minimumBookingNotice: int = 0,
    beforeEventBuffer: int = 0,
    afterEventBuffer: int = 0,
    scheduleId: int = 0,
    onlyShowFirstAvailableSlot: bool = False,
    offsetStart: int = 0,
    requiresBookerEmailVerification: bool = False,
    hideCalendarNotes: bool = False,
    lockTimeZoneToggleOnBookingPage: bool = False,
    successRedirectUrl: str = "",
    useDestinationCalendarEmail: bool = False,
    hideCalendarEventDetails: bool = False,
    hideOrganizerEmail: bool = False,
    hidden: bool = False,
    bookingRequiresAuthentication: bool = False,
    allowReschedulingPastBookings: bool = False,
    allowReschedulingCancelledBookings: bool = False,
    showOptimizedSlots: bool = False,
    interfaceLanguage: str = "",
    customName: str = "",
    lengthInMinutesOptions: list[int] = [],
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new event type for the authenticated user.

    Args:
        lengthInMinutes: Meeting length in minutes.
        title: Title of the event type.
        slug: URL slug for the event type.
        description: Description of the event type.
        disableGuests: Whether guests are disabled.
        slotInterval: Slot interval in minutes (0 = default).
        minimumBookingNotice: Minimum booking notice in minutes.
        beforeEventBuffer: Buffer before the event in minutes.
        afterEventBuffer: Buffer after the event in minutes.
        scheduleId: ID of the schedule to use (0 = default schedule).
        onlyShowFirstAvailableSlot: Only show the first available slot.
        offsetStart: Offset start in minutes.
        requiresBookerEmailVerification: Require booker email verification.
        hideCalendarNotes: Hide calendar notes.
        lockTimeZoneToggleOnBookingPage: Lock time zone toggle on booking page.
        successRedirectUrl: Redirect URL after successful booking.
        useDestinationCalendarEmail: Use destination calendar email.
        hideCalendarEventDetails: Hide calendar event details.
        hideOrganizerEmail: Hide organizer email.
        hidden: Hide event type from listings.
        bookingRequiresAuthentication: Require authentication to book.
        allowReschedulingPastBookings: Allow rescheduling past bookings.
        allowReschedulingCancelledBookings: Allow rescheduling cancelled bookings.
        showOptimizedSlots: Show optimized slots.
        interfaceLanguage: Interface language code.
        customName: Custom name for the event type.
        lengthInMinutesOptions: Multiple selectable durations in minutes.
    """
    params = CreateEventTypeParam(
        lengthInMinutes=lengthInMinutes,
        title=title,
        slug=slug,
        description=description,
        disableGuests=disableGuests,
        slotInterval=slotInterval,
        minimumBookingNotice=minimumBookingNotice,
        beforeEventBuffer=beforeEventBuffer,
        afterEventBuffer=afterEventBuffer,
        scheduleId=scheduleId,
        onlyShowFirstAvailableSlot=onlyShowFirstAvailableSlot,
        offsetStart=offsetStart,
        requiresBookerEmailVerification=requiresBookerEmailVerification,
        hideCalendarNotes=hideCalendarNotes,
        lockTimeZoneToggleOnBookingPage=lockTimeZoneToggleOnBookingPage,
        successRedirectUrl=successRedirectUrl,
        useDestinationCalendarEmail=useDestinationCalendarEmail,
        hideCalendarEventDetails=hideCalendarEventDetails,
        hideOrganizerEmail=hideOrganizerEmail,
        hidden=hidden,
        bookingRequiresAuthentication=bookingRequiresAuthentication,
        allowReschedulingPastBookings=allowReschedulingPastBookings,
        allowReschedulingCancelledBookings=allowReschedulingCancelledBookings,
        showOptimizedSlots=showOptimizedSlots,
        interfaceLanguage=interfaceLanguage,
        customName=customName,
        lengthInMinutesOptions=lengthInMinutesOptions,
    )
    return await get_client().create_event_type(
        params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Update Event Type", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_event_type(
    eventTypeId: int,
    lengthInMinutes: int = None,
    title: str = None,
    slug: str = None,
    description: str = None,
    disableGuests: bool = None,
    slotInterval: int = None,
    minimumBookingNotice: int = None,
    beforeEventBuffer: int = None,
    afterEventBuffer: int = None,
    scheduleId: int = None,
    onlyShowFirstAvailableSlot: bool = None,
    offsetStart: int = None,
    requiresBookerEmailVerification: bool = None,
    hideCalendarNotes: bool = None,
    lockTimeZoneToggleOnBookingPage: bool = None,
    successRedirectUrl: str = None,
    useDestinationCalendarEmail: bool = None,
    hideCalendarEventDetails: bool = None,
    hideOrganizerEmail: bool = None,
    hidden: bool = None,
    bookingRequiresAuthentication: bool = None,
    allowReschedulingPastBookings: bool = None,
    allowReschedulingCancelledBookings: bool = None,
    showOptimizedSlots: bool = None,
    interfaceLanguage: str = None,
    customName: str = None,
    lengthInMinutesOptions: list[int] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing event type.

    Args:
        eventTypeId: The unique ID of the event type to update.
        lengthInMinutes: Meeting length in minutes.
        title: Title of the event type.
        slug: URL slug for the event type.
        description: Description of the event type.
        disableGuests: Whether guests are disabled.
        slotInterval: Slot interval in minutes.
        minimumBookingNotice: Minimum booking notice in minutes.
        beforeEventBuffer: Buffer before the event in minutes.
        afterEventBuffer: Buffer after the event in minutes.
        scheduleId: ID of the schedule to use.
        onlyShowFirstAvailableSlot: Only show the first available slot.
        offsetStart: Offset start in minutes.
        requiresBookerEmailVerification: Require booker email verification.
        hideCalendarNotes: Hide calendar notes.
        lockTimeZoneToggleOnBookingPage: Lock time zone toggle on booking page.
        successRedirectUrl: Redirect URL after successful booking.
        useDestinationCalendarEmail: Use destination calendar email.
        hideCalendarEventDetails: Hide calendar event details.
        hideOrganizerEmail: Hide organizer email.
        hidden: Hide event type from listings.
        bookingRequiresAuthentication: Require authentication to book.
        allowReschedulingPastBookings: Allow rescheduling past bookings.
        allowReschedulingCancelledBookings: Allow rescheduling cancelled bookings.
        showOptimizedSlots: Show optimized slots.
        interfaceLanguage: Interface language code.
        customName: Custom name for the event type.
        lengthInMinutesOptions: Multiple selectable durations in minutes.
    """
    params = UpdateEventTypeParam(
        lengthInMinutes=lengthInMinutes,
        title=title,
        slug=slug,
        description=description,
        disableGuests=disableGuests,
        slotInterval=slotInterval,
        minimumBookingNotice=minimumBookingNotice,
        beforeEventBuffer=beforeEventBuffer,
        afterEventBuffer=afterEventBuffer,
        scheduleId=scheduleId,
        onlyShowFirstAvailableSlot=onlyShowFirstAvailableSlot,
        offsetStart=offsetStart,
        requiresBookerEmailVerification=requiresBookerEmailVerification,
        hideCalendarNotes=hideCalendarNotes,
        lockTimeZoneToggleOnBookingPage=lockTimeZoneToggleOnBookingPage,
        successRedirectUrl=successRedirectUrl,
        useDestinationCalendarEmail=useDestinationCalendarEmail,
        hideCalendarEventDetails=hideCalendarEventDetails,
        hideOrganizerEmail=hideOrganizerEmail,
        hidden=hidden,
        bookingRequiresAuthentication=bookingRequiresAuthentication,
        allowReschedulingPastBookings=allowReschedulingPastBookings,
        allowReschedulingCancelledBookings=allowReschedulingCancelledBookings,
        showOptimizedSlots=showOptimizedSlots,
        interfaceLanguage=interfaceLanguage,
        customName=customName,
        lengthInMinutesOptions=lengthInMinutesOptions,
    )
    return await get_client().update_event_type(
        eventTypeId, params.model_dump(exclude_unset=True, exclude_none=True),
        get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Delete Event Type", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_event_type(
    eventTypeId: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete an event type by its ID.

    Args:
        eventTypeId: The unique ID of the event type to delete.
    """
    await get_client().delete_event_type(eventTypeId, get_user_token())
    return {"deleted": True, "eventTypeId": eventTypeId}


# =============================================================================
# Event Type Private Links Tools
# =============================================================================


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="List Event Type Private Links", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_event_type_private_links(
    eventTypeId: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List private links for an event type.

    Args:
        eventTypeId: The unique ID of the event type.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_event_type_private_links(
        eventTypeId, get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Create Event Type Private Link", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_event_type_private_link(
    eventTypeId: int,
    expiresAt: str = "",
    maxUsageCount: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a private link for an event type. Provide exactly one of expiresAt or maxUsageCount.

    Args:
        eventTypeId: The unique ID of the event type.
        expiresAt: Expiration datetime for time-based links. ISO 8601 format (2026-06-22T15:00:00-04:00).
        maxUsageCount: Maximum number of uses for usage-based links.
    """
    if bool(expiresAt) == bool(maxUsageCount):
        raise ValueError("Provide exactly one of expiresAt or maxUsageCount")
    params = CreatePrivateLinkParam(expiresAt=expiresAt, maxUsageCount=maxUsageCount)
    return await get_client().create_event_type_private_link(
        eventTypeId, params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Update Event Type Private Link", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_event_type_private_link(
    eventTypeId: int,
    linkId: str,
    expiresAt: str = None,
    maxUsageCount: int = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update a private link for an event type.

    Args:
        eventTypeId: The unique ID of the event type.
        linkId: The private link identifier (hash string).
        expiresAt: New expiration datetime. ISO 8601 format (2026-06-22T15:00:00-04:00).
        maxUsageCount: New maximum usage count.
    """
    params = UpdatePrivateLinkParam(expiresAt=expiresAt, maxUsageCount=maxUsageCount)
    return await get_client().update_event_type_private_link(
        eventTypeId, linkId, params.model_dump(exclude_unset=True, exclude_none=True),
        get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Delete Event Type Private Link", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_event_type_private_link(
    eventTypeId: int,
    linkId: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a private link from an event type.

    Args:
        eventTypeId: The unique ID of the event type.
        linkId: The private link identifier (hash string) to delete.
    """
    await get_client().delete_event_type_private_link(eventTypeId, linkId, get_user_token())
    return {"deleted": True, "eventTypeId": eventTypeId, "linkId": linkId}


# =============================================================================
# Event Type Webhook Tools
# =============================================================================


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="List Event Type Webhooks", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_event_type_webhooks(
    eventTypeId: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List webhooks attached to an event type.

    Args:
        eventTypeId: The unique ID of the event type.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_event_type_webhooks(
        eventTypeId, get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Event Type Webhook By Id", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_event_type_webhook_by_id(
    eventTypeId: int,
    webhookId: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single event-type webhook by ID.

    Args:
        eventTypeId: The unique ID of the event type.
        webhookId: The unique ID of the webhook.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_event_type_webhook_by_id(
        eventTypeId, webhookId, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Create Event Type Webhook", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_event_type_webhook(
    eventTypeId: int,
    subscriberUrl: str,
    triggers: list[str],
    active: bool = True,
    payloadTemplate: str = "",
    secret: str = "",
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a webhook for an event type.

    Args:
        eventTypeId: The unique ID of the event type.
        subscriberUrl: URL that will receive webhook payloads.
        triggers: List of webhook trigger event names (e.g. ["BOOKING_CREATED", "BOOKING_CANCELLED"]).
        active: Whether the webhook is active.
        payloadTemplate: JSON template string for the payload.
        secret: Optional secret used to sign webhook requests.
    """
    params = CreateWebhookParam(
        subscriberUrl=subscriberUrl, triggers=triggers, active=active,
        payloadTemplate=payloadTemplate, secret=secret,
    )
    return await get_client().create_event_type_webhook(
        eventTypeId, params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Update Event Type Webhook", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_event_type_webhook(
    eventTypeId: int,
    webhookId: str,
    subscriberUrl: str = None,
    triggers: list[str] = None,
    active: bool = None,
    payloadTemplate: str = None,
    secret: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an event-type webhook.

    Args:
        eventTypeId: The unique ID of the event type.
        webhookId: The unique ID of the webhook to update.
        subscriberUrl: URL that will receive webhook payloads.
        triggers: List of webhook trigger event names.
        active: Whether the webhook is active.
        payloadTemplate: JSON template string for the payload.
        secret: Optional secret used to sign webhook requests.
    """
    params = UpdateWebhookParam(
        subscriberUrl=subscriberUrl, triggers=triggers, active=active,
        payloadTemplate=payloadTemplate, secret=secret,
    )
    return await get_client().update_event_type_webhook(
        eventTypeId, webhookId, params.model_dump(exclude_unset=True, exclude_none=True),
        get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Delete Event Type Webhook", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_event_type_webhook(
    eventTypeId: int,
    webhookId: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a single event-type webhook.

    Args:
        eventTypeId: The unique ID of the event type.
        webhookId: The unique ID of the webhook to delete.
    """
    await get_client().delete_event_type_webhook(eventTypeId, webhookId, get_user_token())
    return {"deleted": True, "eventTypeId": eventTypeId, "webhookId": webhookId}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Delete All Event Type Webhooks", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_all_event_type_webhooks(
    eventTypeId: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete all webhooks attached to an event type.

    Args:
        eventTypeId: The unique ID of the event type.
    """
    await get_client().delete_all_event_type_webhooks(eventTypeId, get_user_token())
    return {"deleted": True, "eventTypeId": eventTypeId}


# =============================================================================
# Booking Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="List All Bookings", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_bookings(
    status: list[str] = [],
    attendeeEmail: str = "",
    attendeeName: str = "",
    bookingUid: str = "",
    eventTypeIds: list[int] = [],
    eventTypeId: int = 0,
    teamId: int = 0,
    teamsIds: list[int] = [],
    afterStart: str = "",
    beforeEnd: str = "",
    afterCreatedAt: str = "",
    beforeCreatedAt: str = "",
    afterUpdatedAt: str = "",
    beforeUpdatedAt: str = "",
    sortStart: str = "",
    sortEnd: str = "",
    sortCreated: str = "",
    sortUpdatedAt: str = "",
    take: int = 50,
    skip: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List bookings for the authenticated user with optional filters.

    Args:
        status: Filter by booking statuses (upcoming, recurring, past, cancelled, unconfirmed).
        attendeeEmail: Filter by attendee email.
        attendeeName: Filter by attendee name.
        bookingUid: Filter by booking uid.
        eventTypeIds: Filter by multiple event type IDs.
        eventTypeId: Filter by a single event type ID.
        teamId: Filter by team ID.
        teamsIds: Filter by multiple team IDs.
        afterStart: Only bookings starting after this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        beforeEnd: Only bookings ending before this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        afterCreatedAt: Only bookings created after this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        beforeCreatedAt: Only bookings created before this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        afterUpdatedAt: Only bookings updated after this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        beforeUpdatedAt: Only bookings updated before this time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        sortStart: Sort by start time ("asc" or "desc").
        sortEnd: Sort by end time ("asc" or "desc").
        sortCreated: Sort by created time ("asc" or "desc").
        sortUpdatedAt: Sort by updated time ("asc" or "desc").
        take: Maximum number of bookings to return.
        skip: Number of bookings to skip.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_all_bookings(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        status=status,
        attendeeEmail=attendeeEmail,
        attendeeName=attendeeName,
        bookingUid=bookingUid,
        eventTypeIds=eventTypeIds,
        eventTypeId=eventTypeId,
        teamId=teamId,
        teamsIds=teamsIds,
        afterStart=afterStart,
        beforeEnd=beforeEnd,
        afterCreatedAt=afterCreatedAt,
        beforeCreatedAt=beforeCreatedAt,
        afterUpdatedAt=afterUpdatedAt,
        beforeUpdatedAt=beforeUpdatedAt,
        sortStart=sortStart,
        sortEnd=sortEnd,
        sortCreated=sortCreated,
        sortUpdatedAt=sortUpdatedAt,
        take=take,
        skip=skip,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Booking By Uid", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_booking_by_uid(
    bookingUid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single booking by its uid.

    Args:
        bookingUid: The unique uid of the booking.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_booking_by_uid(
        bookingUid, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Create Booking", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_booking(
    start: str,
    attendeeName: str,
    attendeeEmail: str,
    attendeeTimeZone: str,
    eventTypeId: int,
    attendeePhoneNumber: str = "",
    attendeeLanguage: str = "",
    guests: list[str] = [],
    meetingUrl: str = "",
    location: str = "",
    lengthInMinutes: int = 0,
    emailVerificationCode: str = "",
    rrHostSubsetIds: list[int] = [],
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a booking for an event type.

    Args:
        start: Booking start time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        attendeeName: Name of the attendee.
        attendeeEmail: Email of the attendee.
        attendeeTimeZone: IANA time zone of the attendee (e.g. America/Chicago).
        eventTypeId: ID of the event type being booked.
        attendeePhoneNumber: Phone number of the attendee in international format.
        attendeeLanguage: Language code of the attendee (e.g. en).
        guests: List of guest email addresses.
        meetingUrl: Optional meeting URL for the booking.
        location: Optional location string for the booking.
        lengthInMinutes: Optional booking length in minutes (0 = event type length).
        emailVerificationCode: Email verification code if required.
        rrHostSubsetIds: Round-robin host subset user IDs.
    """
    params = CreateBookingParam(
        start=start,
        eventTypeId=eventTypeId,
        attendee=BookingAttendeeParam(
            name=attendeeName,
            email=attendeeEmail,
            timeZone=attendeeTimeZone,
            phoneNumber=attendeePhoneNumber,
            language=attendeeLanguage,
        ),
        guests=guests,
        meetingUrl=meetingUrl,
        location=location,
        lengthInMinutes=lengthInMinutes,
        emailVerificationCode=emailVerificationCode,
        rrHostSubsetIds=rrHostSubsetIds,
    )
    return await get_client().create_booking(
        params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Cancel Booking", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def cancel_booking(
    bookingUid: str,
    cancellationReason: str = "",
    cancelSubsequentBookings: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Cancel a booking by its uid.

    Args:
        bookingUid: The unique uid of the booking to cancel.
        cancellationReason: Reason for cancellation.
        cancelSubsequentBookings: Cancel all following recurrences too.
    """
    params = CancelBookingParam(
        cancellationReason=cancellationReason,
        cancelSubsequentBookings=cancelSubsequentBookings,
    )
    return await get_client().cancel_booking(
        bookingUid, params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Delete Booking", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_booking(
    bookingUid: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Permanently delete a cancelled booking by its uid.

    Only cancelled bookings can be permanently deleted. Use cancel_booking first
    if the booking is still active. This action cannot be undone.

    Args:
        bookingUid: The unique uid of the cancelled booking to permanently delete.
    """
    await get_client().delete_booking(bookingUid, get_user_token())
    return {"deleted": True, "bookingUid": bookingUid}


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Reschedule Booking", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def reschedule_booking(
    bookingUid: str,
    start: str,
    rescheduledBy: str = "",
    reschedulingReason: str = "",
    emailVerificationCode: str = "",
    rrHostSubsetIds: list[int] = [],
    ctx: Context = None,
) -> dict[str, Any]:
    """Reschedule a booking to a new start time.

    Args:
        bookingUid: The unique uid of the booking to reschedule.
        start: New start time. ISO 8601 format (2026-06-22T15:00:00-04:00).
        rescheduledBy: Email of the person requesting the reschedule.
        reschedulingReason: Reason for rescheduling.
        emailVerificationCode: Email verification code if required.
        rrHostSubsetIds: Round-robin host subset user IDs.
    """
    params = RescheduleBookingParam(
        start=start,
        rescheduledBy=rescheduledBy,
        reschedulingReason=reschedulingReason,
        emailVerificationCode=emailVerificationCode,
        rrHostSubsetIds=rrHostSubsetIds,
    )
    return await get_client().reschedule_booking(
        bookingUid, params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Booking For Reschedule", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_booking_for_reschedule(
    bookingUid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a booking's reschedule information by its uid.

    Args:
        bookingUid: The unique uid of the booking.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_booking_for_reschedule(
        bookingUid, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Mark Booking Absent", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def mark_booking_absent(
    bookingUid: str,
    host: bool = False,
    attendees: list[MarkAbsentAttendee] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Mark a host or attendees as absent for a booking.

    Args:
        bookingUid: The unique uid of the booking.
        host: Whether the host was absent.
        attendees: List of attendee absence markers. Each object has fields: email (str), absent (bool). Example: [{"email": "attendee@example.com", "absent": true}] (omit to leave attendees unchanged).
    """
    payload: dict[str, Any] = {"host": host}
    if attendees is not None:
        payload["attendees"] = [a.model_dump() for a in attendees]
    return await get_client().mark_booking_absent(
        bookingUid, payload, get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="List Booking Attendees", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_booking_attendees(
    bookingUid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all attendees for a booking.

    Args:
        bookingUid: The unique uid of the booking.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_booking_attendees(
        bookingUid, get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Booking Attendee By Id", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_booking_attendee_by_id(
    bookingUid: str,
    attendeeId: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single attendee for a booking.

    Args:
        bookingUid: The unique uid of the booking.
        attendeeId: The ID of the attendee.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_booking_attendee_by_id(
        bookingUid, attendeeId, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Add Booking Attendee", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def add_booking_attendee(
    bookingUid: str,
    name: str,
    email: str,
    timeZone: str,
    phoneNumber: str = "",
    language: str = "",
    ctx: Context = None,
) -> dict[str, Any]:
    """Add an attendee to an existing booking.

    Args:
        bookingUid: The unique uid of the booking.
        name: Name of the attendee.
        email: Email of the attendee.
        timeZone: IANA time zone of the attendee (e.g. America/Chicago).
        phoneNumber: Phone number of the attendee in international format.
        language: Language code of the attendee (e.g. en).
    """
    payload = {
        k: v for k, v in {
            "name": name, "email": email, "timeZone": timeZone,
            "phoneNumber": phoneNumber, "language": language,
        }.items() if v
    }
    return await get_client().add_booking_attendee(
        bookingUid, payload, get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Remove Booking Attendee", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_booking_attendee(
    bookingUid: str,
    attendeeId: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove an attendee from a booking.

    Args:
        bookingUid: The unique uid of the booking.
        attendeeId: The ID of the attendee to remove.
    """
    await get_client().remove_booking_attendee(bookingUid, attendeeId, get_user_token())
    return {"removed": True, "bookingUid": bookingUid, "attendeeId": attendeeId}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Add Booking Guests", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def add_booking_guests(
    bookingUid: str,
    guests: list[BookingGuest],
    ctx: Context = None,
) -> dict[str, Any]:
    """Add guests to an existing booking (maximum 10 per request).

    Args:
        bookingUid: The unique uid of the booking.
        guests: List of guest objects. Each object has fields: email (str, required), name (str), timeZone (str), phoneNumber (str), language (str). Example: [{"email": "guest@example.com", "name": "Guest Name", "timeZone": "America/Chicago", "phoneNumber": "", "language": "en"}].
    """
    payload = {"guests": [g.model_dump(exclude_defaults=True) for g in guests]}
    return await get_client().add_booking_guests(
        bookingUid, payload, get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Update Booking Location", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_booking_location(
    bookingUid: str,
    locationType: str,
    locationAddress: str = "",
    locationLink: str = "",
    locationPhone: str = "",
    locationIntegration: str = "",
    locationLocation: str = "",
    ctx: Context = None,
) -> dict[str, Any]:
    """Update the location of an existing booking.

    Args:
        bookingUid: The unique uid of the booking.
        locationType: One of address, link, integration, phone, attendeeAddress, attendeePhone, attendeeDefined, organizersDefaultApp.
        locationAddress: Address value (for type address or attendeeAddress).
        locationLink: Link URL (for type link).
        locationPhone: Phone number (for type phone or attendeePhone).
        locationIntegration: Integration name (for type integration, e.g. cal-video).
        locationLocation: Location text (for type attendeeDefined).
    """
    params = UpdateBookingLocationParam(
        type=locationType,
        address=locationAddress,
        link=locationLink,
        phone=locationPhone,
        integration=locationIntegration,
        location=locationLocation,
    )
    loc = params.model_dump(exclude_none=True)
    loc = {k: v for k, v in loc.items() if k == "type" or v != ""}
    return await get_client().update_booking_location(
        bookingUid, {"location": loc}, get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Get Booking Calendar Links", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_booking_calendar_links(
    bookingUid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get calendar links for a booking.

    Args:
        bookingUid: The unique uid of the booking.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().get_booking_calendar_links(
        bookingUid, get_user_token(), include_all_fields=include_all_fields
    )
    return {"items": data}


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Get Booking References", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_booking_references(
    bookingUid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get calendar references for a booking.

    Args:
        bookingUid: The unique uid of the booking.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().get_booking_references(
        bookingUid, get_user_token(), include_all_fields=include_all_fields
    )
    return {"items": data}


# =============================================================================
# Schedule Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="List All Schedules", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_schedules(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all schedules for the authenticated user.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_all_schedules(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Schedule By Id", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_schedule_by_id(
    scheduleId: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single schedule by its ID.

    Args:
        scheduleId: The unique ID of the schedule.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_schedule_by_id(
        scheduleId, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Default Schedule", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_default_schedule(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get the authenticated user's default schedule.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_default_schedule(
        get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Create Schedule", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_schedule(
    name: str,
    timeZone: str,
    isDefault: bool,
    availability: list[ScheduleAvailability] = None,
    overrides: list[ScheduleOverride] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new availability schedule.

    Args:
        name: Name of the schedule.
        timeZone: IANA time zone for the schedule (e.g. America/Chicago).
        isDefault: Whether this schedule becomes the user's default schedule.
        availability: List of availability windows. Each object has fields: days (list[str] weekday names), startTime (str HH:MM), endTime (str HH:MM). Example: [{"days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], "startTime": "09:00", "endTime": "17:00"}].
        overrides: List of date-specific overrides. Each object has fields: date (str YYYY-MM-DD), startTime (str HH:MM), endTime (str HH:MM). Example: [{"date": "2026-06-22", "startTime": "12:00", "endTime": "14:00"}].
    """
    params = CreateScheduleParam(
        name=name,
        timeZone=timeZone,
        isDefault=isDefault,
        availability=availability,
        overrides=overrides,
    )
    return await get_client().create_schedule(
        params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Update Schedule", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_schedule(
    scheduleId: int,
    name: str = None,
    timeZone: str = None,
    isDefault: bool = None,
    availability: list[ScheduleAvailability] = None,
    overrides: list[ScheduleOverride] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing schedule.

    Args:
        scheduleId: The unique ID of the schedule to update.
        name: Name of the schedule.
        timeZone: IANA time zone for the schedule (e.g. America/Chicago).
        isDefault: Whether this schedule becomes the user's default schedule.
        availability: List of availability windows. Each object has fields: days (list[str] weekday names), startTime (str HH:MM), endTime (str HH:MM). Example: [{"days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], "startTime": "09:00", "endTime": "17:00"}].
        overrides: List of date-specific overrides. Each object has fields: date (str YYYY-MM-DD), startTime (str HH:MM), endTime (str HH:MM). Example: [{"date": "2026-06-22", "startTime": "12:00", "endTime": "14:00"}].
    """
    params = UpdateScheduleParam(
        name=name,
        timeZone=timeZone,
        isDefault=isDefault,
        availability=availability,
        overrides=overrides,
    )
    return await get_client().update_schedule(
        scheduleId, params.model_dump(exclude_unset=True, exclude_none=True),
        get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Delete Schedule", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_schedule(
    scheduleId: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a schedule by its ID.

    Args:
        scheduleId: The unique ID of the schedule to delete.
    """
    await get_client().delete_schedule(scheduleId, get_user_token())
    return {"deleted": True, "scheduleId": scheduleId}


# =============================================================================
# Slots & Reservations Tools
# =============================================================================


@mcp.tool(
    tags={"basic", "caldiy"}, annotations=ToolAnnotations(title="Get Available Slots", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_available_slots(
    start: str,
    end: str,
    eventTypeId: int = 0,
    eventTypeSlug: str = "",
    username: str = "",
    teamSlug: str = "",
    organizationSlug: str = "",
    usernames: list[str] = [],
    timeZone: str = "",
    duration: int = 0,
    format: str = "",
    bookingUidToReschedule: str = "",
    rrHostSubsetIds: list[int] = [],
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get available time slots for an event type.

    Args:
        start: Start date of the range. ISO date format (2026-06-22).
        end: End date of the range. ISO date format (2026-06-22).
        eventTypeId: ID of the event type to check slots for.
        eventTypeSlug: Event type slug.
        username: Owner username.
        teamSlug: Team slug.
        organizationSlug: Organization slug.
        usernames: List of usernames for dynamic event types.
        timeZone: IANA time zone for returned slots (defaults UTC).
        duration: Desired slot duration in minutes.
        format: "time" (default) or "range" for start/end slots.
        bookingUidToReschedule: Existing booking uid excluded from busy times.
        rrHostSubsetIds: Round-robin host subset user IDs.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().get_available_slots(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        start=start,
        end=end,
        eventTypeId=eventTypeId,
        eventTypeSlug=eventTypeSlug,
        username=username,
        teamSlug=teamSlug,
        organizationSlug=organizationSlug,
        usernames=usernames,
        timeZone=timeZone,
        duration=duration,
        format=format,
        bookingUidToReschedule=bookingUidToReschedule,
        rrHostSubsetIds=rrHostSubsetIds,
    )
    return {"slots": json_to_toon(data)}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Reserve Slot", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def reserve_slot(
    eventTypeId: int,
    slotStart: str,
    slotDuration: int = 0,
    reservationDuration: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Reserve a slot so it cannot be booked by others temporarily.

    Args:
        eventTypeId: ID of the event type for which the slot is reserved.
        slotStart: Start of the slot to reserve. ISO 8601 format (2026-06-22T15:00:00-04:00).
        slotDuration: Slot duration in minutes (0 = event type length).
        reservationDuration: Reservation hold duration in minutes (0 = server default 5).
    """
    payload = {
        "eventTypeId": eventTypeId,
        "slotStart": slotStart,
        "slotDuration": slotDuration,
        "reservationDuration": reservationDuration,
    }
    return await get_client().reserve_slot(
        payload, get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Reserved Slot", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_reserved_slot(
    uid: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a reserved slot by its reservation uid.

    Args:
        uid: The reservation uid.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_reserved_slot(
        uid, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Update Reserved Slot", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_reserved_slot(
    uid: str,
    eventTypeId: int,
    slotStart: str,
    slotDuration: int = 0,
    reservationDuration: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update a reserved slot.

    Args:
        uid: The reservation uid.
        eventTypeId: ID of the event type for which the slot is reserved.
        slotStart: Start of the reserved slot. ISO 8601 format (2026-06-22T15:00:00-04:00).
        slotDuration: Slot duration in minutes (0 = event type length).
        reservationDuration: Reservation hold duration in minutes (0 = server default).
    """
    payload = {
        "eventTypeId": eventTypeId,
        "slotStart": slotStart,
        "slotDuration": slotDuration,
        "reservationDuration": reservationDuration,
    }
    return await get_client().update_reserved_slot(
        uid, payload, get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE
    )


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Delete Reserved Slot", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_reserved_slot(
    uid: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a reserved slot by its reservation uid.

    Args:
        uid: The reservation uid to delete.
    """
    await get_client().delete_reserved_slot(uid, get_user_token())
    return {"deleted": True, "uid": uid}


# =============================================================================
# Webhook Tools
# =============================================================================


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="List All Webhooks", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_webhooks(
    skip: int = 0,
    take: int = 250,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List webhooks for the authenticated user.

    Args:
        skip: Number of webhooks to skip.
        take: Maximum number of webhooks to return.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_all_webhooks(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        skip=skip,
        take=take,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Get Webhook By Id", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_webhook_by_id(
    webhookId: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single webhook by ID.

    Args:
        webhookId: The unique ID of the webhook.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_webhook_by_id(
        webhookId, get_user_token(), include_all_fields=include_all_fields
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Create Webhook", readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_webhook(
    subscriberUrl: str,
    triggers: list[str],
    active: bool = True,
    payloadTemplate: str = "",
    secret: str = "",
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a webhook for the authenticated user.

    Args:
        subscriberUrl: URL that will receive webhook payloads.
        triggers: List of webhook trigger event names (e.g. ["BOOKING_CREATED", "BOOKING_CANCELLED"]).
        active: Whether the webhook is active.
        payloadTemplate: JSON template string for the payload.
        secret: Optional secret used to sign webhook requests.
    """
    params = CreateWebhookParam(
        subscriberUrl=subscriberUrl, triggers=triggers, active=active,
        payloadTemplate=payloadTemplate, secret=secret,
    )
    return await get_client().create_webhook(
        params.model_dump(exclude_none=True), get_user_token(),
        include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Update Webhook", readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_webhook(
    webhookId: str,
    subscriberUrl: str = None,
    triggers: list[str] = None,
    active: bool = None,
    payloadTemplate: str = None,
    secret: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update a webhook.

    Args:
        webhookId: The unique ID of the webhook to update.
        subscriberUrl: URL that will receive webhook payloads.
        triggers: List of webhook trigger event names.
        active: Whether the webhook is active.
        payloadTemplate: JSON template string for the payload.
        secret: Optional secret used to sign webhook requests.
    """
    params = UpdateWebhookParam(
        subscriberUrl=subscriberUrl, triggers=triggers, active=active,
        payloadTemplate=payloadTemplate, secret=secret,
    )
    return await get_client().update_webhook(
        webhookId, params.model_dump(exclude_unset=True, exclude_none=True),
        get_user_token(), include_all_fields=ALLOW_ALL_AGGREGATE,
    )


@mcp.tool(
    tags={"primary", "caldiy"}, annotations=ToolAnnotations(title="Delete Webhook", readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_webhook(
    webhookId: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a webhook by its ID.

    Args:
        webhookId: The unique ID of the webhook to delete.
    """
    await get_client().delete_webhook(webhookId, get_user_token())
    return {"deleted": True, "webhookId": webhookId}


# =============================================================================
# Conferencing Tools
# =============================================================================


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="List Installed Conferencing Apps", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_installed_conferencing_apps(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List conferencing apps installed for the authenticated user.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().list_installed_conferencing_apps(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Default Conferencing App", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_default_conferencing_app(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get the authenticated user's default conferencing app.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().get_default_conferencing_app(
        get_user_token(), include_all_fields=include_all_fields
    )


# =============================================================================
# Timezone Tools
# =============================================================================


@mcp.tool(
    tags={"advanced", "caldiy"}, annotations=ToolAnnotations(title="Get Timezones", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_timezones(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List available timezones with cities.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().get_timezones(
        get_user_token(),
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
    )
    return {"items": json_to_toon(data)}


# =============================================================================
# Entry Point
# =============================================================================


def main():
    """Run the MCP server."""
    if not os.getenv("CALDIY_BASE_URL"):
        print("ERROR: CALDIY_BASE_URL environment variable is required", file=sys.stderr)
        print("Example: export CALDIY_BASE_URL=http://caldiy-api:80", file=sys.stderr)
        sys.exit(1)

    port_env = os.getenv("MCP_SERVER_PORT")
    if not port_env:
        print("ERROR: MCP_SERVER_PORT environment variable is required", file=sys.stderr)
        print("Example: export MCP_SERVER_PORT=9741", file=sys.stderr)
        sys.exit(1)

    host = "0.0.0.0"
    port = int(port_env)
    path = "/mcp"
    if IS_STATEFUL:
        app = mcp.http_app(path=path)
    else:
        app = mcp.http_app(path=path, stateless_http=True)
    app = AuthMiddleware(app)
    print(f"Starting Caldiy MCP server on http://{host}:{port}{path}")
    import uvicorn

    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
