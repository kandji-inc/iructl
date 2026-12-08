"""Show why the API rejected an ADE request."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

import requests
import typer

from iructl._console import OutputConsole

console = OutputConsole(logging.getLogger(__name__))

# A validation message is short; a longer body is probably an HTML error page.
_MAX_BODY = 500


@contextmanager
def explain_http_errors() -> Iterator[None]:
    """Turn an HTTP error into a message with the API's reason, and exit 1.

    The generic handler prints only the status line, which hides what the API
    rejected. The body of a 4xx response holds the field and the reason.
    """
    try:
        yield
    except requests.HTTPError as error:
        response = error.response
        if response is None or response.status_code < 400 or response.status_code >= 500:
            raise
        body = " ".join(response.text.split())[:_MAX_BODY]
        console.print_error(f"The API rejected the request ({response.status_code}): {body or 'no details given'}")
        raise typer.Exit(1) from error
