import { useEffect, useRef, useState } from "react";
import type {
  NotesResponse,
  PlayerPosition,
  ScannedArtifact,
  TrackerStatusResponse,
  WsEnvelope,
} from "../types/api";

export type WsConnectionState = "live" | "reconnecting" | "offline";

interface UseWebSocketOptions {
  onNotesUpdate: (notes: NotesResponse) => void;
  onServerError?: (detail: string) => void;
  onArtifactScanned?: (artifact: ScannedArtifact) => void;
  onArtifactError?: (detail: string) => void;
  onPlayerPosition?: (position: PlayerPosition) => void;
  onTrackerStatus?: (status: TrackerStatusResponse) => void;
}

function resolveWsUrl(): string {
  const override = import.meta.env.VITE_WS_URL as string | undefined;
  if (override && override.trim().length > 0) {
    return override.trim();
  }
  const wsProtocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${wsProtocol}//${window.location.host}/ws`;
}

export function useWebSocket({
  onNotesUpdate,
  onServerError,
  onArtifactScanned,
  onArtifactError,
  onPlayerPosition,
  onTrackerStatus,
}: UseWebSocketOptions): {
  connectionState: WsConnectionState;
} {
  const [connectionState, setConnectionState] =
    useState<WsConnectionState>("reconnecting");

  const onNotesRef = useRef(onNotesUpdate);
  const onErrorRef = useRef(onServerError);
  const onArtifactScannedRef = useRef(onArtifactScanned);
  const onArtifactErrorRef = useRef(onArtifactError);
  const onPlayerPositionRef = useRef(onPlayerPosition);
  const onTrackerStatusRef = useRef(onTrackerStatus);
  onNotesRef.current = onNotesUpdate;
  onErrorRef.current = onServerError;
  onArtifactScannedRef.current = onArtifactScanned;
  onArtifactErrorRef.current = onArtifactError;
  onPlayerPositionRef.current = onPlayerPosition;
  onTrackerStatusRef.current = onTrackerStatus;

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let attempt = 0;

    const clearTimers = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    };

    const connect = () => {
      if (disposed) return;
      clearTimers();

      const wsUrl = resolveWsUrl();
      try {
        socket = new WebSocket(wsUrl);
      } catch {
        setConnectionState("reconnecting");
        scheduleReconnect();
        return;
      }

      socket.onopen = () => {
        if (disposed) return;
        attempt = 0;
        setConnectionState("live");
        pingTimer = window.setInterval(() => {
          if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "ping" }));
          }
        }, 25000);
      };

      socket.onmessage = (event: MessageEvent<string>) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse(event.data) as WsEnvelope;
          if (parsed.type === "notes_update" && parsed.payload) {
            onNotesRef.current(parsed.payload);
          } else if (parsed.type === "artifact_scanned" && parsed.payload) {
            onArtifactScannedRef.current?.(parsed.payload);
          } else if (
            parsed.type === "artifact_error" &&
            parsed.payload?.detail
          ) {
            onArtifactErrorRef.current?.(parsed.payload.detail);
          } else if (parsed.type === "player_position" && parsed.payload) {
            onPlayerPositionRef.current?.(parsed.payload);
          } else if (parsed.type === "tracker_status" && parsed.payload) {
            onTrackerStatusRef.current?.(parsed.payload);
          } else if (parsed.type === "error" && parsed.payload?.detail) {
            onErrorRef.current?.(parsed.payload.detail);
          }
        } catch {
          // ignore malformed frames
        }
      };

      socket.onerror = () => {
        // onclose will handle transition and reconnect
      };

      socket.onclose = () => {
        if (disposed) {
          setConnectionState("offline");
          return;
        }
        clearTimers();
        setConnectionState("reconnecting");
        scheduleReconnect();
      };
    };

    const scheduleReconnect = () => {
      if (disposed) return;
      attempt += 1;
      const delayMs = Math.min(15000, 1000 * Math.pow(1.6, Math.min(attempt, 6)));
      reconnectTimer = window.setTimeout(() => {
        connect();
      }, delayMs);
    };

    connect();

    return () => {
      disposed = true;
      clearTimers();
      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        if (
          socket.readyState === WebSocket.OPEN ||
          socket.readyState === WebSocket.CONNECTING
        ) {
          socket.close();
        }
      }
      setConnectionState("offline");
    };
  }, []);

  return { connectionState };
}
