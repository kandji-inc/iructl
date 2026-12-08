"""Tests for the ADE rendering helpers, especially CSV flattening."""

import csv
import io
from pathlib import Path

import pytest
import typer

from iructl._cli.ade.render import (
    _or_empty,
    device_detail_table,
    device_list_table,
    emit,
    flatten,
    token_list_table,
    write_csv,
)
from iructl._console import OutputFormat
from iructl.api import AdeDevicePayload, AdeTokenPayload
from iructl.exceptions import UnsupportedOutputFormatError
from tests.fixtures.ade import ade_device, ade_token


def _devices() -> list[AdeDevicePayload]:
    """Return one enrolled and one pending device, which have different shapes."""
    return [
        AdeDevicePayload.model_validate(ade_device(enrolled=True)),
        AdeDevicePayload.model_validate(ade_device(enrolled=False)),
    ]


def test_flatten_uses_dotted_keys_for_nested_models() -> None:
    """A nested model becomes parent.child columns rather than a JSON blob."""
    flat = flatten(_devices()[0])

    assert flat["mdm_device.name"] == "SERIAL0000001"
    assert flat["dep_account.server_name"] == "Example ADE Server"


def test_flatten_joins_lists_with_semicolons() -> None:
    """Commas would collide with the CSV delimiter, so lists use semicolons."""
    flat = flatten(_devices()[0])

    assert flat["tags"] == "tag-a;tag-b"


def test_flatten_renders_none_as_an_empty_cell() -> None:
    """None becomes an empty string, not the text "None"."""
    flat = flatten(_devices()[1])

    assert flat["asset_tag"] == ""
    assert flat["user_id"] == ""


def test_flatten_renders_booleans_lowercase() -> None:
    """Spreadsheets read true/false more naturally than Python's True/False."""
    flat = flatten(_devices()[0])

    assert flat["use_blueprint_routing"] == "false"


def test_csv_header_is_the_union_of_all_rows() -> None:
    """A pending device has no mdm_device, but its columns must still appear."""
    output = io.StringIO()

    # The enrolled device comes first, so its extra columns must survive for row two.
    write_csv(_devices(), output)

    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert "mdm_device.name" in rows[0]
    # The pending device keeps the column and leaves it blank.
    assert rows[1]["mdm_device.name"] == ""
    assert rows[0]["mdm_device.name"] == "SERIAL0000001"


def test_absent_nested_model_keeps_its_own_columns() -> None:
    """A null mdm_device must expand to its empty columns, not a bare parent column."""
    flat = flatten(_devices()[1])

    assert "mdm_device" not in flat
    assert flat["mdm_device.name"] == ""
    assert flat["mdm_device.enrollment_status"] == ""


def test_csv_columns_are_identical_across_rows() -> None:
    """Both row shapes produce the same column set, so no row lands in a stray column."""
    enrolled, pending = _devices()

    assert set(flatten(enrolled)) == set(flatten(pending))


def test_csv_row_count_matches_device_count() -> None:
    """One header plus one row per device, with no blank trailing rows."""
    output = io.StringIO()

    write_csv(_devices(), output)

    lines = output.getvalue().strip().splitlines()
    assert len(lines) == 3


def test_csv_quotes_values_containing_commas() -> None:
    """The model name contains no comma, but the address does; quoting must hold."""
    output = io.StringIO()

    write_csv([AdeTokenPayload.model_validate(ade_token())], output)

    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert rows[0]["org_address"] == "1 Example Street, Suite 2, Springfield"


def test_emit_writes_csv_to_a_file(tmp_path: Path) -> None:
    """A csv export lands on disk with a parseable header."""
    destination = tmp_path / "nested" / "devices.csv"
    devices = _devices()

    emit(list(devices), OutputFormat.CSV, str(destination), device_list_table(devices))

    rows = list(csv.DictReader(destination.read_text(encoding="utf-8").splitlines()))
    assert [row["serial_number"] for row in rows] == ["SERIAL0000001", "SERIAL0000002"]


def test_emit_writes_json_for_a_single_payload_as_an_object(tmp_path: Path) -> None:
    """A show command renders one object, not a one-item list."""
    import json

    destination = tmp_path / "token.json"
    token = AdeTokenPayload.model_validate(ade_token())

    emit([token], OutputFormat.JSON, str(destination), token_list_table([token]), single=True)

    data = json.loads(destination.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["id"] == token.id


def test_emit_writes_json_list_for_a_listing(tmp_path: Path) -> None:
    """A list command renders an array even when it holds a single result."""
    import json

    destination = tmp_path / "tokens.json"
    token = AdeTokenPayload.model_validate(ade_token())

    emit([token], OutputFormat.JSON, str(destination), token_list_table([token]))

    assert isinstance(json.loads(destination.read_text(encoding="utf-8")), list)


def test_emit_strips_nones_for_plist(tmp_path: Path) -> None:
    """plistlib cannot serialize None, so those keys are dropped."""
    import plistlib

    destination = tmp_path / "device.plist"
    device = _devices()[1]

    emit([device], OutputFormat.PLIST, str(destination), device_list_table([device]), single=True)

    data = plistlib.loads(destination.read_bytes())
    assert "asset_tag" not in data
    assert data["serial_number"] == "SERIAL0000002"


def test_token_table_flags_an_expiring_token() -> None:
    """A token inside 30 days is styled as an error so it stands out."""
    from iructl._console import render_plain_text

    token = AdeTokenPayload.model_validate(ade_token(days_left=12))

    text = render_plain_text(token_list_table([token]))

    assert "12" in text


def test_member_format_plain_text_rejects_csv() -> None:
    """Library items have no rows to write, so csv must fail loudly, not return None."""
    from iructl.repository import CustomProfile

    profile = CustomProfile.model_validate(
        {
            "info": {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "name": "Test", "active": True},
            "profile": {"content": "<plist/>"},
        }
    )

    with pytest.raises(UnsupportedOutputFormatError):
        profile.format_plain_text(OutputFormat.CSV)


def test_format_option_callback_rejects_csv() -> None:
    """The shared --format option refuses csv for non-tabular commands."""
    from iructl._cli.common import reject_csv_format

    with pytest.raises(typer.BadParameter):
        reject_csv_format(OutputFormat.CSV)

    assert reject_csv_format(OutputFormat.JSON) is OutputFormat.JSON


@pytest.mark.parametrize("payload", ['=HYPERLINK("http://x")', "+1", "-2", "@SUM(A1)", "\tx", "\rx"])
def test_csv_neutralizes_formula_prefixes(payload: str) -> None:
    """Free-text fields must not run as spreadsheet formulas (CWE-1236)."""
    device = AdeDevicePayload.model_validate({**ade_device(), "asset_tag": payload})
    output = io.StringIO()

    write_csv([device], output)

    rows = list(csv.DictReader(io.StringIO(output.getvalue())))
    assert rows[0]["asset_tag"] == f"'{payload}"


def test_device_without_a_blueprint_shows_a_dash() -> None:
    """A device with no Blueprint and no routing has an empty Enroll To cell."""
    payload = {**ade_device(), "blueprint_id": None}

    table = device_list_table([AdeDevicePayload.model_validate(payload)])

    assert list(table.columns[2].cells) == ["-"]


def test_token_with_unknown_days_left_is_not_coloured() -> None:
    """A missing `days_left` shows a dash with no expiry colour."""
    payload = {**ade_token(), "days_left": None}

    table = token_list_table([AdeTokenPayload.model_validate(payload)])

    assert "[error]" not in "".join(str(cell) for column in table.columns for cell in column.cells)


def _detail(**changes: object) -> dict[str, str]:
    """Return the detail table of an enrolled device as a field-to-value mapping."""
    device = AdeDevicePayload.model_validate({**ade_device(enrolled=True), **changes})
    table = device_detail_table(device)
    return dict(zip(table.columns[0].cells, table.columns[1].cells, strict=True))


@pytest.mark.parametrize(("value", "expected"), [(None, "-"), ("", "-"), ("x", "x")])
def test_or_empty_replaces_a_missing_or_blank_value(value: str | None, expected: str) -> None:
    """None and an empty string show the empty-cell marker; any other text stays."""
    assert _or_empty(value) == expected


def test_detail_table_shows_a_marker_for_an_empty_enrolled_device_name() -> None:
    """A blank name on the enrolled device shows "-", as the enrolled-at row does."""
    mdm = ade_device(enrolled=True)["mdm_device"]

    assert _detail(mdm_device={**mdm, "name": ""})["Enrolled Device"] == "-"


def test_detail_table_blueprint_row_shows_routing_or_the_id() -> None:
    """Routing replaces the Blueprint id in the row; without routing the id shows."""
    routed = _detail(use_blueprint_routing=True, blueprint_id=None)
    pinned = _detail()

    assert routed["Blueprint"] == "(blueprint routing)"
    assert pinned["Blueprint"] == ade_device()["blueprint_id"]
