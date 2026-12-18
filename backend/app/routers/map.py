from __future__ import annotations

import asyncio

import aiosqlite
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from app.config import Settings
from app.db import get_db
from app.paths import MAP_ASSETS_IO_LOCK
from app.schemas.map import (
    ExplorationLayerResponse,
    ExplorationLayerSummary,
    ExplorationNodeToggleResponse,
    FloorLockRequest,
    MapAssetsStatusResponse,
    MapConfigResponse,
    MapPinCreate,
    MapPinResponse,
    MapPinUpdate,
    MaterialNodeActionResponse,
    MaterialOverlayResponse,
    PinCategory,
    SubMapInfo,
    TrackerStartRequest,
    TrackerStatusResponse,
    TrackerSwitchRequest,
    UndergroundFloorsResponse,
)
from app.services import exploration_layers as exploration_layers_service
from app.services import map_pins as map_pins_service
from app.services import map_sync as map_sync_service
from app.services import map_tiles as map_tiles_service
from app.services import material_spawns as material_spawns_service
from app.services import submaps as submaps_service
from app.services import underground_floors as underground_floors_service
from app.services.minimap_cv import MinimapCaptureError, MinimapTrackerService, ReferenceMap

router = APIRouter(prefix="/api/map", tags=["map"])


@router.get("/submaps", response_model=list[SubMapInfo])
async def list_submaps(request: Request) -> list[SubMapInfo]:
    settings: Settings = request.app.state.settings
    return submaps_service.list_submaps_info(settings)


@router.get("/config", response_model=MapConfigResponse)
async def get_map_config(
    request: Request,
    map_key: str = Query(default="teyvat"),
) -> MapConfigResponse:
    settings: Settings = request.app.state.settings
    try:
        return submaps_service.get_submap_config(settings, map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/submaps/{map_key}/config", response_model=MapConfigResponse)
async def get_submap_config_endpoint(
    map_key: str,
    request: Request,
) -> MapConfigResponse:
    settings: Settings = request.app.state.settings
    try:
        return submaps_service.get_submap_config(settings, map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


def _read_submap_reference_bytes(settings: Settings, map_key: str) -> bytes | None:
    with MAP_ASSETS_IO_LOCK:
        ref_path = submaps_service.resolve_reference_image_for_map(settings, map_key)
        if ref_path is None:
            return None
        try:
            return ref_path.read_bytes()
        except FileNotFoundError:
            return None


@router.get("/submaps/{map_key}/reference")
async def get_submap_reference_image(
    map_key: str,
    request: Request,
) -> Response:
    settings: Settings = request.app.state.settings
    try:
        image_bytes = await asyncio.to_thread(_read_submap_reference_bytes, settings, map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if image_bytes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No reference map image is cached for '{map_key}'.",
        )
    return Response(
        content=image_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/submaps/{map_key}/tiles/{z}/{x}/{y}.png")
async def get_submap_tile_image(
    map_key: str,
    z: int,
    x: int,
    y: int,
    request: Request,
) -> Response:
    try:
        canonical = submaps_service.validate_submap_key(map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if z < submaps_service.MIN_SUBMAP_ZOOM or z > submaps_service.MAX_SUBMAP_ZOOM:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tile zoom level out of range.",
        )

    settings: Settings = request.app.state.settings
    png_bytes = await asyncio.to_thread(
        submaps_service.get_submap_tile,
        canonical,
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


_ALLOWED_REFERENCE_MEDIA_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _read_teyvat_reference_bytes(settings: Settings) -> tuple[bytes, str]:
    with MAP_ASSETS_IO_LOCK:
        ref_path = ReferenceMap.resolve_reference_path(settings)
        if ref_path is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Teyvat reference map image is configured (set MAP_REFERENCE_PATH).",
            )
        media_type = _ALLOWED_REFERENCE_MEDIA_TYPES.get(ref_path.suffix.lower())
        if media_type is None:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported reference map image format.",
            )
        try:
            return ref_path.read_bytes(), media_type
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Teyvat reference map image is configured (set MAP_REFERENCE_PATH).",
            ) from exc


@router.get("/reference")
async def get_map_reference_image(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    image_bytes, media_type = await asyncio.to_thread(
        _read_teyvat_reference_bytes, settings
    )
    return Response(
        content=image_bytes,
        media_type=media_type,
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
    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    region = payload.region if payload is not None else "teyvat"
    try:
        return await tracker_service.start(region=region)
    except MinimapCaptureError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.post("/tracker/switch", response_model=TrackerStatusResponse)
async def switch_tracker_map(
    request: Request,
    payload: TrackerSwitchRequest,
) -> TrackerStatusResponse:
    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    try:
        return await tracker_service.switch_map(payload.map_key)
    except MinimapCaptureError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.post("/tracker/stop", response_model=TrackerStatusResponse)
async def stop_tracker(request: Request) -> TrackerStatusResponse:
    tracker_service: MinimapTrackerService = request.app.state.tracker_service
    return await tracker_service.stop()


@router.post("/tracker/floor-lock", response_model=TrackerStatusResponse)
async def set_floor_lock(request: Request, payload: FloorLockRequest) -> TrackerStatusResponse:
    try:
        return await request.app.state.tracker_service.set_floor_lock(payload.floor_id)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.post("/tracker/quick-sync", response_model=TrackerStatusResponse)
async def quick_sync(request: Request) -> TrackerStatusResponse:
    try:
        return await request.app.state.tracker_service.quick_sync()
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except MinimapCaptureError as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post("/tracker/resync", response_model=TrackerStatusResponse)
async def resync_tracker(request: Request) -> TrackerStatusResponse:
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


@router.get("/submaps/{map_key}/layers", response_model=list[ExplorationLayerSummary])
async def list_submap_exploration_layers(
    map_key: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> list[ExplorationLayerSummary]:
    try:
        return await exploration_layers_service.list_layer_summaries(db, map_key=map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/submaps/{map_key}/layers/{layer_key}", response_model=ExplorationLayerResponse)
async def get_submap_exploration_layer(
    map_key: str,
    layer_key: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationLayerResponse:
    try:
        return await exploration_layers_service.get_layer(db, layer_key, map_key=map_key)
    except (
        submaps_service.UnknownSubMapError,
        exploration_layers_service.UnknownExplorationLayerError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/submaps/{map_key}/layers/{layer_key}/nodes/{node_id}/collect",
    response_model=ExplorationNodeToggleResponse,
)
async def collect_submap_exploration_node(
    map_key: str,
    layer_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationNodeToggleResponse:
    try:
        return await exploration_layers_service.set_node_collected(
            db, layer_key, node_id, collected=True, map_key=map_key
        )
    except (
        submaps_service.UnknownSubMapError,
        exploration_layers_service.UnknownExplorationLayerError,
        exploration_layers_service.UnknownExplorationNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/submaps/{map_key}/layers/{layer_key}/nodes/{node_id}/uncollect",
    response_model=ExplorationNodeToggleResponse,
)
async def uncollect_submap_exploration_node(
    map_key: str,
    layer_key: str,
    node_id: str,
    db: aiosqlite.Connection = Depends(get_db),
) -> ExplorationNodeToggleResponse:
    try:
        return await exploration_layers_service.set_node_collected(
            db, layer_key, node_id, collected=False, map_key=map_key
        )
    except (
        submaps_service.UnknownSubMapError,
        exploration_layers_service.UnknownExplorationLayerError,
        exploration_layers_service.UnknownExplorationNodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/underground/floors", response_model=UndergroundFloorsResponse)
async def list_underground_floors(
    map_key: str = Query(default="teyvat"),
) -> UndergroundFloorsResponse:
    try:
        canonical = submaps_service.validate_submap_key(map_key)
    except submaps_service.UnknownSubMapError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return underground_floors_service.list_floors(canonical)


@router.get("/underground/floors/{floor_id}/image")
async def get_underground_floor_image(
    floor_id: int,
    request: Request,
) -> FileResponse:
    settings: Settings = request.app.state.settings
    img_path = await asyncio.to_thread(
        underground_floors_service.get_floor_image_path,
        floor_id,
        allow_network=not settings.MOCK_MODE,
    )
    if img_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Underground floor image for floor {floor_id} is not available.",
        )
    return FileResponse(
        path=img_path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/assets/status", response_model=MapAssetsStatusResponse)
async def get_map_assets_status(
    request: Request,
    force: bool = Query(default=False),
) -> MapAssetsStatusResponse:
    svc: map_sync_service.MapAssetSyncService = request.app.state.map_sync_service
    return await svc.check_status(force=force)


@router.post("/assets/sync", response_model=MapAssetsStatusResponse)
async def sync_map_assets(request: Request) -> MapAssetsStatusResponse:
    svc: map_sync_service.MapAssetSyncService = request.app.state.map_sync_service
    tracker: MinimapTrackerService = request.app.state.tracker_service
    return await svc.start_sync(tracker_service=tracker)
