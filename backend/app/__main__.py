"""Start the API server: python -m app

We set up JSON logging before uvicorn starts, so that all lines are JSON.
"""

import uvicorn

from app.config import Settings
from app.logs import configure_logging


def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_config=None,
    )


if __name__ == "__main__":
    main()
