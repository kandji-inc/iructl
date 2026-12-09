import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode

from .payload import AdeDevicePayload, AdeTokenPayload, PayloadList
from .resource_base import ResourceBase

# The .p7m service token downloaded from Apple Business.
_TOKEN_CONTENT_TYPE = "application/pkcs7-mime"

logger = logging.getLogger(__name__)


# The API allows many requests per hour, but each page is slow; four overlap them without flooding it.
_MAX_PAGE_WORKERS = 4
_PAGE_PARAMETER = re.compile(r"([?&]page=)(\d+)")


def _numbered_page_urls(first: PayloadList, limit: int | None) -> list[str] | None:
    """List the URLs of pages 2 onward, or None when they cannot be known ahead.

    The page count comes from the total on the first page. A link without a
    page number (offset or cursor links) returns None.
    """
    if not first.next or not first.results:
        return []
    match = _PAGE_PARAMETER.search(first.next)
    if match is None:
        return None
    wanted = math.ceil(first.count / len(first.results))
    if limit is not None:
        wanted = min(wanted, math.ceil(limit / len(first.results)))
    return [
        _PAGE_PARAMETER.sub(lambda found, number=number: f"{found.group(1)}{number}", first.next, count=1)
        for number in range(int(match.group(2)), wanted + 1)
    ]


def _query(**filters: str | int | None) -> str:
    """Build a query string from the set filters, dropping any left as None."""
    present = {key: str(value) for key, value in filters.items() if value is not None}
    return f"?{urlencode(present)}" if present else ""


def _update_body(
    current: AdeTokenPayload,
    *,
    blueprint_id: str | None,
    phone: str | None,
    email: str | None,
    use_blueprint_routing: bool | None,
) -> dict[str, str | bool | None]:
    """Build the ADE integration update body: the current values with the given ones applied.

    Raises:
        ValueError: Raised when the update leaves Blueprint Routing without naming a Blueprint.

    """
    if use_blueprint_routing is not None:
        routing = use_blueprint_routing
    else:
        # Naming a blueprint leaves routing; otherwise keep the current mode.
        routing = current.use_blueprint_routing and blueprint_id is None
    body: dict[str, str | bool | None] = {"use_blueprint_routing": routing}
    # A contact the token lacks is left out; null would blank it or fail validation.
    for key, given, stored in (("phone", phone, current.defaults.phone), ("email", email, current.defaults.email)):
        if (value := stored if given is None else given) is not None:
            body[key] = value
    if routing:
        # Routing and a specific blueprint are mutually exclusive.
        body["blueprint_id"] = None
        return body
    current_blueprint = current.blueprint.id if current.blueprint else None
    body["blueprint_id"] = current_blueprint if blueprint_id is None else blueprint_id
    if body["blueprint_id"] is None:
        raise ValueError("Leaving Blueprint Routing needs a Blueprint; pass --blueprint.")
    return body


class AppleAdeResource(ResourceBase):
    """An API client wrapper for the Apple Automated Device Enrollment endpoints.

    Covers both the ADE integrations (tokens) and the device records assigned to
    them.

    Attributes:
        client (ApiClient): An ApiClient object with an open Session

    Methods:
        list: Retrieve every ADE integration
        get: Retrieve a single ADE integration
        create: Create a new ADE integration from a service token file
        delete: Delete an ADE integration
        update: Update an ADE integration's default blueprint and contact details
        renew: Renew an ADE integration with a new service token file
        public_key: Retrieve the public key certificate used to link a device management service
        list_devices: Retrieve ADE device records, optionally filtered
        get_device: Retrieve a single ADE device record
        update_device: Update an ADE device's assignment details

    """

    _path = "/api/v1/integrations/apple/ade"

    def _paginate[PayloadType: AdeTokenPayload | AdeDevicePayload](
        self,
        path: str,
        payload_type: type[PayloadType],
        limit: int | None = None,
    ) -> PayloadList[PayloadType]:
        """Collect pages of a paginated endpoint by following the next link.

        Args:
            path (str): The first page's path, including any query string.
            payload_type (type): The payload model each result is parsed into.
            limit (int | None): Stop after this many results; None collects every page.

        Returns:
            PayloadList: An object containing all combined results

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """

        def fetch(url: str) -> PayloadList[PayloadType]:
            response = self.client.get(url)
            return PayloadList[payload_type].model_validate_json(response.content)

        first = fetch(path)
        all_results = PayloadList[payload_type](count=first.count, results=list(first.results))

        remaining = _numbered_page_urls(first, limit)
        if remaining is not None:
            # The first page told us how many pages exist, so the rest need not wait for each other.
            with ThreadPoolExecutor(max_workers=_MAX_PAGE_WORKERS) as pool:
                for page in pool.map(fetch, remaining):
                    all_results.results.extend(page.results)
        else:
            # A link we cannot count ahead from must be followed one page at a time.
            next_page = first.next
            while next_page and (limit is None or len(all_results.results) < limit):
                page = fetch(next_page)
                all_results.results.extend(page.results)
                next_page = page.next

        if limit is not None:
            all_results.results = all_results.results[:limit]
        elif len(all_results.results) != first.count:
            # Devices added or removed mid-listing, or a short page, leave the export incomplete.
            logger.warning(
                f"Retrieved {len(all_results.results)} of {first.count} records; the listing may be incomplete."
            )
        return all_results

    def list(self) -> PayloadList[AdeTokenPayload]:
        """Retrieve a list of all ADE integrations.

        Returns:
            PayloadList: An object containing all combined results

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        return self._paginate(f"{self._path}/", AdeTokenPayload)

    def get(self, ade_token_id: str) -> AdeTokenPayload:
        """Retrieve a single ADE integration.

        Args:
            ade_token_id (str): UUID of the ADE integration.

        Returns:
            AdeTokenPayload: The requested ADE integration

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        response = self.client.get(f"{self._path}/{ade_token_id}")
        return AdeTokenPayload.model_validate_json(response.content)

    def create(self, *, blueprint_id: str, phone: str, email: str, file: Path) -> AdeTokenPayload:
        """Create a new ADE integration from a service token file.

        Args:
            blueprint_id (str): UUID of the default Blueprint for enrolled devices.
            phone (str): Contact phone number for the integration.
            email (str): Contact email address for the integration.
            file (Path): The .p7m service token downloaded from Apple Business.

        Returns:
            AdeTokenPayload: The newly created ADE integration

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        body = {"blueprint_id": blueprint_id, "phone": phone, "email": email}
        with file.open("rb") as token_file:
            response = self.client.post(
                f"{self._path}/",
                data=body,
                files=[("file", (file.name, token_file, _TOKEN_CONTENT_TYPE))],
            )
        return AdeTokenPayload.model_validate_json(response.content)

    def delete(self, ade_token_id: str) -> None:
        """Delete an ADE integration.

        Deleting an integration unassigns every ADE device record attached to
        it. The devices stay in Apple Business, but they lose their
        Blueprint and user assignment in Iru.

        Args:
            ade_token_id (str): UUID of the ADE integration to delete.

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails

        """
        self.client.delete(f"{self._path}/{ade_token_id}")

    def update(
        self,
        ade_token_id: str,
        *,
        blueprint_id: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        use_blueprint_routing: bool | None = None,
    ) -> AdeTokenPayload:
        """Update an ADE integration's default Blueprint and contact details.

        The endpoint rejects a partial body -- phone and email are required on
        every request -- so the current integration is fetched first and the
        given arguments are applied over it. Omitting a field keeps its current
        value rather than blanking it.

        Args:
            ade_token_id (str): UUID of the ADE integration.
            blueprint_id (str | None): UUID of the default Blueprint.
            phone (str | None): Contact phone number.
            email (str | None): Contact email address.
            use_blueprint_routing (bool | None): Enroll via Blueprint Routing
                instead of a specific Blueprint.

        Returns:
            AdeTokenPayload: The updated ADE integration

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        current = self.get(ade_token_id)

        body = _update_body(
            current,
            blueprint_id=blueprint_id,
            phone=phone,
            email=email,
            use_blueprint_routing=use_blueprint_routing,
        )

        response = self.client.patch(f"{self._path}/{ade_token_id}", json=body)
        return AdeTokenPayload.model_validate_json(response.content)

    def renew(
        self,
        ade_token_id: str,
        *,
        file: Path,
        blueprint_id: str | None = None,
        phone: str | None = None,
        email: str | None = None,
    ) -> AdeTokenPayload:
        """Renew an ADE integration with a new service token file.

        The endpoint requires the blueprint and contact fields alongside the file,
        but a renewal normally keeps them all, so the current integration is
        fetched and its values are reused for anything not given.

        Args:
            ade_token_id (str): UUID of the ADE integration to renew.
            file (Path): The new .p7m service token from Apple Business.
            blueprint_id (str | None): UUID of the default Blueprint. Defaults to
                the integration's current Blueprint.
            phone (str | None): Contact phone number. Defaults to the current one.
            email (str | None): Contact email address. Defaults to the current one.

        Returns:
            AdeTokenPayload: The renewed ADE integration

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        current = self.get(ade_token_id)

        body: dict[str, str] = {}
        # A contact the token lacks is left out rather than sent blank.
        for key, given, stored in (("phone", phone, current.defaults.phone), ("email", email, current.defaults.email)):
            if value := stored if given is None else given:
                body[key] = value
        # Form data carries no null, so a routing token simply omits the blueprint.
        resolved_blueprint = blueprint_id or (current.blueprint.id if current.blueprint else None)
        if resolved_blueprint is not None:
            body["blueprint_id"] = resolved_blueprint
        # A named blueprint replaces routing; the two are mutually exclusive.
        if current.use_blueprint_routing and blueprint_id is None:
            body["use_blueprint_routing"] = "true"

        with file.open("rb") as token_file:
            response = self.client.post(
                f"{self._path}/{ade_token_id}/renew",
                data=body,
                files=[("file", (file.name, token_file, _TOKEN_CONTENT_TYPE))],
            )
        return AdeTokenPayload.model_validate_json(response.content)

    def public_key(self) -> str:
        """Retrieve the public key certificate used to link a device management service.

        Returns:
            str: The PEM-encoded certificate, ready to save as a .pem file

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails

        """
        response = self.client.get(f"{self._path}/public_key/")
        # Unlike every other endpoint here, this one returns the raw PEM body
        # rather than JSON, so the text is used as-is.
        return response.text

    def list_devices(
        self,
        *,
        ade_token_id: str | None = None,
        blueprint_id: str | None = None,
        user_id: str | None = None,
        device_family: str | None = None,
        model: str | None = None,
        os: str | None = None,
        profile_status: str | None = None,
        serial_number: str | None = None,
        limit: int | None = None,
    ) -> PayloadList[AdeDevicePayload]:
        """Retrieve ADE device records, optionally filtered.

        Passing ade_token_id queries that integration's own devices endpoint;
        omitting it queries every ADE device in the tenant.

        Args:
            ade_token_id (str | None): UUID of an ADE integration to scope to.
            blueprint_id (str | None): Return devices containing this Blueprint id.
            user_id (str | None): Exact match on the assigned user id.
            device_family (str | None): iPad, iPhone, iPod, Mac, AppleTV, or Vision.
            model (str | None): Return devices whose model contains this string.
            os (str | None): iOS, iPadOS, macOS, tvOS, or visionOS. OSX is also accepted.
            profile_status (str | None): assigned, empty, pushed, or removed.
            serial_number (str | None): The serial number. The API documents partial matching, but a live tenant
                matches the whole number only, and case counts.
            limit (int | None): Return at most this many devices and stop requesting
                pages once they are collected. None returns every device. The count
                attribute of the result always holds the total that matched.

        Returns:
            PayloadList: An object containing the collected results

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        query = _query(
            blueprint_id=blueprint_id,
            user_id=user_id,
            device_family=device_family,
            model=model,
            # The API only knows the name OSX.
            os="OSX" if os is not None and os.lower() == "macos" else os,
            profile_status=profile_status,
            serial_number=serial_number,
        )
        if ade_token_id is not None:
            return self._paginate(f"{self._path}/{ade_token_id}/devices/{query}", AdeDevicePayload, limit)
        return self._paginate(f"{self._path}/devices{query}", AdeDevicePayload, limit)

    def get_device(self, device_id: str) -> AdeDevicePayload:
        """Retrieve a single ADE device record.

        Args:
            device_id (str): UUID of the ADE device record.

        Returns:
            AdeDevicePayload: The requested ADE device

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        response = self.client.get(f"{self._path}/devices/{device_id}")
        return AdeDevicePayload.model_validate_json(response.content)

    def update_device(
        self,
        device_id: str,
        *,
        blueprint_id: str | None = None,
        asset_tag: str | None = None,
        user_id: str | None = None,
        use_blueprint_routing: bool | None = None,
        override_dep_profile_id: str | None = None,
        clear_override: bool = False,
    ) -> AdeDevicePayload:
        """Update an ADE device's Blueprint, ADE Library Item, user, or asset tag.

        Only the arguments provided are sent, so an unset field keeps its current
        value. Clearing the ADE Library Item override needs an explicit null, so
        clear_override sends it rather than overloading the None default.

        Unlike ``update``, this endpoint accepts a partial body, so it needs no
        read-modify-write. Both behaviours are confirmed against a live tenant;
        the asymmetry is the API's, not an oversight here.

        Args:
            device_id (str): UUID of the ADE device record.
            blueprint_id (str | None): UUID of the Blueprint to assign.
            asset_tag (str | None): Asset tag to record on the device. Pass an
                empty string to clear it.
            user_id (str | None): Numeric ID of the user to assign. The API has no way to
                unassign a user.
            use_blueprint_routing (bool | None): Assign to Blueprint Routing
                instead of a specific Blueprint.
            override_dep_profile_id (str | None): UUID of an ADE Library Item to
                assign, unlinking the device from its Blueprint.
            clear_override (bool): Re-link the ADE Library Item to the Blueprint
                or Blueprint Routing by sending an explicit null.

        Returns:
            AdeDevicePayload: The updated ADE device

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        body: dict[str, str | bool | None] = {}
        if blueprint_id is not None:
            body["blueprint_id"] = blueprint_id
        if asset_tag is not None:
            # The API rejects a blank string, so an empty value clears the field
            # with an explicit null instead.
            body["asset_tag"] = asset_tag or None
        if user_id is not None:
            # Sent as given. The API cannot unassign: null gets 400 "This field may not be null."
            # and "" gets 400 "User_id should be int.".
            body["user_id"] = user_id
        if use_blueprint_routing is not None:
            body["use_blueprint_routing"] = use_blueprint_routing
        if clear_override:
            body["override_dep_profile_id"] = None
        elif override_dep_profile_id is not None:
            body["override_dep_profile_id"] = override_dep_profile_id

        response = self.client.patch(f"{self._path}/devices/{device_id}", json=body)
        return AdeDevicePayload.model_validate_json(response.content)
