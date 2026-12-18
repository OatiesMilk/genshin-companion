import { useEffect, useState } from "react";
import { api } from "../lib/api";

export function useDesktopOverlay() {
  const [active, setActive] = useState(false);
  useEffect(() => {
    const token = /^#desktop=([a-f0-9]{16})$/.exec(window.location.hash)?.[1];
    if (!token) return;
    document.title = `Genshin Companion [${token}]`;
    let stopped = false;
    let timer: number;
    async function refresh() {
      try {
        const status = await api.getOverlayStatus();
        if (!stopped) setActive(status.active);
      } catch {
        // Preserve the layout while the local server reconnects.
      } finally {
        if (!stopped) timer = window.setTimeout(refresh, 1500);
      }
    }
    void refresh();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, []);
  return active;
}
