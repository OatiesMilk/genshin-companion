import type {
  UpdateCheckResponse,
  UpdateInstallStatusResponse,
} from "../types/api";

export const UPDATE_RESTART_POLL_MS = 600;
export const UPDATE_RESTART_TIMEOUT_MS = 45_000;

export function isDirectAutoUpdateAvailable(
  updateInfo: UpdateCheckResponse | null | undefined,
  installStatus: UpdateInstallStatusResponse | null | undefined
): boolean {
  if (!updateInfo?.update_available) return false;
  if (updateInfo.can_auto_update === true) return true;
  if (
    installStatus?.can_auto_update &&
    installStatus.install_mode === "installed"
  ) {
    return true;
  }
  return false;
}

export function formatDownloadProgress(
  downloadedBytes: number,
  totalBytes: number | null
): string {
  const toMb = (bytes: number) => (bytes / (1024 * 1024)).toFixed(1);
  if (totalBytes && totalBytes > 0) {
    return `${toMb(downloadedBytes)} / ${toMb(totalBytes)} MB`;
  }
  if (downloadedBytes > 0) {
    return `${toMb(downloadedBytes)} MB`;
  }
  return "Starting download...";
}

export function isUpdatePollActive(
  installStatus: UpdateInstallStatusResponse | null | undefined
): boolean {
  return (
    installStatus?.state === "downloading" ||
    installStatus?.state === "verifying"
  );
}

export function isRestartedBackend(
  nextStatus: UpdateInstallStatusResponse,
  previousInstanceId: string | null | undefined
): boolean {
  if (
    previousInstanceId &&
    nextStatus.server_instance_id &&
    nextStatus.server_instance_id !== previousInstanceId
  ) {
    return true;
  }
  return nextStatus.state !== "installing";
}

export interface UpdateRestartWatcherOptions {
  previousInstanceId?: string | null;
  checkStatus: () => Promise<UpdateInstallStatusResponse>;
  onRestarted: (status: UpdateInstallStatusResponse) => void;
  onTimeout: (message: string) => void;
  pollIntervalMs?: number;
  timeoutMs?: number;
  now?: () => number;
  focusTarget?: Pick<Window, "addEventListener" | "removeEventListener"> | null;
}

export function startUpdateRestartWatcher({
  previousInstanceId = null,
  checkStatus,
  onRestarted,
  onTimeout,
  pollIntervalMs = UPDATE_RESTART_POLL_MS,
  timeoutMs = UPDATE_RESTART_TIMEOUT_MS,
  now = () => Date.now(),
  focusTarget = typeof window !== "undefined" ? window : null,
}: UpdateRestartWatcherOptions): () => void {
  let stopped = false;
  let inFlight = false;
  const startedAt = now();

  const timeoutMsg =
    "Update installer did not restart the app in time. Click Check Now or Download & Update to try again.";

  const stop = () => {
    if (stopped) return;
    stopped = true;
    globalThis.clearInterval(intervalId);
    globalThis.clearTimeout(timeoutId);
    focusTarget?.removeEventListener("focus", handleFocus);
  };

  const probe = async () => {
    if (stopped || inFlight) return;
    if (now() - startedAt >= timeoutMs) {
      stop();
      onTimeout(timeoutMsg);
      return;
    }

    inFlight = true;
    try {
      const nextStatus = await checkStatus();
      if (stopped) return;
      if (isRestartedBackend(nextStatus, previousInstanceId)) {
        stop();
        onRestarted(nextStatus);
        return;
      }
    } catch {
      // Expected while the old backend shuts down and the new version restarts.
    } finally {
      inFlight = false;
    }

    if (!stopped && now() - startedAt >= timeoutMs) {
      stop();
      onTimeout(timeoutMsg);
    }
  };

  const handleFocus = () => {
    void probe();
  };

  const intervalId = globalThis.setInterval(() => {
    void probe();
  }, pollIntervalMs);

  const timeoutId = globalThis.setTimeout(() => {
    if (!stopped) {
      stop();
      onTimeout(timeoutMsg);
    }
  }, timeoutMs);

  focusTarget?.addEventListener("focus", handleFocus);

  return stop;
}
