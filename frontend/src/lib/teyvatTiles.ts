import L from "leaflet";
import { MAP_SCALE, WORLD_MAX, WORLD_MIN } from "./mapCoords";

interface RegionShape {
  name: string;
  labelPos: [number, number];
  fill: string;
  stroke: string;
  accent: string;
  polygons: [number, number][][];
}

const TEYVAT_SHAPES: RegionShape[] = [
  {
    name: "MONDSTADT",
    labelPos: [1080, 1480],
    fill: "#141E30",
    stroke: "#D4AF37",
    accent: "rgba(96, 211, 148, 0.14)",
    polygons: [
      [
        [80, 1980],
        [450, 2380],
        [1150, 2450],
        [1760, 2240],
        [2180, 1780],
        [2380, 1180],
        [2220, 760],
        [1750, 620],
        [1340, 740],
        [1180, 560],
        [620, 650],
        [320, 960],
        [160, 1420],
      ],
      [
        [2440, 1180],
        [2620, 1260],
        [2720, 1080],
        [2540, 960],
      ],
    ],
  },
  {
    name: "DRAGONSPINE",
    labelPos: [880, 320],
    fill: "#19263C",
    stroke: "#7DD3FC",
    accent: "rgba(125, 211, 252, 0.15)",
    polygons: [
      [
        [420, 580],
        [840, 680],
        [1280, 520],
        [1340, 180],
        [960, 40],
        [520, 120],
        [380, 340],
      ],
    ],
  },
  {
    name: "LIYUE",
    labelPos: [-220, -320],
    fill: "#162033",
    stroke: "#D4AF37",
    accent: "rgba(240, 199, 94, 0.12)",
    polygons: [
      [
        [-1420, 640],
        [-720, 820],
        [-80, 760],
        [380, 460],
        [480, 80],
        [920, -40],
        [1020, -520],
        [820, -1040],
        [360, -1240],
        [-320, -1380],
        [-1060, -1420],
        [-1520, -1060],
        [-1580, -360],
        [-1460, 240],
      ],
      [
        [1240, -900],
        [1480, -880],
        [1560, -1080],
        [1320, -1180],
      ],
      [
        [1140, -1260],
        [1300, -1240],
        [1360, -1400],
        [1180, -1420],
      ],
    ],
  },
  {
    name: "FONTAINE",
    labelPos: [-1680, 1680],
    fill: "#152338",
    stroke: "#4CC2F1",
    accent: "rgba(76, 194, 241, 0.15)",
    polygons: [
      [
        [-2860, 2240],
        [-2320, 2760],
        [-1480, 2860],
        [-780, 2540],
        [-540, 1860],
        [-680, 1120],
        [-1140, 760],
        [-1980, 720],
        [-2640, 980],
        [-2920, 1560],
      ],
    ],
  },
  {
    name: "SUMERU",
    labelPos: [-2080, -540],
    fill: "#13222E",
    stroke: "#84CC16",
    accent: "rgba(132, 204, 22, 0.11)",
    polygons: [
      [
        [-3280, 540],
        [-2560, 680],
        [-1620, 620],
        [-1380, 180],
        [-1480, -760],
        [-1280, -1580],
        [-1820, -2060],
        [-2540, -2140],
        [-3120, -1720],
        [-3340, -740],
      ],
    ],
  },
  {
    name: "NATLAN",
    labelPos: [-3420, -1150],
    fill: "#1C1D2D",
    stroke: "#F97316",
    accent: "rgba(249, 115, 22, 0.12)",
    polygons: [
      [
        [-3920, -120],
        [-3480, 240],
        [-3060, -80],
        [-2960, -960],
        [-3040, -2180],
        [-3480, -2740],
        [-3880, -2420],
        [-3960, -1220],
      ],
    ],
  },
  {
    name: "INAZUMA",
    labelPos: [2240, -2180],
    fill: "#171E34",
    stroke: "#A78BFA",
    accent: "rgba(167, 139, 250, 0.13)",
    polygons: [
      // Narukami Island
      [
        [2220, -1380],
        [2640, -1420],
        [2780, -1720],
        [2540, -1960],
        [2200, -1820],
      ],
      // Kannazuka
      [
        [1920, -1940],
        [2260, -1980],
        [2280, -2260],
        [1940, -2280],
      ],
      // Yashiori Island
      [
        [1520, -2160],
        [1820, -2180],
        [1840, -2520],
        [1500, -2640],
      ],
      // Watatsumi Island
      [
        [1080, -2420],
        [1380, -2420],
        [1420, -2720],
        [1100, -2780],
      ],
      // Seirai Island
      [
        [2380, -2460],
        [2760, -2520],
        [2820, -2840],
        [2420, -2880],
      ],
      // Tsurumi Island
      [
        [2020, -3040],
        [2380, -3080],
        [2440, -3420],
        [2040, -3440],
      ],
    ],
  },
];

const LANDMARK_POINTS: { x: number; y: number; name: string }[] = [
  { x: 920, y: 1180, name: "Mondstadt City" },
  { x: 420, y: 1960, name: "Stormterror's Lair" },
  { x: 860, y: 340, name: "Skyfrost Nail" },
  { x: 560, y: -960, name: "Liyue Harbor" },
  { x: -620, y: -40, name: "Jueyun Karst" },
  { x: -1340, y: -1120, name: "The Chasm" },
  { x: 2520, y: -1660, name: "Inazuma City" },
  { x: -1880, y: -460, name: "Sumeru City" },
  { x: -1680, y: 1620, name: "Court of Fontaine" },
  { x: -3420, y: -1180, name: "Stadium of the Sacred Flame" },
];

function drawSmoothPolygon(
  ctx: CanvasRenderingContext2D,
  pts: [number, number][]
): void {
  if (pts.length < 3) return;
  ctx.beginPath();
  ctx.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i += 1) {
    ctx.lineTo(pts[i][0], pts[i][1]);
  }
  ctx.closePath();
}

function renderTeyvatTile(
  canvas: HTMLCanvasElement,
  coords: L.Coords,
  tileSize: number
): void {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = tileSize * dpr;
  canvas.height = tileSize * dpr;
  canvas.style.width = `${tileSize}px`;
  canvas.style.height = `${tileSize}px`;

  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  ctx.save();
  ctx.scale(dpr, dpr);

  // 1. Deep ocean / void base
  ctx.fillStyle = "#0B101B";
  ctx.fillRect(0, 0, tileSize, tileSize);

  const zoomScale = Math.pow(2, coords.z) * MAP_SCALE; // px per world unit
  const originPxX = coords.x * tileSize;
  const originPxY = coords.y * tileSize;

  const worldToTileX = (wx: number) => wx * zoomScale - originPxX;
  const worldToTileY = (wy: number) => -wy * zoomScale - originPxY;

  // World-space bounding box visible inside this tile
  const tileWorldLeft = originPxX / zoomScale;
  const tileWorldRight = (originPxX + tileSize) / zoomScale;
  const tileWorldTop = -originPxY / zoomScale;
  const tileWorldBottom = -(originPxY + tileSize) / zoomScale;

  // Subtle out-of-bounds shade beyond [-4096, 4096]
  const inWorldLeft = Math.max(WORLD_MIN, tileWorldLeft);
  const inWorldRight = Math.min(WORLD_MAX, tileWorldRight);
  const inWorldBottom = Math.max(WORLD_MIN, tileWorldBottom);
  const inWorldTop = Math.min(WORLD_MAX, tileWorldTop);

  if (inWorldRight > inWorldLeft && inWorldTop > inWorldBottom) {
    const rx = worldToTileX(inWorldLeft);
    const ry = worldToTileY(inWorldTop);
    const rw = (inWorldRight - inWorldLeft) * zoomScale;
    const rh = (inWorldTop - inWorldBottom) * zoomScale;
    ctx.fillStyle = "#0D1422";
    ctx.fillRect(rx, ry, rw, rh);
  }

  // 2. Transform to world space for seamless vector cartography
  ctx.save();
  ctx.translate(-originPxX, -originPxY);
  ctx.scale(zoomScale, -zoomScale);

  // Topographic bathymetry rings around Teyvat center (0, 0)
  ctx.strokeStyle = "rgba(30, 41, 59, 0.55)";
  ctx.lineWidth = 1 / zoomScale;
  for (const radius of [900, 1800, 2700, 3600]) {
    ctx.beginPath();
    ctx.arc(0, 0, radius, 0, Math.PI * 2);
    ctx.stroke();
  }

  // Major & minor world coordinate gridlines
  const minorStep = coords.z >= 3 ? 256 : 512;
  const majorStep = 1024;

  const startX = Math.max(
    WORLD_MIN,
    Math.floor(tileWorldLeft / minorStep) * minorStep
  );
  const endX = Math.min(
    WORLD_MAX,
    Math.ceil(tileWorldRight / minorStep) * minorStep
  );
  const startY = Math.max(
    WORLD_MIN,
    Math.floor(tileWorldBottom / minorStep) * minorStep
  );
  const endY = Math.min(
    WORLD_MAX,
    Math.ceil(tileWorldTop / minorStep) * minorStep
  );

  for (let gx = startX; gx <= endX; gx += minorStep) {
    const isMajor = gx % majorStep === 0;
    ctx.strokeStyle =
      gx === 0
        ? "rgba(212, 175, 55, 0.25)"
        : isMajor
          ? "rgba(45, 59, 85, 0.55)"
          : "rgba(30, 41, 59, 0.45)";
    ctx.lineWidth = (isMajor ? 1.1 : 0.7) / zoomScale;
    ctx.beginPath();
    ctx.moveTo(gx, WORLD_MIN);
    ctx.lineTo(gx, WORLD_MAX);
    ctx.stroke();
  }

  for (let gy = startY; gy <= endY; gy += minorStep) {
    const isMajor = gy % majorStep === 0;
    ctx.strokeStyle =
      gy === 0
        ? "rgba(212, 175, 55, 0.25)"
        : isMajor
          ? "rgba(45, 59, 85, 0.55)"
          : "rgba(30, 41, 59, 0.45)";
    ctx.lineWidth = (isMajor ? 1.1 : 0.7) / zoomScale;
    ctx.beginPath();
    ctx.moveTo(WORLD_MIN, gy);
    ctx.lineTo(WORLD_MAX, gy);
    ctx.stroke();
  }

  // 3. Draw Teyvat landmasses with gold/elemental coastlines
  for (const region of TEYVAT_SHAPES) {
    for (const poly of region.polygons) {
      // Soft coastal shelf glow
      drawSmoothPolygon(ctx, poly);
      ctx.strokeStyle = region.accent;
      ctx.lineWidth = 6 / zoomScale;
      ctx.lineJoin = "round";
      ctx.stroke();

      // Continental fill
      drawSmoothPolygon(ctx, poly);
      ctx.fillStyle = region.fill;
      ctx.fill();

      // Crisp border
      ctx.strokeStyle = region.stroke;
      ctx.globalAlpha = 0.42;
      ctx.lineWidth = 1.4 / zoomScale;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
  }

  // Subtle world boundary frame [-4096, 4096]
  ctx.strokeStyle = "rgba(212, 175, 55, 0.35)";
  ctx.lineWidth = 1.5 / zoomScale;
  ctx.strokeRect(
    WORLD_MIN,
    WORLD_MIN,
    WORLD_MAX - WORLD_MIN,
    WORLD_MAX - WORLD_MIN
  );

  ctx.restore();

  // 4. Screen-space typography for region watermarks & landmark labels
  // Leaflet paints detached canvases, where rem resolves against the browser default.
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  const labelSize = 0.8125 * rem;
  if (coords.z >= 1 && coords.z <= 4) {
    ctx.font = `700 ${coords.z >= 2 ? 0.875 * rem : labelSize}px ui-sans-serif, system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const region of TEYVAT_SHAPES) {
      const lx = worldToTileX(region.labelPos[0]);
      const ly = worldToTileY(region.labelPos[1]);
      if (lx >= -120 && lx <= tileSize + 120 && ly >= -40 && ly <= tileSize + 40) {
        ctx.fillStyle = "rgba(240, 199, 94, 0.24)";
        ctx.fillText(region.name, lx, ly);
      }
    }
  }

  if (coords.z >= 3) {
    ctx.font = `500 ${labelSize}px ui-sans-serif, system-ui, sans-serif`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (const lm of LANDMARK_POINTS) {
      const lx = worldToTileX(lm.x);
      const ly = worldToTileY(lm.y);
      if (lx >= -tileSize && lx <= tileSize + 3 && ly >= -30 && ly <= tileSize + 30) {
        ctx.fillStyle = "rgba(76, 194, 241, 0.45)";
        ctx.beginPath();
        ctx.arc(lx, ly, 2.2, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "rgba(148, 163, 184, 0.55)";
        ctx.fillText(lm.name, lx + 6, ly);
      }
    }
  }

  // Optional custom local tile overlay (only when explicitly configured)
  const tileUrlTemplate = (
    import.meta.env.VITE_TEYVAT_TILE_URL as string | undefined
  )?.trim();
  if (tileUrlTemplate) {
    const resolvedUrl = tileUrlTemplate
      .replace("{z}", String(coords.z))
      .replace("{x}", String(coords.x))
      .replace("{y}", String(coords.y));
    const img = new Image();
    img.onload = () => {
      if (img.naturalWidth > 0) {
        const overlayCtx = canvas.getContext("2d");
        if (overlayCtx) {
          overlayCtx.save();
          overlayCtx.scale(dpr, dpr);
          overlayCtx.drawImage(img, 0, 0, tileSize, tileSize);
          overlayCtx.restore();
        }
      }
    };
    img.onerror = () => {
      // Keep offline procedural canvas without throwing
    };
    img.src = resolvedUrl;
  }

  ctx.restore();
}

class TeyvatGridLayer extends L.GridLayer {
  override createTile(coords: L.Coords): HTMLElement {
    const tile = document.createElement("canvas");
    const size = this.getTileSize();
    renderTeyvatTile(tile, coords, size.x);
    return tile;
  }
}

export function createTeyvatGridLayer(): L.GridLayer {
  return new TeyvatGridLayer({
    tileSize: 256,
    minZoom: 0,
    maxZoom: 5,
    noWrap: true,
    updateWhenIdle: false,
    keepBuffer: 2,
  });
}
