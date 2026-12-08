import re
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

type NormalizedUuid = Annotated[str, AfterValidator(str.lower)]
type ApiPayload = CustomProfilePayload | CustomScriptPayload | CustomAppPayload

_UPLOAD_TOKEN_RE = re.compile(r"_[0-9a-fA-F]+(\.[^.]+)$")


class _PayloadBase(BaseModel):
    """Common Pydantic config for payload-related models."""

    model_config = ConfigDict(extra="ignore")


class CustomProfilePayload(_PayloadBase):
    """Payload model for custom profiles API endpoints."""

    @field_validator("profile", mode="after")
    @classmethod
    def tabs_to_spaces(cls, v: str) -> str:
        return v.expandtabs(tabsize=4)

    id: NormalizedUuid
    name: str
    active: bool
    profile: str
    mdm_identifier: str
    created_at: str
    updated_at: str
    runs_on_mac: bool = False
    runs_on_iphone: bool = False
    runs_on_ipad: bool = False
    runs_on_tv: bool = False
    runs_on_vision: bool = False
    runs_on_android: bool = False
    runs_on_windows: bool = False


class CustomScriptPayload(_PayloadBase):
    """Payload model for custom script API endpoints."""

    id: NormalizedUuid
    name: str
    active: bool
    execution_frequency: str
    restart: bool
    script: str
    remediation_script: str
    created_at: str
    updated_at: str
    show_in_self_service: bool | None = False
    self_service_category_id: str | None = None
    self_service_recommended: bool | None = None


class CustomAppPayload(_PayloadBase):
    """Payload model for custom app library API endpoints."""

    id: NormalizedUuid
    name: str
    sha256: str
    file_key: str
    file_url: str
    file_size: int
    file_updated: str
    install_type: str = Field(description="Installation type", pattern="^(package|zip|image)$")
    install_enforcement: str = Field(
        description="Install enforcement type", pattern="^(install_once|continuously_enforce|no_enforcement)$"
    )
    unzip_location: str | None = None
    restart: bool
    audit_script: str
    preinstall_script: str
    postinstall_script: str
    active: bool
    created_at: str
    updated_at: str
    show_in_self_service: bool | None = False
    self_service_category_id: str | None = None
    self_service_recommended: bool | None = None

    @field_validator("unzip_location", mode="after")
    @classmethod
    def blank_unzip_location_to_none(cls, v: str | None) -> str | None:
        """The API returns "" for non-zip apps; normalize the sentinel to None."""
        return v or None

    @property
    def file_name(self) -> str:
        """The installer file name with the upload endpoint's per-upload token removed."""
        return _UPLOAD_TOKEN_RE.sub(r"\1", Path(self.file_key).name)


class CustomAppUploadPayload(_PayloadBase):
    """Payload model for app binary upload results"""

    name: str
    expires: str
    post_url: str
    post_data: dict[str, str]
    file_key: str


class SelfServiceCategoryPayload(_PayloadBase):
    """Payload model for self-service categories API endpoints."""

    id: str
    name: str


class BlueprintPayload(_PayloadBase):
    """Payload model for the blueprints list API endpoint."""

    id: NormalizedUuid
    name: str
    type: str


class UserPayload(_PayloadBase):
    """Payload model for the user directory list endpoint."""

    id: NormalizedUuid
    email: str
    name: str | None = None
    # TODO(deprecated-user-id): the ADE assignment endpoint accepts only this integer and answers
    # "User_id should be int." to the UUID in ``id``. Remove this field, and the use in
    # _cli/ade/users.py, once the API accepts the UUID. Search the code for the TODO tag.
    deprecated_user_id: str | None = None
    archived: bool = False
    active: bool = True


class AdeBlueprintRef(_PayloadBase):
    """The blueprint summary nested in ADE payloads."""

    id: NormalizedUuid
    name: str


class AdeDefaults(_PayloadBase):
    """The contact defaults applied to devices enrolled through an ADE token."""

    email: str | None = None
    phone: str | None = None


class AdeSeedRef(_PayloadBase):
    """An AppleSeed beta program the ADE token is enrolled in."""

    title: str
    os: str


class AdeMdmDevice(_PayloadBase):
    """The enrolled device record linked to an ADE device, absent until enrollment."""

    id: NormalizedUuid
    name: str
    enrolled_at: str | None = None
    enrollment_status: int | None = None
    # Present on some endpoints only; the numeric enrollment_status is universal.
    status: str | None = None
    deferred_install: bool = False
    is_missing: bool = False
    is_removed: bool = False


class AdeDepAccountRef(_PayloadBase):
    """The ADE token summary nested in an ADE device payload."""

    id: NormalizedUuid
    server_name: str


class AdeTokenPayload(_PayloadBase):
    """Payload model for the Apple ADE integration API endpoints."""

    id: NormalizedUuid
    server_name: str
    server_uuid: str | None = None
    # Null while use_blueprint_routing is true; the two are mutually exclusive.
    blueprint: AdeBlueprintRef | None = None
    use_blueprint_routing: bool = False
    access_token_expiry: str | None = None
    days_left: int | None = None
    admin_id: str | None = None
    org_name: str | None = None
    org_email: str | None = None
    org_phone: str | None = None
    org_address: str | None = None
    org_type: str | None = None
    stoken_file_name: str | None = None
    last_device_sync: str | None = None
    defaults: AdeDefaults = AdeDefaults()
    status: str | None = None
    status_reason: str | None = None
    status_received_at: str | None = None
    device_counts: dict[str, int] = {}
    appleseed_beta_enrollments: list[AdeSeedRef] = []

    @property
    def blueprint_label(self) -> str:
        """Display label for the enrollment target: the blueprint name, or routing."""
        if self.use_blueprint_routing:
            return "(blueprint routing)"
        return self.blueprint.name if self.blueprint else "(none)"


class AdeDevicePayload(_PayloadBase):
    """Payload model for the Apple ADE device API endpoints."""

    id: NormalizedUuid
    serial_number: str
    blueprint_id: str | None = None
    use_blueprint_routing: bool = False
    # Null until the device enrolls; a populated record means it has checked in.
    mdm_device: AdeMdmDevice | None = None
    # The API docs describe a UUID, but live responses return an integer row id.
    user_id: int | str | None = None
    tags: list[str] = []
    dep_account: AdeDepAccountRef | None = None
    override_dep_profile_id: str | None = None
    asset_tag: str | None = None
    color: str | None = None
    description: str | None = None
    device_assigned_by: str | None = None
    device_assigned_date: str | None = None
    device_family: str | None = None
    model: str | None = None
    os: str | None = None
    profile_assign_time: str | None = None
    profile_push_time: str | None = None
    profile_status: str | None = None
    last_assignment_status: str | None = None
    failed_assignment_attempts: int = 0
    assignment_status_received_at: str | None = None

    @field_validator("os", mode="after")
    @classmethod
    def apple_os_name(cls, value: str | None) -> str | None:
        """Rename the API's OSX to macOS, which is the name Apple uses."""
        return "macOS" if value == "OSX" else value

    @property
    def is_enrolled(self) -> bool:
        """Whether the device has enrolled; a null mdm_device means it is still awaiting enrollment."""
        return self.mdm_device is not None


type ListablePayload = ApiPayload | BlueprintPayload | AdeTokenPayload | AdeDevicePayload


class PayloadList[PayloadType: ListablePayload](BaseModel):
    """Payload model for the syncable list endpoints."""

    count: int = 0
    next: str | None = None
    previous: str | None = None
    results: list[PayloadType] = []
