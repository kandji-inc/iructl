import typer

from .commands import app as commands_app
from .device import app as device_app

__all__ = ["app"]

app = typer.Typer(rich_markup_mode="rich", help="Interact with Apple Automated Device Enrollment integrations.")
app.add_typer(commands_app)
app.add_typer(device_app)
