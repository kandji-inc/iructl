"""Rendering for the ADE commands, which have no repository behind them.

The member-based ``run_show``/``run_list`` helpers validate a repository path, so
ADE -- pure tenant state -- needs this small independent path instead.
"""

import csv
import io
import json
import logging
import os
import plistlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, get_args

from pydantic import BaseModel
from rich import box
from rich.console import Console, RenderableType
from rich.table import Table

from iructl._console import OutputConsole, OutputFormat, render_plain_text
from iructl._utils import yaml
from iructl.api import AdeDevicePayload, AdeTokenPayload

console = OutputConsole(logging.getLogger(__name__))

# What Rich assumes when output has no terminal; the narrow tables are drawn to fit it.
DEFAULT_TABLE_WIDTH = 80
# From this width the tables add their extra columns.
WIDE_TABLE_WIDTH = 100

_EMPTY_CELL = "-"
_BOLD_ITALIC = "bold italic"
# Joins list values into a single CSV cell; commas would collide with the delimiter.
_LIST_SEPARATOR = ";"
# A cell starting with one of these runs as a formula in Excel and Sheets (CWE-1236).
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def flatten(payload: BaseModel) -> dict[str, str]:
    """Flatten a payload one level deep into dotted string keys for CSV output.

    Nested models become ``parent.child`` columns, lists are joined with
    semicolons, and None becomes an empty cell.
    """
    flat: dict[str, str] = {}
    dumped = payload.model_dump(mode="json")
    for key, value in dumped.items():
        if isinstance(value, dict):
            for sub_key, sub_value in value.items():
                flat[f"{key}.{sub_key}"] = _cell(sub_value)
        elif value is None and (nested := _nested_model(payload, key)) is not None:
            # An absent nested model still owns its columns, so they stay present
            # and empty rather than collapsing into one bare parent column.
            for sub_key in nested.model_fields:
                flat[f"{key}.{sub_key}"] = ""
        else:
            flat[key] = _cell(value)
    return flat


def _nested_model(payload: BaseModel, field: str) -> type[BaseModel] | None:
    """Return the nested model class declared for a field, if it declares one."""
    info = type(payload).model_fields.get(field)
    if info is None:
        return None
    candidates = get_args(info.annotation) or (info.annotation,)
    for candidate in candidates:
        if isinstance(candidate, type) and issubclass(candidate, BaseModel):
            return candidate
    return None


def _cell(value: Any) -> str:
    """Render a single value as a CSV cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return _LIST_SEPARATOR.join(_cell(item) for item in value)
    if isinstance(value, dict):
        # A second level of nesting; keep it readable rather than dropping it.
        return json.dumps(value, separators=(",", ":"))
    text = str(value)
    # Neutralize spreadsheet formulas in free-text fields such as asset tags.
    return f"'{text}" if text.startswith(_FORMULA_PREFIXES) else text


def write_csv(payloads: Sequence[BaseModel], handle: io.TextIOBase) -> None:
    """Write payloads as CSV, using the union of every row's keys as the header.

    Rows differ in shape -- a device awaiting enrollment has no ``mdm_device``
    columns -- so a union header keeps those columns present and empty rather
    than dropping them for every row.
    """
    rows = [flatten(payload) for payload in payloads]
    fieldnames: list[str] = []
    for row in rows:
        fieldnames.extend(key for key in row if key not in fieldnames)

    writer = csv.DictWriter(handle, fieldnames=fieldnames, restval="", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


def _dump(payloads: Sequence[BaseModel], format: OutputFormat, *, single: bool) -> str:
    """Serialize payloads in a structured (non-table) format."""
    data: Any = (
        payloads[0].model_dump(mode="json") if single and payloads else [p.model_dump(mode="json") for p in payloads]
    )

    match format:
        case OutputFormat.JSON:
            return json.dumps(data, indent=2)
        case OutputFormat.YAML:
            output = io.StringIO()
            yaml.dump(data, output)
            return output.getvalue()
        case OutputFormat.PLIST:
            return plistlib.dumps(_strip_nones(data), fmt=plistlib.FMT_XML, sort_keys=False).decode("utf-8")
        case OutputFormat.CSV:
            output = io.StringIO()
            write_csv(payloads, output)
            return output.getvalue()
        case OutputFormat.TABLE:  # pragma: no cover - callers handle TABLE before reaching here
            raise AssertionError("table output is rendered by the caller")


def _strip_nones(data: Any) -> Any:
    """Drop None values recursively; plistlib cannot serialize them."""
    if isinstance(data, dict):
        return {k: _strip_nones(v) for k, v in data.items() if v is not None}
    if isinstance(data, list):
        return [_strip_nones(item) for item in data]
    return data


def token_list_table(tokens: list[AdeTokenPayload], width: int = DEFAULT_TABLE_WIDTH) -> Table:
    """Build the summary table for the ADE integrations list.

    Args:
        tokens: The integrations to show.
        width: The width the table is drawn at; from WIDE_TABLE_WIDTH it adds Blueprint and Expiry.

    """
    wide = width >= WIDE_TABLE_WIDTH
    table = Table(title="ADE Integrations", title_justify="left", box=box.SIMPLE, expand=True)
    table.add_column("ID", style=_BOLD_ITALIC, width=36, no_wrap=True)
    table.add_column("Server Name", no_wrap=True, overflow="ellipsis", ratio=1)
    if wide:
        table.add_column("Blueprint", no_wrap=True, overflow="ellipsis")
    table.add_column("Days Left", justify="right", no_wrap=True)
    if wide:
        table.add_column("Expiry", no_wrap=True)
    table.add_column("Devices", justify="right", no_wrap=True)

    for token in tokens:
        days_left = _EMPTY_CELL if token.days_left is None else str(token.days_left)
        # Expiry renders as a date; the time of day is noise in a summary.
        expiry = (token.access_token_expiry or _EMPTY_CELL)[:10]
        cells = [token.id, token.server_name]
        if wide:
            cells.append(token.blueprint_label)
        cells.append(_expiry_style(token.days_left, days_left))
        if wide:
            cells.append(expiry)
        cells.append(str(token.device_counts.get("total", 0)))
        table.add_row(*cells)
    return table


def _expiry_style(days_left: int | None, text: str) -> str:
    """Colour the days-left cell so an approaching expiry stands out."""
    if days_left is None:
        return text
    if days_left <= 30:
        return f"[error]{text}[/error]"
    if days_left <= 90:
        return f"[warning]{text}[/warning]"
    return text


def token_detail_table(token: AdeTokenPayload) -> Table:
    """Build the detail table for a single ADE integration."""
    table = Table(
        title="ADE Integration Details",
        show_lines=True,
        title_justify="left",
        show_header=False,
    )
    table.add_column("Field", style=_BOLD_ITALIC)
    rows: list[tuple[str, str]] = [
        ("ID", token.id),
        ("Server Name", token.server_name),
        ("Server UUID", token.server_uuid or _EMPTY_CELL),
        ("Blueprint", token.blueprint_label),
        ("Token Expiry", token.access_token_expiry or _EMPTY_CELL),
        ("Days Left", _EMPTY_CELL if token.days_left is None else str(token.days_left)),
        ("Status", token.status or _EMPTY_CELL),
        ("Status Reason", token.status_reason or _EMPTY_CELL),
        ("Admin ID", token.admin_id or _EMPTY_CELL),
        ("Organization", token.org_name or _EMPTY_CELL),
        ("Org Email", token.org_email or _EMPTY_CELL),
        ("Org Phone", token.org_phone or _EMPTY_CELL),
        ("Org Address", token.org_address or _EMPTY_CELL),
        ("Default Email", token.defaults.email or _EMPTY_CELL),
        ("Default Phone", token.defaults.phone or _EMPTY_CELL),
        ("Token File", token.stoken_file_name or _EMPTY_CELL),
        ("Last Device Sync", token.last_device_sync or _EMPTY_CELL),
        ("Device Counts", _device_counts(token)),
        # A real token carries 30+ beta programs; the count keeps the table usable.
        ("AppleSeed Programs", str(len(token.appleseed_beta_enrollments))),
    ]
    for label, value in rows:
        table.add_row(label, value)
    return table


def _device_counts(token: AdeTokenPayload) -> str:
    """Render the per-family device counts as a single cell."""
    if not token.device_counts:
        return _EMPTY_CELL
    return ", ".join(f"{family}: {count}" for family, count in sorted(token.device_counts.items()))


class DeviceSort(StrEnum):
    """The date fields an ADE device list can be sorted by."""

    PROFILE_ASSIGNED = "profile-assigned"
    PROFILE_PUSHED = "profile-pushed"
    DEVICE_ASSIGNED = "device-assigned"
    ENROLLED = "enrolled"

    @property
    def label(self) -> str:
        """The table column title for this date."""
        return {
            DeviceSort.PROFILE_ASSIGNED: "Profile Assigned",
            DeviceSort.PROFILE_PUSHED: "Profile Pushed",
            DeviceSort.DEVICE_ASSIGNED: "Assigned Date",
            DeviceSort.ENROLLED: "Enrolled At",
        }[self]

    def value_of(self, device: AdeDevicePayload) -> str | None:
        """Return the raw ISO 8601 date this key reads from a device."""
        match self:
            case DeviceSort.PROFILE_ASSIGNED:
                return device.profile_assign_time
            case DeviceSort.PROFILE_PUSHED:
                return device.profile_push_time
            case DeviceSort.DEVICE_ASSIGNED:
                return device.device_assigned_date
            case DeviceSort.ENROLLED:
                return device.mdm_device.enrolled_at if device.mdm_device else None


def _parse_time(raw: str | None) -> datetime | None:
    """Parse an API timestamp as UTC when it has no offset; None when absent or malformed."""
    if raw is None:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def sort_devices(devices: list[AdeDevicePayload], key: DeviceSort) -> list[AdeDevicePayload]:
    """Sort devices newest first by a date field; devices without the date go last."""

    def sort_key(device: AdeDevicePayload) -> tuple[bool, float]:
        parsed = _parse_time(key.value_of(device))
        # The API mixes timestamps with and without fractional seconds, so a
        # string comparison would misorder them.
        return (parsed is None, 0.0 if parsed is None else -parsed.timestamp())

    return sorted(devices, key=sort_key)


def _iso_seconds(raw: str | None) -> str:
    """Format a timestamp as ISO 8601 UTC with whole seconds, or the empty-cell dash."""
    parsed = _parse_time(raw)
    if parsed is None:
        return raw or _EMPTY_CELL
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class DeviceColumn(StrEnum):
    """A column of the `ade devices` table, named as `--columns` takes it."""

    SERIAL = "serial"
    MODEL = "model"
    ENROLL_TO = "enroll-to"
    PROFILE = "profile"
    TOKEN = "token"
    DATE = "date"
    DESCRIPTION = "description"
    ASSET_TAG = "asset-tag"
    TAGS = "tags"
    ID = "id"


# The columns shown when the user picks none. Token needs the wide tier.
_NARROW_COLUMNS = (
    DeviceColumn.SERIAL,
    DeviceColumn.MODEL,
    DeviceColumn.ENROLL_TO,
    DeviceColumn.PROFILE,
    DeviceColumn.DATE,
)
_WIDE_COLUMNS = (*_NARROW_COLUMNS[:4], DeviceColumn.TOKEN, DeviceColumn.DATE)
# Columns that share the width the others leave. A long value ends in an ellipsis, as in the UI.
_FLEXIBLE = frozenset(
    {DeviceColumn.MODEL, DeviceColumn.ENROLL_TO, DeviceColumn.TOKEN, DeviceColumn.DESCRIPTION, DeviceColumn.TAGS}
)
_HEADERS = {
    DeviceColumn.SERIAL: "Serial Number",
    DeviceColumn.MODEL: "Model",
    DeviceColumn.ENROLL_TO: "Enroll To",
    DeviceColumn.PROFILE: "Profile",
    DeviceColumn.TOKEN: "Token",
    DeviceColumn.DESCRIPTION: "Description",
    DeviceColumn.ASSET_TAG: "Asset Tag",
    DeviceColumn.TAGS: "Tags",
    DeviceColumn.ID: "ID",
}


def parse_columns(text: str) -> list[DeviceColumn]:
    """Parse a comma-separated list of column names.

    :param text: Names such as ``serial,model,date``.
    :return: The columns in the order given.
    :raises ValueError: A name is unknown or appears twice.
    """
    names = [name.strip().lower() for name in text.split(",") if name.strip()]
    valid = ", ".join(column.value for column in DeviceColumn)
    if not names:
        raise ValueError(f"no columns given; choose from: {valid}")
    columns: list[DeviceColumn] = []
    for name in names:
        try:
            column = DeviceColumn(name)
        except ValueError:
            raise ValueError(f"unknown column {name!r}; choose from: {valid}") from None
        if column in columns:
            raise ValueError(f"column {name!r} is given twice")
        columns.append(column)
    return columns


def _or_empty(value: str | None) -> str:
    """Return the value, or the empty-cell marker when it is missing or blank."""
    return value or _EMPTY_CELL


def _enroll_to(device: AdeDevicePayload, names: Mapping[str, str]) -> str:
    """Return the Blueprint cell: routing, a Blueprint name or id, or the empty marker."""
    if device.use_blueprint_routing:
        return "(routing)"
    if device.blueprint_id:
        return names.get(device.blueprint_id.lower(), device.blueprint_id)
    return _EMPTY_CELL


def _device_cells(
    device: AdeDevicePayload,
    date_key: DeviceSort,
    names: Mapping[str, str],
    *,
    with_time: bool,
) -> dict[DeviceColumn, str]:
    """Return the text of every list-table cell for one device, by column."""
    date = _iso_seconds(date_key.value_of(device))
    return {
        DeviceColumn.SERIAL: device.serial_number,
        DeviceColumn.MODEL: _or_empty(device.model),
        DeviceColumn.ENROLL_TO: _enroll_to(device, names),
        DeviceColumn.PROFILE: _or_empty(device.profile_status).capitalize(),
        DeviceColumn.TOKEN: device.dep_account.server_name if device.dep_account else _EMPTY_CELL,
        DeviceColumn.DATE: date if with_time else date[:10],
        DeviceColumn.DESCRIPTION: _or_empty(device.description),
        DeviceColumn.ASSET_TAG: _or_empty(device.asset_tag),
        DeviceColumn.TAGS: _LIST_SEPARATOR.join(device.tags) if device.tags else _EMPTY_CELL,
        DeviceColumn.ID: str(device.id),
    }


def _add_device_column(table: Table, column: DeviceColumn, date_header: str) -> None:
    """Add one column to the device list table."""
    flexible = column in _FLEXIBLE
    table.add_column(
        date_header if column is DeviceColumn.DATE else _HEADERS[column],
        style=_BOLD_ITALIC if column is DeviceColumn.SERIAL else "",
        no_wrap=True,
        overflow="ellipsis" if flexible else "fold",
        ratio=1 if flexible else None,
    )


def device_list_table(
    devices: list[AdeDevicePayload],
    sort: DeviceSort | None = None,
    blueprint_names: Mapping[str, str] | None = None,
    width: int = DEFAULT_TABLE_WIDTH,
    columns: Sequence[DeviceColumn] | None = None,
) -> Table:
    """Build the summary table for an ADE device list.

    The default columns follow the device list in the Iru web UI. ADE Library Item is
    left out because the API does not return its name. Description, Asset Tag, and
    Tags are available with ``columns``. User is left out: the API gives only a numeric
    user id. The other formats carry them.

    Args:
        devices: The devices to show.
        sort: The date the list is sorted by; the date column shows it instead of the assigned date.
        blueprint_names: Blueprint names by lowercase id; an id missing here is shown as the id.
        width: The width the table is drawn at. Below WIDE_TABLE_WIDTH the default table fits 80
            columns with five columns and a date without the time. From WIDE_TABLE_WIDTH it adds
            Token, and the date gains its time.
        columns: The columns to show, in order. Without it the default for the width applies.

    """
    wide = width >= WIDE_TABLE_WIDTH
    default_columns = _WIDE_COLUMNS if wide else _NARROW_COLUMNS
    chosen = list(columns) if columns else list(default_columns)
    # The narrow table has no room for the time.
    with_time = wide or columns is not None
    names = blueprint_names or {}
    table = Table(
        title="ADE Devices",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        collapse_padding=True,
        pad_edge=False,
        expand=True,
    )
    # The date column follows the sort key, so a sorted list shows the date it is sorted by.
    date_key = sort or DeviceSort.DEVICE_ASSIGNED
    date_header = "Assigned" if date_key is DeviceSort.DEVICE_ASSIGNED else date_key.label
    for column in chosen:
        _add_device_column(table, column, date_header)

    for device in devices:
        values = _device_cells(device, date_key, names, with_time=with_time)
        table.add_row(*(values[column] for column in chosen))
    return table


def device_detail_table(device: AdeDevicePayload) -> Table:
    """Build the detail table for a single ADE device."""
    table = Table(title="ADE Device Details", show_lines=True, title_justify="left", show_header=False)
    table.add_column("Field", style=_BOLD_ITALIC)
    mdm = device.mdm_device
    blueprint = "(blueprint routing)" if device.use_blueprint_routing else _or_empty(device.blueprint_id)
    rows: list[tuple[str, str]] = [
        ("ID", device.id),
        ("Serial Number", device.serial_number),
        ("Model", _or_empty(device.model)),
        ("Description", _or_empty(device.description)),
        ("Color", _or_empty(device.color)),
        ("Device Family", _or_empty(device.device_family)),
        ("OS", _or_empty(device.os)),
        ("Blueprint", blueprint),
        ("ADE Item Override", _or_empty(device.override_dep_profile_id)),
        ("ADE Token", device.dep_account.server_name if device.dep_account else _EMPTY_CELL),
        ("Asset Tag", _or_empty(device.asset_tag)),
        ("Assigned User", _EMPTY_CELL if device.user_id is None else str(device.user_id)),
        ("Profile Status", _or_empty(device.profile_status)),
        ("Profile Assigned", _or_empty(device.profile_assign_time)),
        ("Profile Pushed", _or_empty(device.profile_push_time)),
        ("Assignment Status", _or_empty(device.last_assignment_status)),
        ("Failed Attempts", str(device.failed_assignment_attempts)),
        ("Assigned By", _or_empty(device.device_assigned_by)),
        ("Assigned Date", _or_empty(device.device_assigned_date)),
        ("Enrolled", "yes" if device.is_enrolled else "no (awaiting enrollment)"),
        ("Enrolled Device", _or_empty(mdm.name) if mdm else _EMPTY_CELL),
        ("Enrolled At", _or_empty(mdm.enrolled_at) if mdm else _EMPTY_CELL),
        ("Tags", _LIST_SEPARATOR.join(device.tags) if device.tags else _EMPTY_CELL),
    ]
    for label, value in rows:
        table.add_row(label, value)
    return table


def table_width(console: Console, *, to_file: bool = False) -> int:
    """Return the width a table is drawn at, which decides how many columns it shows.

    An explicit COLUMNS value wins, then the window of a terminal, then 80. A file is not
    interactive, so it takes the window width only when COLUMNS asks for it.
    """
    if to_file:
        columns = os.environ.get("COLUMNS", "")
        return int(columns) if columns.isdigit() else DEFAULT_TABLE_WIDTH
    return console.width


def emit(
    payloads: Sequence[BaseModel],
    format: OutputFormat,
    output: str,
    table: RenderableType,
    *,
    single: bool = False,
) -> None:
    """Write payloads to stdout or a file in the requested format.

    Args:
        payloads: The payloads to render.
        format: The requested output format.
        output: Destination path, or "-" for stdout.
        table: The pre-built table, used when format is TABLE.
        single: Render a lone payload as an object rather than a one-item list.

    """
    if format is OutputFormat.TABLE:
        if output == "-":
            console.print(table)
        else:
            _write(output, render_plain_text(table))
        return

    text = _dump(payloads, format, single=single)
    if output == "-":
        # print adds its own newline, so drop the one the serializer ended with.
        console.print_syntax(text.removesuffix("\n"), syntax=format.to_syntax())
    else:
        _write(output, text)


def _write(output: str, text: str) -> None:
    """Write text to the output path, creating parent directories as needed."""
    path = Path(output).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    console.print_success(f"Wrote {path}")
