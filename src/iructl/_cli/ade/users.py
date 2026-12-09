"""Turn an email or short username into the user id the ADE endpoints take."""

import logging
from uuid import UUID

import typer

from iructl._console import OutputConsole
from iructl.api import ApiConfig, UsersResource

console = OutputConsole(logging.getLogger(__name__))


def needs_lookup(value: str | None) -> bool:
    """Tell whether a --user-id value is a name or email rather than an id."""
    if value is None or value == "" or value.isdigit():
        return False
    try:
        UUID(value)
    except ValueError:
        return True
    return False


def resolve_user(config: ApiConfig, value: str | None, *, numeric: bool = False) -> str | None:
    """Return the user id for an id, an email, or a username.

    A UUID, a numeric id, or an empty value is returned as given. A value with an ``@`` must equal a user's
    email. Any other value must equal the part of an email before the ``@``. Case does not
    count. A lookup that does not find exactly one user exits, so a device is never assigned
    to a guessed user.

    :param config: The API configuration.
    :param value: What the user passed to --user-id.
    :param numeric: Return the integer id the assignment endpoint needs, not the UUID.
        TODO(deprecated-user-id): the integer is the directory's ``deprecated_user_id``. The
        API accepts only that on assignment today. Drop this parameter, and always return the
        UUID, once the API accepts the UUID there.
    :return: The user's id, or the value unchanged when it needs no lookup.
    :raises typer.Exit: No user, or more than one, matches.
    """
    if value is None or not needs_lookup(value):
        return value
    wanted = value.lower()
    with UsersResource(config) as users:
        found = users.find(wanted if "@" in wanted else f"{wanted}@")
    matches = [
        user
        for user in found
        if (user.email.lower() if "@" in wanted else user.email.lower().partition("@")[0]) == wanted
    ]
    if not matches:
        console.print_error(f"No unarchived user matches {value!r}. Pass an email, a username, or the user id.")
        raise typer.Exit(1)
    if len(matches) > 1:
        emails = ", ".join(user.email for user in matches)
        console.print_error(f"More than one user matches {value!r}: {emails}. Pass the full email.")
        raise typer.Exit(1)
    if not numeric:
        return str(matches[0].id)
    # TODO(deprecated-user-id): see the ``numeric`` parameter above.
    number = matches[0].deprecated_user_id
    if not number:
        console.print_error(f"{matches[0].email} has no numeric user id, so the API cannot assign it.")
        raise typer.Exit(1)
    return number
