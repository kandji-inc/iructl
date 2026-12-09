"""Commands for Apple Automated Device Enrollment integrations (ADE tokens)."""

import logging
import sys
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Annotated
from uuid import UUID

import requests
import typer

from iructl._cli.common import (
    ApiTokenOption,
    DryRunOption,
    FormatOption,
    IruTenantOption,
    OutputOption,
    TabularFormatOption,
)
from iructl._cli.utility import api_config_prompt
from iructl._console import OutputConsole, OutputFormat, epilog_text
from iructl._constants import ENV_PREFIX
from iructl.api import AdeDevicePayload, ApiConfig, AppleAdeResource, BlueprintsResource

from .errors import explain_http_errors
from .render import (
    DeviceColumn,
    DeviceSort,
    device_list_table,
    emit,
    parse_columns,
    sort_devices,
    table_width,
    token_detail_table,
    token_list_table,
)
from .users import resolve_user

__all__ = ["app"]

console = OutputConsole(logging.getLogger(__name__))

app = typer.Typer(rich_markup_mode="rich")

TokenArgument = Annotated[
    UUID,
    typer.Argument(
        metavar="TOKEN_ID",
        show_default=False,
        help="UUID of the ADE integration.",
    ),
]
BlueprintOption = Annotated[
    UUID | None,
    typer.Option(
        "--blueprint",
        "-b",
        metavar="UUID",
        show_default=False,
        help="UUID of the default Blueprint for enrolled devices.",
    ),
]
PhoneOption = Annotated[
    str | None,
    typer.Option("--phone", show_default=False, help="Contact phone number for the integration."),
]
EmailOption = Annotated[
    str | None,
    typer.Option("--email", show_default=False, help="Contact email address for the integration."),
]
TokenFileOption = Annotated[
    Path,
    typer.Option(
        "--file",
        metavar="PATH",
        show_default=False,
        exists=True,
        dir_okay=False,
        readable=True,
        resolve_path=True,
        help="The .p7m service token file downloaded from Apple Business.",
    ),
]
RequiredBlueprintOption = Annotated[
    UUID,
    typer.Option(
        "--blueprint",
        "-b",
        metavar="UUID",
        show_default=False,
        help="UUID of the default Blueprint for enrolled devices.",
    ),
]
RequiredPhoneOption = Annotated[
    str,
    typer.Option("--phone", show_default=False, help="Contact phone number for the integration."),
]
RequiredEmailOption = Annotated[
    str,
    typer.Option("--email", show_default=False, help="Contact email address for the integration."),
]
WithinOption = Annotated[
    int,
    typer.Option(
        "--within",
        min=0,
        metavar="DAYS",
        help="Fail when a token has this many days or fewer left.",
    ),
]
AllOption = Annotated[
    bool,
    typer.Option(
        "--all",
        "-a",
        help="Show every token, not only failing ones. The exit code is unchanged.",
    ),
]
DEFAULT_DEVICE_LIMIT = 50
DEVICE_COLUMNS_ENV = f"{ENV_PREFIX}_ADE_DEVICE_COLUMNS"
PUBLIC_KEY_FILE = "iru-device-management-public-key.pem"
PublicKeyOutputOption = Annotated[
    str,
    typer.Option(
        "--output",
        "-o",
        allow_dash=True,
        show_default=PUBLIC_KEY_FILE,
        help="File to save the certificate to. Use - for stdout.",
    ),
]
RoutingOption = Annotated[
    bool | None,
    typer.Option(
        "--routing/--no-routing",
        show_default=False,
        help="Enroll devices via Blueprint Routing instead of a specific Blueprint.",
    ),
]


@app.command(name="list", epilog=epilog_text)
def list_tokens(
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """List Automated Device Enrollment integrations."""
    config = api_config_prompt(tenant_url, api_token)
    with AppleAdeResource(config) as ade:
        tokens = ade.list().results

    if not tokens:
        console.print_warning("No ADE integrations found.")
        if format is not OutputFormat.TABLE:
            emit([], format, output, "")
        return

    emit(tokens, format, output, token_list_table(tokens, table_width(console.stdout, to_file=output != "-")))


class CheckExit(IntEnum):
    """Exit codes of `ade check`; 1 and 2 stay with tool and usage errors."""

    OK = 0
    EXPIRING = 10
    EXPIRED = 11


class EnrollmentFilter(StrEnum):
    """Which devices `ade devices` keeps, by whether they have enrolled."""

    ALL = "all"
    AWAITING = "awaiting"
    ENROLLED = "enrolled"


_ENROLLMENT_WORDS = {EnrollmentFilter.AWAITING: "awaiting enrollment", EnrollmentFilter.ENROLLED: "enrolled"}


@app.command(name="check", epilog=epilog_text)
def check_tokens(
    within: WithinOption = 30,
    show_all: AllOption = False,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Check ADE integrations for tokens that expire soon.

    Prints only the failing tokens, or every token with --all. With --all,
    a listed token can be healthy, so use the exit code as the result.
    Exit codes: 0 all tokens are valid, 10 a token expires within --within
    days, 11 a token is expired.
    """
    config = api_config_prompt(tenant_url, api_token)
    with AppleAdeResource(config) as ade:
        tokens = ade.list().results

    unknown = [token for token in tokens if token.days_left is None]
    if unknown:
        # An unknown expiry must not pass silently in a pipeline.
        console.print_error(f"{len(unknown)} ADE integration(s) report no days_left value.")
        raise typer.Exit(1)

    tokens.sort(key=lambda token: token.days_left)
    failing = [token for token in tokens if token.days_left <= within]
    shown = tokens if show_all else failing
    if shown or format is not OutputFormat.TABLE:
        emit(shown, format, output, token_list_table(shown, table_width(console.stdout, to_file=output != "-")))
    if not failing:
        console.print_success(f"No ADE token expires within {within} days.", stderr=True)
        return

    expired = any(token.days_left <= 0 for token in failing)
    raise typer.Exit(CheckExit.EXPIRED if expired else CheckExit.EXPIRING)


@app.command(name="show", no_args_is_help=True, epilog=epilog_text)
def show_token(
    token_id: TokenArgument,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Show details of an ADE integration."""
    config = api_config_prompt(tenant_url, api_token)
    with AppleAdeResource(config) as ade:
        token = ade.get(str(token_id))

    emit([token], format, output, token_detail_table(token), single=True)


@app.command(name="public-key", epilog=epilog_text)
def public_key(
    output: PublicKeyOutputOption = PUBLIC_KEY_FILE,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Download the public key certificate used to link a device management service.

    The PEM certificate is saved to a file in the current directory. Upload
    that file when you link an external device management service in Apple
    Business. The command never overwrites an existing file.
    """
    config = api_config_prompt(tenant_url, api_token)
    with AppleAdeResource(config) as ade:
        certificate = ade.public_key()

    # A proxy or login page can answer 200; saving it would block the retry, as the file is never overwritten.
    if "-----BEGIN CERTIFICATE-----" not in certificate:
        console.print_error("The response is not a PEM certificate. Nothing was written.")
        raise typer.Exit(1)

    # Written without the console: a PEM must stay byte-exact for Apple Business
    # and openssl, and the console appends a trailing newline.
    if output == "-":
        sys.stdout.write(certificate)
        return

    path = Path(output).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Mode "x" fails if the file exists, so there is no check-then-write race.
        with path.open("x", encoding="utf-8", newline="") as handle:
            handle.write(certificate)
    except FileExistsError:
        console.print_error(f"{path} already exists. Move or delete it, or choose another file with --output.")
        raise typer.Exit(1) from None
    console.print_success(f"Wrote {path}")


@app.command(name="create", no_args_is_help=True, epilog=epilog_text)
def create_token(
    blueprint: RequiredBlueprintOption,
    phone: RequiredPhoneOption,
    email: RequiredEmailOption,
    file: TokenFileOption,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    dry_run: DryRunOption = False,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Create a new ADE integration from a service token file.

    A new integration has nothing to inherit, so the Blueprint and contact
    details are all required.
    """
    if dry_run:
        console.print(f"Would create an ADE integration from {file} with blueprint {blueprint}.")
        return

    config = api_config_prompt(tenant_url, api_token)
    with explain_http_errors(), AppleAdeResource(config) as ade:
        token = ade.create(blueprint_id=str(blueprint), phone=phone, email=email, file=file)

    console.print_success(f"Created ADE integration {token.id} ({token.server_name})", stderr=True)
    emit([token], format, output, token_detail_table(token), single=True)


@app.command(name="delete", no_args_is_help=True, epilog=epilog_text)
def delete_token(
    token_id: TokenArgument,
    dry_run: DryRunOption = False,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Delete an ADE integration.

    Deleting an integration unassigns every ADE device record attached to it.
    The devices stay in Apple Business, but they lose their Blueprint
    and user assignment in Iru. This command has no option to skip its
    confirmation: type the integration's server name exactly when prompted.
    """
    config = api_config_prompt(tenant_url, api_token)
    with explain_http_errors(), AppleAdeResource(config) as ade:
        token = ade.get(str(token_id))
        # The integration already carries its device total; no need to page every record.
        device_count = token.device_counts.get("total", 0)

        if dry_run:
            console.print(
                f"Would delete ADE integration {token_id} ({token.server_name}), "
                f"unassigning {device_count} device record(s)."
            )
            return

        console.print(
            f"Will delete ADE integration {token_id} ({token.server_name}), "
            f"unassigning {device_count} device record(s).",
            style="bold red",
        )
        typed_name = typer.prompt(f"Type '{token.server_name}' to confirm")
        if typed_name != token.server_name:
            console.print_error(f"The name did not match {token.server_name!r}. Aborted.")
            raise typer.Abort

        ade.delete(str(token_id))

    console.print_success(f"Deleted ADE integration {token_id}")


@app.command(name="update", no_args_is_help=True, epilog=epilog_text)
def update_token(
    token_id: TokenArgument,
    blueprint: BlueprintOption = None,
    phone: PhoneOption = None,
    email: EmailOption = None,
    blueprint_routing: RoutingOption = None,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    dry_run: DryRunOption = False,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Update an ADE integration's default Blueprint and contact details.

    Only the options you pass are sent, so the other fields keep their values.
    """
    if blueprint is not None and blueprint_routing:
        raise typer.BadParameter("--blueprint cannot be combined with --routing")

    changes = {
        "blueprint_id": blueprint,
        "phone": phone,
        "email": email,
        "use_blueprint_routing": blueprint_routing,
    }
    if all(value is None for value in changes.values()):
        raise typer.BadParameter("pass at least one of --blueprint, --phone, --email, or --routing")

    if dry_run:
        pending = ", ".join(f"{key}={value}" for key, value in changes.items() if value is not None)
        console.print(f"Would update ADE integration {token_id}: {pending}")
        return

    config = api_config_prompt(tenant_url, api_token)
    with explain_http_errors(), AppleAdeResource(config) as ade:
        try:
            token = ade.update(
                str(token_id),
                blueprint_id=str(blueprint) if blueprint else None,
                phone=phone,
                email=email,
                use_blueprint_routing=blueprint_routing,
            )
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error

    console.print_success(f"Updated ADE integration {token.id}", stderr=True)
    emit([token], format, output, token_detail_table(token), single=True)


@app.command(name="renew", no_args_is_help=True, epilog=epilog_text)
def renew_token(
    token_id: TokenArgument,
    file: TokenFileOption,
    blueprint: BlueprintOption = None,
    phone: PhoneOption = None,
    email: EmailOption = None,
    format: FormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    dry_run: DryRunOption = False,
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """Renew an ADE integration with a new service token file.

    Download the new service token for the matching device management service
    in Apple Business, then pass it with [bold]--file[/bold]. The Blueprint and contact details carry over from
    the existing integration unless you override them.
    """
    if dry_run:
        overrides = {"blueprint_id": blueprint, "phone": phone, "email": email}
        pending = ", ".join(f"{key}={value}" for key, value in overrides.items() if value is not None)
        detail = f" (overriding {pending})" if pending else " (keeping its current blueprint and contacts)"
        console.print(f"Would renew ADE integration {token_id} from {file}{detail}.")
        return

    config = api_config_prompt(tenant_url, api_token)
    with explain_http_errors(), AppleAdeResource(config) as ade:
        token = ade.renew(
            str(token_id), file=file, blueprint_id=str(blueprint) if blueprint else None, phone=phone, email=email
        )

    console.print_success(f"Renewed ADE integration {token.id}; expires {token.access_token_expiry}", stderr=True)
    emit([token], format, output, token_detail_table(token), single=True)


def _blueprint_names(config: ApiConfig) -> dict[str, str]:
    """Return Blueprint names by lowercase id, or nothing when the list cannot be read.

    The table shows ids instead of names when the token lacks the List Blueprints permission.
    """
    try:
        with BlueprintsResource(config) as blueprints:
            return {blueprint.id.lower(): blueprint.name for blueprint in blueprints.list().results}
    except requests.RequestException:
        console.print_warning(
            "Could not read Blueprint names, so the table shows Blueprint IDs. See Token Permissions."
        )
        return {}


def _parse_columns_option(columns: str | None) -> list[DeviceColumn] | None:
    """Parse the --columns option; None keeps the default columns."""
    if not columns:
        return None
    try:
        return parse_columns(columns)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--columns") from error


def _report_no_match(message: str, format: OutputFormat, output: str) -> None:
    """Warn that no device matched; a structured format also gets an empty result."""
    console.print_warning(message)
    if format is not OutputFormat.TABLE:
        emit([], format, output, "")


def _order_and_limit(
    devices: list[AdeDevicePayload],
    sort: DeviceSort | None,
    *,
    all_devices: bool,
    limit: int,
) -> list[AdeDevicePayload]:
    """Sort the devices when asked, then cut them to the limit unless every device is wanted."""
    if sort is not None:
        devices = sort_devices(devices, sort)
    return devices if all_devices else devices[:limit]


def _warn_if_truncated(shown: int, total: int, enrollment: EnrollmentFilter) -> None:
    """Warn when the list shows fewer devices than match."""
    if shown < total:
        kind = "" if enrollment is EnrollmentFilter.ALL else f" {_ENROLLMENT_WORDS[enrollment]}"
        console.print_warning(f"Showing {shown} of {total} devices{kind}. Use --limit, --all, or a filter.")


@app.command(name="devices", epilog=epilog_text)
def list_devices(
    token_id: Annotated[
        UUID | None,
        typer.Option("--token", metavar="UUID", show_default=False, help="Limit to one ADE integration."),
    ] = None,
    serial: Annotated[
        str | None,
        typer.Option("--serial", "-s", show_default=False, help="Serial number. It must match in full; case counts."),
    ] = None,
    blueprint: BlueprintOption = None,
    device_family: Annotated[
        str | None,
        typer.Option("--device-family", show_default=False, help="iPad, iPhone, iPod, Mac, AppleTV, or Vision."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", show_default=False, help="Return devices whose model contains this string."),
    ] = None,
    os_name: Annotated[
        str | None,
        typer.Option("--os", show_default=False, help="iOS, iPadOS, macOS, tvOS, or visionOS."),
    ] = None,
    profile_status: Annotated[
        str | None,
        typer.Option("--profile-status", show_default=False, help="assigned, empty, pushed, or removed."),
    ] = None,
    user_id: Annotated[
        str | None,
        typer.Option("--user-id", show_default=False, help="Email, username, or id of the assigned user."),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option(
            "--limit",
            "-n",
            min=1,
            metavar="COUNT",
            show_default=f"{DEFAULT_DEVICE_LIMIT}",
            help="Maximum number of devices to show.",
        ),
    ] = None,
    all_devices: Annotated[
        bool,
        typer.Option("--all", "-a", help="Show every device. A tenant can hold tens of thousands."),
    ] = False,
    enrollment: Annotated[
        EnrollmentFilter,
        typer.Option(
            "--enrollment",
            help="Show all devices, only those awaiting enrollment, or only enrolled ones. "
            "Awaiting and enrolled fetch every device before they apply --limit.",
        ),
    ] = EnrollmentFilter.ALL,
    sort: Annotated[
        DeviceSort | None,
        typer.Option(
            "--sort",
            show_default=False,
            help="Show the newest first by this date. Fetches every device before it applies --limit.",
        ),
    ] = None,
    columns: Annotated[
        str | None,
        typer.Option(
            "--columns",
            metavar="NAMES",
            envvar=DEVICE_COLUMNS_ENV,
            # The variable name is too long for the 80-column help; the wiki lists it.
            show_envvar=False,
            show_default=False,
            help="Table columns, comma-separated: "
            + ", ".join(column.value for column in DeviceColumn)
            + ". Structured formats keep every field.",
        ),
    ] = None,
    format: TabularFormatOption = OutputFormat.TABLE,
    output: OutputOption = "-",
    tenant_url: IruTenantOption = None,
    api_token: ApiTokenOption = None,
):
    """List Automated Device Enrollment devices.

    Shows the first 50 devices unless you pass [bold]--limit[/bold] or
    [bold]--all[/bold]. Use [bold]--all -f csv -o devices.csv[/bold] to export
    an inventory; a tenant-wide listing can run to tens of thousands of records.
    """
    if all_devices and limit is not None:
        raise typer.BadParameter("--all cannot be combined with --limit")
    limit = DEFAULT_DEVICE_LIMIT if limit is None else limit
    chosen = _parse_columns_option(columns)

    # Sorting needs every device: the API cannot sort, so a partial set would give a wrong "newest".
    # The same holds for the enrollment filter, which the API cannot apply either.
    fetch_everything = all_devices or sort is not None or enrollment is not EnrollmentFilter.ALL
    fetch_limit = None if fetch_everything else limit
    config = api_config_prompt(tenant_url, api_token)
    user_id = resolve_user(config, user_id)
    with AppleAdeResource(config) as ade:
        result = ade.list_devices(
            limit=fetch_limit,
            ade_token_id=str(token_id) if token_id else None,
            blueprint_id=str(blueprint) if blueprint else None,
            user_id=user_id,
            device_family=device_family,
            model=model,
            os=os_name,
            profile_status=profile_status,
            serial_number=serial,
        )

    devices = result.results
    if not devices:
        _report_no_match("No ADE devices matched.", format, output)
        return

    total = result.count
    if enrollment is not EnrollmentFilter.ALL:
        devices = [device for device in devices if device.is_enrolled is (enrollment is EnrollmentFilter.ENROLLED)]
        total = len(devices)
        if not devices:
            _report_no_match(f"No ADE devices matched: none are {_ENROLLMENT_WORDS[enrollment]}.", format, output)
            return
    devices = _order_and_limit(devices, sort, all_devices=all_devices, limit=limit)

    names = _blueprint_names(config) if format is OutputFormat.TABLE else {}
    width = table_width(console.stdout, to_file=output != "-")
    emit(devices, format, output, device_list_table(devices, sort, names, width, chosen))
    _warn_if_truncated(len(devices), total, enrollment)
