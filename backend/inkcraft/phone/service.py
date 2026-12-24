"""Opens and closes the access for phones. Closed until the user opens it, and after every start."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Literal

import uvicorn

from inkcraft.phone.app import create_phone_app
from inkcraft.phone.network import lan_addresses, listen_on_free_port, runs_in_wsl
from inkcraft.phone.pairing import CODE_TTL_S, Pairing

if TYPE_CHECKING:
    from inkcraft.api.state import AppContext

logger = logging.getLogger(__name__)

PhoneAction = Literal["paired", "pause", "estop"]


class PhoneAccess:
    """A second server for the local network; the workbench itself stays on this computer only."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._pairing = Pairing()
        self._lock = threading.Lock()
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None

    def open(self) -> None:
        """Start listening. Raises ``OSError`` if that is not possible."""
        with self._lock:
            if self._is_open():
                return
            sock = listen_on_free_port(self._ctx.settings.port + 1)
            server = uvicorn.Server(
                uvicorn.Config(
                    create_phone_app(self._ctx, self._pairing),
                    lifespan="off",
                    ws="none",
                    log_config=None,  # keep the logging of the main server
                    access_log=False,
                    timeout_graceful_shutdown=1,
                )
            )
            # A thread and event loop of its own: an E-Stop from a phone then does not wait for
            # whatever the workbench has asked for.
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [sock]}, daemon=True, name="phone-access"
            )
            thread.start()
            deadline = time.monotonic() + 5.0
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not server.started:
                server.should_exit = True
                sock.close()
                raise OSError("手机访问服务没有启动")
            self._server, self._thread, self._port = server, thread, sock.getsockname()[1]
            logger.info("Phones can connect at port %d", self._port)
        self._publish()

    def close(self) -> None:
        """Stop listening and forget every phone."""
        with self._lock:
            server, thread = self._server, self._thread
            self._server = self._thread = self._port = None
            self._pairing.clear()
            if server is None or thread is None:
                return
            server.should_exit = True
            thread.join(timeout=4.0)
            logger.info("Phone access closed")
        self._publish()

    def new_links(self) -> dict[str, Any] | None:
        """Links that pair one phone, one for each address of this computer; None while closed."""
        with self._lock:
            if not self._is_open():
                return None
            code = self._pairing.new_code()
            return {
                "links": [
                    # After the "#", so that it is never sent along with a request for the page
                    {"address": address, "url": f"http://{address}:{self._port}/#code={code}"}
                    for address in lan_addresses()
                ],
                "expires_in_s": CODE_TTL_S,
            }

    def remove_device(self, device_id: str) -> bool:
        removed = self._pairing.remove(device_id)
        if removed:
            self._publish()
        return removed

    def status(self) -> dict[str, Any]:
        is_open = self._is_open()
        return {
            "open": is_open,
            "port": self._port if is_open else None,
            "wsl": runs_in_wsl(),
            "devices": self._pairing.devices(),
        }

    def announce(self, action: PhoneAction, device: str) -> None:
        """Tell the workbench what somebody did on a phone."""
        self._ctx.event_bus.publish("phone.action", {"action": action, "device": device})
        if action == "paired":
            self._publish()

    def _is_open(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _publish(self) -> None:
        self._ctx.event_bus.publish("phone.status", self.status())
