"""Standalone entry point for the short-term market dashboard."""
import asyncio
import os
import socket
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api import Dashboard, router
from .review_api import router as review_router


async def notify_watchdog(service, address, interval):
    if address.startswith('@'):
        address = chr(0) + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        while all(thread.is_alive() for thread in service.threads):
            sock.sendto(b'WATCHDOG=1', address)
            await asyncio.sleep(interval)


def create_app(data_dir: Path | None = None) -> FastAPI:
    if data_dir is None:
        default = Path(__file__).resolve().parents[1] / 'runtime'
        data_dir = Path(os.environ.get('SHORT_TERM_DATA_DIR', default)).expanduser()

    @asynccontextmanager
    async def lifespan(app):
        service = Dashboard(data_dir)
        app.state.short_term = service
        task = None
        if os.getenv('NOTIFY_SOCKET') and os.getenv('WATCHDOG_USEC'):
            interval = int(os.environ['WATCHDOG_USEC']) / 3_000_000
            task = asyncio.create_task(notify_watchdog(service, os.environ['NOTIFY_SOCKET'], interval))
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            service.close()

    app = FastAPI(title='短线观察台', lifespan=lifespan)
    app.state.data_dir = data_dir
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1'])
    app.include_router(router)
    app.include_router(review_router)

    @app.get('/', include_in_schema=False)
    def home():
        return RedirectResponse('/api/short-term/')

    return app
