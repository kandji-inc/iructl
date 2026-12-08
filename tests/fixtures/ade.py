"""Payload fixtures for the Apple ADE endpoints, shaped after real API responses."""

from typing import Any

ES_TOKEN_ID = "4d3f19c7-420f-4f21-9421-0e6933071c8e"
ROUTING_TOKEN_ID = "17d6bf65-b781-4ee3-886b-d2909d3de600"
BLUEPRINT_ID = "aae273ed-cc34-42f4-b856-40fd6cd7428d"
ENROLLED_DEVICE_ID = "5d246541-63d6-486d-96d4-168cc0fc319f"
PENDING_DEVICE_ID = "7b51f758-353f-44f2-aa4c-1882059c21c7"

# The endpoint returns the raw PEM body, not JSON.
PUBLIC_KEY_PEM = "-----BEGIN CERTIFICATE-----\nMIID8jCCAdqgAwIBAgIBAzAN\n-----END CERTIFICATE-----\n"


def ade_token(
    token_id: str = ES_TOKEN_ID,
    *,
    use_blueprint_routing: bool = False,
    days_left: int = 169,
) -> dict[str, Any]:
    """Build an ADE integration payload; routing tokens carry a null blueprint."""
    return {
        "id": token_id.upper(),  # The API returns mixed case; the model normalizes it.
        "blueprint": None
        if use_blueprint_routing
        else {"id": BLUEPRINT_ID, "name": "Primary Map", "icon": "ss-files", "color": "aqua-800"},
        "use_blueprint_routing": use_blueprint_routing,
        "access_token_expiry": "2027-01-23T15:21:47Z",
        "server_name": "Example ADE Server",
        "server_uuid": "00000000-0000-4000-8000-000000000001",
        "admin_id": "admin@example.test",
        "org_name": "Example Org",
        "org_email": "org@example.test",
        "org_phone": "5550199",
        "org_address": "1 Example Street, Suite 2, Springfield",
        "org_type": "org",
        "stoken_file_name": "Example ADE_Token_2026-01-23T15-21-47Z_smime.p7m",
        "last_device_sync": "2026-08-06T16:31:05.499802Z",
        "defaults": {"email": "helpdesk@example.test", "phone": "1234567890"},
        "days_left": days_left,
        "status": "SUCCESS",
        "status_reason": None,
        "status_received_at": "2026-04-20T20:45:56.612097Z",
        "device_counts": {"Mac": 18, "total": 18},
        "appleseed_beta_enrollments": [
            {"title": "macOS Tahoe 26 AppleSeed Beta", "os": "OSX"},
            {"title": "iOS 26 AppleSeed Beta", "os": "iOS"},
        ],
        # Unknown fields must be ignored rather than raising.
        "future_api_field": "ignored",
    }


def ade_device(device_id: str = ENROLLED_DEVICE_ID, *, enrolled: bool = True) -> dict[str, Any]:
    """Build an ADE device payload; an unenrolled device has a null mdm_device."""
    return {
        "id": device_id,
        "serial_number": "SERIAL0000001" if enrolled else "SERIAL0000002",
        "blueprint_id": BLUEPRINT_ID,
        "blueprint": BLUEPRINT_ID,
        "use_blueprint_routing": False,
        "mdm_device": {
            "id": "7578aa3a-b387-4033-be14-c2a4ae892717",
            "enrolled_at": "2025-02-21T09:34:06.292888Z",
            "name": "SERIAL0000001",
            "enrollment_status": 4,
            "deferred_install": False,
            "is_missing": False,
            "is_removed": False,
        }
        if enrolled
        else None,
        # Live responses return an integer row id here, not a UUID.
        "user_id": 4747 if enrolled else None,
        "user": 4747 if enrolled else None,
        "tags": ["tag-a", "tag-b"] if enrolled else [],
        "dep_account": {"id": ES_TOKEN_ID, "server_name": "Example ADE Server"},
        "override_dep_profile_id": None,
        "asset_tag": None,
        "color": "SPACE GRAY",
        "description": "MBP 14.2 SG",
        "device_assigned_by": "admin@example.test",
        "device_assigned_date": "2025-02-20T21:01:19Z",
        "device_family": "Mac",
        "model": 'MacBook Pro 14"',
        "os": "OSX",
        "profile_assign_time": "2026-07-29T16:49:05Z",
        "profile_push_time": "2025-02-21T09:32:33Z" if enrolled else None,
        "profile_status": "assigned",
        "last_assignment_status": "SUCCESS",
        "failed_assignment_attempts": 0,
        "assignment_status_received_at": "2026-07-29T16:49:06.266572Z",
    }


def page(results: list[dict[str, Any]], *, next_url: str | None = None, count: int | None = None) -> dict[str, Any]:
    """Wrap results in the paginated envelope the list endpoints return."""
    return {
        "count": len(results) if count is None else count,
        "next": next_url,
        "previous": None,
        "results": results,
    }
