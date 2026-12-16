"""Entry point for running the IdeaGo server.

Usage: uv run python -m ideago
"""

import uvicorn

from ideago.api.app import create_app
from ideago.config.settings import get_settings
from ideago.observability.log_config import setup_logging


def main() -> None:
    settings = get_settings()
    setup_logging(settings)
    app = create_app()
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        # Behind a reverse proxy, uvicorn only trusts X-Forwarded-* from
        # 127.0.0.1 by default. In Docker the proxy is a different container
        # with a different address, so the headers were ignored and
        # request.client.host resolved to the proxy. That silently poisoned
        # audit-log IPs and the remoteip passed to Turnstile.
        proxy_headers=settings.trust_proxy_headers,
        forwarded_allow_ips=settings.get_forwarded_allow_ips(),
    )


if __name__ == "__main__":
    main()
