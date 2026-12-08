"""Commands for individual Apple Automated Device Enrollment device records."""

import logging
from typing import Annotated
from uuid import UUID

import typer

from iructl._cli.common import (
    ApiTokenOption,
    DryRunOption,
    FormatOption,
    IruTenantOption,
    OutputOption,
)
from iructl._cli.utility import api_config_prompt
from iructl._console import OutputConsole, OutputFormat, epilog_text
from iructl.api import AppleAdeResource

from .errors import explain_http_errors
from .render import device_detail_table, emit
from .users import needs_lookup, resolve_user

__all__ = ["app"]

console = OutputConsole(logging.getLogger(__name__))

app = typer.Typer(rich_markup_mode="rich", name="device", help="Interact with individual ADE device records.")

DeviceArgument = Annotated[
    str,
    typer.Argument(
        metavar="DEVICE",
        show_default=False,
        help="Serial number or UUID of the ADE device record.",
    ),
]


def _is_uuid(value: str) -> bool:
    """Tell a device record id from a serial number."""
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _resolve_device(ade: AppleAdeResource, device: str) -> str:
    """Return the device record id for a UUID or an exact serial number.

    A UUID is used as given. A serial is looked up, and a lookup that does not find exactly
    one device exits, so a change never goes to a guessed device.
    """
    if _is_uuid(device):
        return device
    matches = ade.list_devices(serial_number=device).results
    if not matches:
        console.print_error(
            f"No ADE device has the serial number {device!r}. The serial must match in full, and case counts."
        )
        raise typer.Exit(1)
    if len(matches) > 1:
        listed = ", ".join(f"{match.serial_number} ({match.id})" for match in matches)
        console.print_error(f"More than one ADE device matches {device!r}: {listed}. Pass the UUID instead.")
        raise typer.Exit(1)
    return str(matches[0].id)


@app.command(name="show", no_args_is_help=True, epilog=epilog_text)
def show_device(
    device_id: DeviceArgument,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Show details of an ADE device."""
    config = api_config_prompt(tenant_url, api_token)
    with AppleAdeResource(config) as ade:
        device = ade.get_device(_resolve_device(ade, device_id))

    emit([device], format, output, device_detail_table(device), single=True)


@app.command(name="set", no_args_is_help=True, epilog=epilog_text)
def set_device(
    device_id: DeviceArgument,
    blueprint: Annotated[
        UUID | None,
        typer.Option("--blueprint", "-b", metavar="UUID", show_default=False, help="UUID of the Blueprint to assign."),
    ] = None,
    asset_tag: Annotated[
        str | None,
        typer.Option(
            "--asset-tag",
            show_default=False,
            help='Asset tag to record on the device. Pass "" to clear it.',
        ),
    ] = None,
    user_id: Annotated[
        str | None,
        typer.Option(
            "--user-id",
            show_default=False,
            help="Email, username, or numeric id of the user to assign.",
        ),
    ] = None,
    blueprint_routing: Annotated[
        bool | None,
        typer.Option(
            "--routing/--no-routing",
            show_default=False,
            help="Assign to Blueprint Routing instead of a specific Blueprint.",
        ),
    ] = None,
    override_profile: Annotated[
        UUID | None,
        typer.Option(
            "--override",
            metavar="UUID",
            show_default=False,
            help="Assign an ADE Library Item, unlinking the device from its Blueprint.",
        ),
    ] = None,
    clear_override: Annotated[
        bool,
        typer.Option(
            "--relink",
            show_default=False,
            help="Re-link the ADE Library Item to the Blueprint or Blueprint Routing.",
        ),
    ] = False,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    dry_run: DryRunOption = False,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Update an ADE device's Blueprint, ADE Library Item, user, or asset tag.

    Only the options you pass are sent, so the other fields keep their values.
    """
    # The API cannot unassign: null gets 400 "This field may not be null." and "" gets "User_id should be int.".
    if user_id == "":
        raise typer.BadParameter("the API cannot unassign a user. Remove the user in the Iru web UI.")
    # The assignment endpoint answers 400 "User_id should be int." to a UUID, so nothing here can use one.
    if user_id and _is_uuid(user_id):
        raise typer.BadParameter("a user UUID cannot be assigned; pass the numeric id, an email, or a username.")
    if clear_override and override_profile is not None:
        raise typer.BadParameter("--relink cannot be combined with --override")

    changes = {
        "blueprint_id": blueprint,
        "asset_tag": asset_tag,
        "user_id": user_id,
        "use_blueprint_routing": blueprint_routing,
        "override_dep_profile_id": override_profile,
    }
    if not clear_override and all(value is None for value in changes.values()):
        raise typer.BadParameter(
            "pass at least one of --blueprint, --asset-tag, --user-id, --routing, --override, or --relink"
        )

    # A UUID and a numeric user id need no request to describe the change; a serial, a username, or an
    # email needs a lookup.
    if dry_run and _is_uuid(device_id) and not needs_lookup(user_id):
        _print_dry_run(device_id, changes, clear_override)
        return

    config = api_config_prompt(tenant_url, api_token)
    with explain_http_errors(), AppleAdeResource(config) as ade:
        resolved = _resolve_device(ade, device_id)
        # TODO(deprecated-user-id): numeric=True reads a deprecated directory field; see resolve_user.
        resolved_user = resolve_user(config, user_id, numeric=True)
        if dry_run:
            _print_dry_run(resolved, {**changes, "user_id": resolved_user}, clear_override)
            return
        device = ade.update_device(
            resolved,
            blueprint_id=str(blueprint) if blueprint else None,
            asset_tag=asset_tag,
            user_id=resolved_user,
            use_blueprint_routing=blueprint_routing,
            override_dep_profile_id=str(override_profile) if override_profile else None,
            clear_override=clear_override,
        )

    console.print_success(f"Updated ADE device {device.serial_number}")
    emit([device], format, output, device_detail_table(device), single=True)


def _print_dry_run(device_id: str, changes: dict[str, object], clear_override: bool) -> None:
    """Describe an update without sending it."""
    # An empty string clears the field, so render it as the null it becomes.
    pending = [f"{key}={'null' if value == '' else value}" for key, value in changes.items() if value is not None]
    if clear_override:
        pending.append("override_dep_profile_id=null")
    console.print(f"Would update ADE device {device_id}: {', '.join(pending)}")
