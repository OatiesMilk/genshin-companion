from __future__ import annotations

import asyncio
import logging

import aiosqlite
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.config import Settings
from app.db import Database, get_db
from app.routers.ws import WebSocketHub, _is_trusted_ws_origin
from app.schemas.artifacts import (
    ArtifactConfigInfo,
    ArtifactHistoryResponse,
    ArtifactScanRequest,
    ArtifactScanResponse,
    GoodExportResponse,
)
from app.services.ocr_scorer import (
    ArtifactCaptureError,
    ArtifactService,
    ArtifactValidationError,
    clear_scanned_artifacts,
    delete_scanned_artifact,
    export_scanned_artifacts_good,
    list_scanned_artifacts,
    save_scanned_artifact,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


def _validate_scan_request_origin(request: Request, settings: Settings) -> None:
    """Reject cross-site browser POSTs before capturing Monitor 1 or touching state."""
    origin = request.headers.get("origin")
    if origin is not None:
        if not _is_trusted_ws_origin(origin, settings.cors_origins_list):
            logger.warning("Rejected artifact scan request from untrusted Origin.")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin not allowed.",
            )
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        logger.warning("Rejected cross-site artifact scan request.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site scan requests are not allowed.",
        )


async def execute_and_broadcast_scan(
    *,
    artifact_service: ArtifactService,
    scan_lock: asyncio.Lock,
    db_conn: aiosqlite.Connection,
    ws_hub: WebSocketHub,
    payload: ArtifactScanRequest | None = None,
) -> ArtifactScanResponse:
    # Capture/decode frame immediately at trigger time before queueing behind OCR/DB lock
    prepared = await asyncio.to_thread(artifact_service.prepare_scan_input_sync, payload)
    async with scan_lock:
        scored, raw_ocr_text = await asyncio.to_thread(
            artifact_service.score_prepared_scan_sync, prepared
        )
        saved = await save_scanned_artifact(db_conn, scored, raw_ocr_text)
    await ws_hub.broadcast_artifact_scanned(saved)
    return saved


async def run_hotkey_scan(
    *,
    artifact_service: ArtifactService,
    scan_lock: asyncio.Lock,
    db: Database,
    ws_hub: WebSocketHub,
) -> None:
    try:
        conn = await db.connect()
        await execute_and_broadcast_scan(
            artifact_service=artifact_service,
            scan_lock=scan_lock,
            db_conn=conn,
            ws_hub=ws_hub,
            payload=None,
        )
    except (ArtifactValidationError, ArtifactCaptureError) as exc:
        logger.warning("Hotkey artifact scan error: %s", exc)
        await ws_hub.broadcast_artifact_error(str(exc))
    except Exception as exc:
        logger.warning("Unexpected hotkey artifact scan failure: %s: %s", type(exc).__name__, exc)
        await ws_hub.broadcast_artifact_error("Unexpected error while scanning artifact.")


@router.post("/scan", response_model=ArtifactScanResponse, status_code=status.HTTP_200_OK)
async def scan_artifact(
    request: Request,
    payload: ArtifactScanRequest | None = Body(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> ArtifactScanResponse:
    settings: Settings = request.app.state.settings
    _validate_scan_request_origin(request, settings)

    artifact_service: ArtifactService = request.app.state.artifact_service
    scan_lock: asyncio.Lock = request.app.state.artifact_scan_lock
    ws_hub: WebSocketHub = request.app.state.ws_hub

    try:
        return await execute_and_broadcast_scan(
            artifact_service=artifact_service,
            scan_lock=scan_lock,
            db_conn=db,
            ws_hub=ws_hub,
            payload=payload,
        )
    except ArtifactValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ArtifactCaptureError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get("/history", response_model=ArtifactHistoryResponse, status_code=status.HTTP_200_OK)
async def get_artifact_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: aiosqlite.Connection = Depends(get_db),
) -> ArtifactHistoryResponse:
    return await list_scanned_artifacts(db, limit=limit, offset=offset)


@router.delete("/history/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_artifact_history_item(
    artifact_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await delete_scanned_artifact(db, artifact_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scanned artifact not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_artifact_history(
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    await clear_scanned_artifacts(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/export/good", response_model=GoodExportResponse, status_code=status.HTTP_200_OK)
async def export_artifacts_good(
    download: bool = Query(default=False),
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    export_data = await export_scanned_artifacts_good(db)
    headers = (
        {"Content-Disposition": 'attachment; filename="genshin-companion-artifacts.good.json"'}
        if download
        else None
    )
    return JSONResponse(
        content=export_data.model_dump(mode="json"),
        headers=headers,
    )


@router.get("/config", response_model=ArtifactConfigInfo, status_code=status.HTTP_200_OK)
async def get_artifact_config(request: Request) -> ArtifactConfigInfo:
    settings: Settings = request.app.state.settings
    listener = getattr(request.app.state, "hotkey_listener", None)
    hotkey_enabled = bool(listener is not None and listener.is_registered)
    return ArtifactConfigInfo(
        hotkey=settings.ARTIFACT_HOTKEY,
        hotkey_enabled=hotkey_enabled,
        monitor_index=settings.MONITOR_INDEX,
    )
