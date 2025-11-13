from __future__ import annotations

from app import create_app
from app.config import Settings

app = create_app()


if __name__ == "__main__":
    settings: Settings = app.config["APP_SETTINGS"]
    app.run(host="0.0.0.0", port=settings.port, debug=True)
