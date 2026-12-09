from urllib.parse import urlencode

from pydantic import TypeAdapter

from .payload import UserPayload
from .resource_base import ResourceBase

_users = TypeAdapter(list[UserPayload])


class UsersResource(ResourceBase):
    """An API client wrapper for the user directory endpoint.

    Attributes:
        client (ApiClient): An ApiClient object with an open Session

    Methods:
        find: Retrieve the unarchived users whose email contains a string

    """

    _path = "/api/v1/users"

    def find(self, fragment: str) -> list[UserPayload]:
        """Retrieve the unarchived users whose email contains a string.

        Only the first page (300 users) is read. A fragment such as ``name@`` matches a
        handful of users, so a longer result means the fragment is too short to be useful.

        Args:
            fragment (str): Text the email must contain.

        Returns:
            list[UserPayload]: The matching users

        Raises:
            ApiClientError: Raised if a ApiClient has not been opened
            HTTPError: Raised when the HTTP request returns an unsuccessful status code
            ConnectionError: Raised when the API connection fails
            ValidationError: Raised when the response does not match the expected schema

        """
        query = urlencode({"email": fragment, "archived": "false"})
        response = self.client.get(f"{self._path}?{query}")
        return _users.validate_python(response.json()["results"])
