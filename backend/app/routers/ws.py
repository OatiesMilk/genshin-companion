from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import Settings
from app.schemas.artifacts import ArtifactScanResponse
from app.schemas.map import PlayerPosition, TrackerStatusResponse
from app.schemas.notes import NotesResponse
from app.services.hoyolab import HoyolabError, HoyolabService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

MAX_WS_CLIENTS = 16
MAX_WS_MESSAGE_BYTES = 4096


class WebSocketHub:
    """Manages active WebSocket connections and periodic notes broadcasts."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.discard(websocket)

    async def broadcast_json(self, message: dict) -> None:
        if not self._clients:
            return
        stale_clients: list[WebSocket] = []
        for client in list(self._clients):
            try:
                await client.send_json(message)
            except Exception:
                stale_clients.append(client)
        for client in stale_clients:
            self._clients.discard(client)

    async def broadcast_notes(self, notes: NotesResponse) -> None:
        await self.broadcast_json(
            {
                "type": "notes_update",
                "payload": notes.model_dump(mode="json"),
            }
        )

    async def broadcast_artifact_scanned(self, artifact: ArtifactScanResponse) -> None:
        await self.broadcast_json(
            {
                "type": "artifact_scanned",
                "payload": artifact.model_dump(mode="json"),
            }
        )

    async def broadcast_artifact_error(self, detail: str) -> None:
        await self.broadcast_json(
            {
                "type": "artifact_error",
                "payload": {"detail": detail},
            }
        )

    async def broadcast_player_position(self, position: PlayerPosition) -> None:
        await self.broadcast_json(
            {
                "type": "player_position",
                "payload": position.model_dump(mode="json"),
            }
        )

    async def broadcast_tracker_status(self, tracker_status: TrackerStatusResponse) -> None:
        await self.broadcast_json(
            {
                "type": "tracker_status",
                "payload": tracker_status.model_dump(mode="json"),
            }
        )

    async def run_periodic_loop(
        self,
        hoyolab_service: HoyolabService,
        settings: Settings,
        interval_seconds: float = 60.0,
    ) -> None:
        while True:
            await asyncio.sleep(interval_seconds)
            if not self._clients:
                continue
            try:
                notes, _ = await hoyolab_service.get_notes(refresh=False)
                await self.broadcast_notes(notes)
            except asyncio.CancelledError:
                raise
            except HoyolabError as exc:
                active_settings = getattr(hoyolab_service, "settings", settings)
                logger.warning(
                    "Periodic WS notes broadcast failed: %s",
                    active_settings.sanitize_text(str(exc)),
                )
            except Exception as exc:
                active_settings = getattr(hoyolab_service, "settings", settings)
                logger.warning(
                    "Unexpected error in WS notes loop: %s",
                    active_settings.sanitize_text(f"{type(exc).__name__}: {exc}"),
                )


def _is_trusted_ws_origin(origin: str | None, allowed_origins: list[str]) -> bool:
    """Allow non-browser clients without Origin, or browsers matching CORS_ORIGINS."""
    if origin is None:
        return True
    normalized = origin.strip().rstrip("/").lower()
    if not normalized:
        return False
    allowed = {item.strip().rstrip("/").lower() for item in allowed_origins if item.strip()}
    return normalized in allowed


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    hub: WebSocketHub = websocket.app.state.ws_hub
    hoyolab_service: HoyolabService = websocket.app.state.hoyolab_service
    settings: Settings = websocket.app.state.settings

    origin = websocket.headers.get("origin")
    if not _is_trusted_ws_origin(origin, settings.cors_origins_list):
        logger.warning("Rejected WebSocket connection from untrusted Origin.")
        await websocket.close(code=1008, reason="Origin not allowed")
        return

    if hub.client_count >= MAX_WS_CLIENTS:
        logger.warning(
            "Rejected WebSocket connection: max client limit (%d) reached.",
            MAX_WS_CLIENTS,
        )
        await websocket.close(code=1013, reason="Too many connections")
        return

    await hub.connect(websocket)
    try:
        try:
            notes, _ = await hoyolab_service.get_notes(refresh=False)
            await websocket.send_json(
                {
                    "type": "notes_update",
                    "payload": notes.model_dump(mode="json"),
                }
            )
        except HoyolabError as exc:
            logger.warning(
                "WS connect notes fetch failed: %s",
                settings.sanitize_text(str(exc)),
            )
            await websocket.send_json(
                {
                    "type": "error",
                    "payload": {"detail": settings.sanitize_text(str(exc))},
                }
            )
        except Exception as exc:
            logger.warning(
                "WS connect notes fetch error: %s",
                settings.sanitize_text(f"{type(exc).__name__}: {exc}"),
            )
            await websocket.send_json(
                {
                    "type": "error",
                    "payload": {"detail": "Unable to fetch HoYoLAB Real-Time Notes."},
                }
            )

        while True:
            raw_message = await websocket.receive_text()
            if len(raw_message.encode("utf-8")) > MAX_WS_MESSAGE_BYTES:
                await websocket.close(code=1009, reason="Message too big")
                break
            if _is_ping_message(raw_message):
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hub.disconnect(websocket)


def _is_ping_message(raw_message: str) -> bool:
    if raw_message.strip().lower() == "ping":
        return True
    try:
        parsed = json.loads(raw_message)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("type") == "ping"
