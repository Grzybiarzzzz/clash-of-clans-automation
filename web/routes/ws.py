"""
WebSocket handler for real-time state sync.
"""

import asyncio
import queue
from typing import Set, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from coc_bot import settings_file
from web.origin import is_allowed_origin


router = APIRouter()


class ConnectionManager:
    """Manages active WebSocket connections with thread-safe broadcasting."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._message_queue: queue.Queue = queue.Queue()
        self._queue_processor_running = False

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        """Store reference to the uvicorn event loop for cross-thread broadcasts."""
        self._event_loop = loop

    async def connect(self, websocket: WebSocket):
        """Accept and register a new connection."""
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)

    async def disconnect(self, websocket: WebSocket):
        """Remove a connection."""
        async with self._lock:
            self.active_connections.discard(websocket)

    async def broadcast(self, message: dict):
        """Send message to all connected clients."""
        async with self._lock:
            connections = self.active_connections.copy()

        for connection in connections:
            try:
                await connection.send_json(message)
            except Exception:
                await self.disconnect(connection)

    def broadcast_threadsafe(self, message: dict):
        """
        Thread-safe broadcast - can be called from any thread.
        Schedules the broadcast in the uvicorn event loop.
        """
        if self._event_loop is None:
            return

        try:
            # Schedule the async broadcast in the uvicorn event loop
            self._event_loop.call_soon_threadsafe(lambda: asyncio.create_task(self.broadcast(message)))
        except RuntimeError:
            # Event loop closed or not running
            pass


manager = ConnectionManager()


def setup_state_listener(state_manager):
    """
    Subscribe to state changes and broadcast to WebSocket clients.
    Called once when server starts.
    """

    def on_state_change(key: str, value):
        # Handle different log types specially
        if key == "log":
            message = {"type": "log", "data": value}
        elif key == "debug_log":
            message = {"type": "debug_log", "data": value}
        elif key == "ocr_log":
            message = {"type": "ocr_log", "data": value}
        else:
            # Create broadcast message for state updates
            message = {"type": "state_update", "data": {key: value}}

        # Use thread-safe broadcast (works from bot thread or any other thread)
        manager.broadcast_threadsafe(message)

    state_manager.subscribe(on_state_change)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time state sync."""
    # The socket can start and stop the bot, so other websites must not be able to open it
    if not is_allowed_origin(websocket.headers.get("origin")):
        await websocket.close(code=1008)
        return

    # Refresh the loop when reconnecting after a server/test-client restart.
    manager.set_event_loop(asyncio.get_running_loop())

    await manager.connect(websocket)

    # Send initial state
    state = websocket.app.state.bot_state
    await websocket.send_json({"type": "state_update", "data": state.get_all()})

    try:
        while True:
            # Receive messages from client
            data = await websocket.receive_json()

            if data.get("type") == "control":
                action = data.get("data", {}).get("action")
                if action == "start":
                    state.set("running", True)
                    state.set("paused", False)
                elif action == "pause":
                    current = state.get("paused", True)
                    state.set("paused", not current)
                elif action == "stop":
                    state.set("running", False)
                    state.set("paused", True)

            elif data.get("type") == "setting_change":
                key = data.get("data", {}).get("key")
                value = data.get("data", {}).get("value")
                if key:
                    if key == "active_storage_preset":
                        # A preset also replaces the storage capacities it holds
                        preset = settings_file.activate_storage_preset(value)
                        if preset is not None:
                            state.update({key: value, **preset})
                    else:
                        state.set(key, value)

    except WebSocketDisconnect:
        pass  # Normal disconnect, no need to log
    except ConnectionResetError:
        pass  # Client closed connection abruptly (refresh, sleep, etc.)
    except Exception:
        pass  # Catch any other connection errors silently
    finally:
        await manager.disconnect(websocket)
