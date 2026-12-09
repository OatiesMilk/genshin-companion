from __future__ import annotations

import asyncio
import logging

import aiosqlite
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from app.config import Settings
from app.db import get_db
from app.routers.ws import _is_trusted_ws_origin
from app.schemas.map import (
    ExplorationLayerResponse,
    ExplorationLayerSummary,
    ExplorationNodeToggleResponse,
    MapConfigResponse,
    MapPinCreate,
    MapPinResponse,
    MapPinUpdate,
    MaterialNodeActionResponse,
    MaterialOverlayResponse,
    PinCategory,
    TrackerStartRequest,
    TrackerStatusResponse,
)
from app.services import exploration_layers as exploration_layers_service
from app.services import map_pins as map_pins_service
from app.services import map_tiles as map_tiles_service
from app.services import material_spawns as material_spawns_service
from app.services.minimap_cv import MinimapCaptureError, MinimapTrackerService, ReferenceMap

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/map", tags=["map"])


def _validate_tracker_request_origin(request: Request, settings: Settings) -> None:
    """Reject untrusted Origin or cross-site tracker start/stop requests before touching state."""
    origin = request.headers.get("origin")
    if origin is not None:
        if not _is_trusted_ws_origin(origin, settings.cors_origins_list):
            logger.warning("Rejected map tracker request from untrusted Origin.")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin not allowed.",
            )
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        logger.warning("Rejected cross-site map tracker request.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site tracker requests are not allowed.",
        )


@router.get("/config", response_model=MapConfigResponse)
async def get_map_config(request: Request) -> MapConfigResponse:
    settings: Settings = request.app.state.settings
    ref_path = ReferenceMap.resolve_reference_path(settings)
    has_ref = ref_path is not None
    has_hd_tiles = has_ref and map_tiles_service.load_teyvat_meta() is not None
    return MapConfigResponse(
        has_reference_map=has_ref,
        reference_url="/api/map/reference" if has_ref else None,
        tiles_url="/api/map/tiles/{z}/{x}/{y}.png" if has_hd_tiles else None,
        max_zoom=7 if has_hd_tiles else 5,
    )


@router.get("/tiles/{z}/{x}/{y}.png")
async def get_map_tile_image(
    z: int,
    x: int,
    y: int,
    request: Request,
) -> Response:
    if z < map_tiles_service.MIN_HD_ZOOM or z > map_tiles_service.MAX_HD_ZOOM:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tile zoom level out of range.",
        )
    settings: Settings = request.app.state.settings
    png_bytes = await asyncio.to_thread(
        map_tiles_service.get_hd_map_tile,
        z,
        x,
        y,
        allow_network=not settings.MOCK_MODE,
    )
    cache_header = "public, max-age=86400" if len(png_bytes) > 1000 else "no-store"
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": cache_header},
    )


@router.get("/reference")
async def get_map_reference_image(request: Request) -> FileResponse:
    settings: Settings = request.app.state.settings
    ref_path = ReferenceMap.resolve_reference_path(settings)
    if ref_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No Teyvat reference map image is configured (set MAP_REFERENCE_PATH).",
        )
    return FileResponse(
        path=ref_path,
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/pins", response_model=list[MapPinResponse])
async def list_map_pins(
    category: PinCategory | None = Query(default=None),
    collected: bool | None = Query(default=None),
    region: str | None = Query(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> list[MapPinResponse]:
    return await map_pins_service.list_pins(
        db,
        category=category,
        collected=collected,
        region=region,
    )


@router.post(
    "/pins",
    response_model=MapPinResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_map_pin(
    payload: MapPinCreate,
    db: aiosqlite.Connection = Depends(get_db),
) -> MapPinResponse:
    return await map_pins_service.create_pin(db, payload)


@router.patch("/pins/{pin_id}", response_model=MapPinResponse)
async def update_map_pin(
    pin_id: int,
    payload: MapPinUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> MapPinResponse:
    updated = await map_pins_service.update_pin(db, pin_id, payload)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Map pin not found.",
        )
    return updated


@router.delete("/pins/{pin_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_map_pin(
    pin_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await map_pins_service.delete_pin(db, pin_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Map pin not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tracker/status", response_model=TrackerStatusResponse)
async def get_tracker_status(request: Request) -> TrackerStatusResponse:
    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    return tracker_service.status()


@router.post("/tracker/start", response_model=TrackerStatusResponse)
async def start_tracker(
    request: Request,
    payload: TrackerStartRequest | None = Body(default=None),
) -> TrackerStatusResponse:
    settings: Settings = request.app.state.settings
    _validate_tracker_request_origin(request, settings)

    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    region = payload.region if payload is not None else "teyvat"
    try:
        return await tracker_service.start(region=region)
    except MinimapCaptureError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.post("/tracker/stop", response_model=TrackerStatusResponse)
async def stop_tracker(request: Request) -> TrackerStatusResponse:
    settings: Settings = request.app.state.settings
    _validate_tracker_request_origin(request, settings)

    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    return await tracker_service.stop()


@router.post("/tracker/resync", response_model=TrackerStatusResponse)
async def resync_tracker(request: Request) -> TrackerStatusResponse:
    settings: Settings = request.app.state.settings
    _validate_tracker_request_origin(request, settings)

    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    return await tracker_service.resync()


@router.get("/materials/{material_key}", response_model=MaterialOverlayResponse)
async def get_material_overlay(
    material_key: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> MaterialOverlayResponse:
    try:
        return await material_spawns_service.get_material_overlay(db, material_key)
    except material_spawns_service.UnknownMaterialError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/materials/{material_key}/nodes/{node_id}/collect",
    response_model=MaterialNodeActionResponse,
)
async def collect_material_node(
    material_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> MaterialNodeActionResponse:
    try:
        return await material_spawns_service.collect_material_node(
            db,
            material_key,
            node_id,
        )
    except (
        material_spawns_service.UnknownMaterialError,
        material_spawns_service.UnknownMaterialNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/materials/{material_key}/nodes/{node_id}/uncollect",
    response_model=MaterialNodeActionResponse,
)
async def uncollect_material_node(
    material_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> MaterialNodeActionResponse:
    try:
        return await material_spawns_service.uncollect_material_node(
            db,
            material_key,
            node_id,
        )
    except (
        material_spawns_service.UnknownMaterialError,
        material_spawns_service.UnknownMaterialNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/layers", response_model=list[ExplorationLayerSummary])
async def list_exploration_layers(
    db: aiosqlite.Connection = Depends(get_db),
) -> list[ExplorationLayerSummary]:
    return await exploration_layers_service.list_layer_summaries(db)


@router.get("/layers/{layer_key}", response_model=ExplorationLayerResponse)
async def get_exploration_layer(
    layer_key: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationLayerResponse:
    try:
        return await exploration_layers_service.get_layer(db, layer_key)
    except exploration_layers_service.UnknownExplorationLayerError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/layers/{layer_key}/nodes/{node_id}/collect",
    response_model=ExplorationNodeToggleResponse,
)
async def collect_exploration_node(
    layer_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationNodeToggleResponse:
    try:
        return await exploration_layers_service.set_node_collected(
            db, layer_key, node_id, collected=True
        )
    except (
        exploration_layers_service.UnknownExplorationLayerError,
        exploration_layers_service.UnknownExplorationNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/layers/{layer_key}/nodes/{node_id}/uncollect",
    response_model=ExplorationNodeToggleResponse,
)
async def uncollect_exploration_node(
    layer_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationNodeToggleResponse:
    try:
        return await exploration_layers_service.set_node_collected(
            db, layer_key, node_id, collected=False
        )
    except (
        exploration_layers_service.UnknownExplorationLayerError,
        exploration_layers_service.UnknownExplorationNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
