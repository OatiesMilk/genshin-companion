import { useState, type ReactNode } from "react";
import { Check, ChevronDown, ChevronRight, GripVertical, Trash2 } from "lucide-react";
import type { BuildHubFilter } from "../lib/m5Helpers";
import {
  movePlannerCard,
  orderPlannerCards,
  readPlannerLayout,
  savePlannerLayout,
  type PlannerLayout,
} from "../lib/plannerLayout";

export interface PlannerCard {
  key: string;
  section: Exclude<BuildHubFilter, "all">;
  name: string;
  completed: boolean;
  openToday: boolean;
  busy: boolean;
  badges: ReactNode;
  summary: ReactNode;
  compactSummary?: ReactNode;
  renderDetails: () => ReactNode;
  onToggleComplete?: () => void;
  onDelete?: () => void;
}

const emptyMessages = {
  all: "No builds or custom goals yet. Add a character, weapon, or custom goal above.",
  characters: "No character builds yet. Click “+ Add Character” to plan ascension & talents.",
  weapons: "No weapon builds yet. Click “+ Add Weapon” to plan 4★/5★ weapon ascension.",
  custom: "No custom farming goals yet. Click “+ Custom Goal” to add one.",
};

export function PlannerCardList({
  cards,
  filter,
}: {
  cards: PlannerCard[];
  filter: BuildHubFilter;
}) {
  const [layout, setLayout] = useState(readPlannerLayout);
  const [saveFailed, setSaveFailed] = useState(false);
  const [dragging, setDragging] = useState<string | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const ordered = orderPlannerCards(cards, layout.order);
  const visible = ordered.filter((card) => filter === "all" || card.section === filter);
  const keys = visible.map((card) => card.key);

  function save(next: PlannerLayout) {
    setLayout(next);
    setSaveFailed(!savePlannerLayout(next));
  }

  function move(source: string, destination: string) {
    if (source === destination || !keys.includes(source)) return;
    const order = movePlannerCard(ordered.map((card) => card.key), keys, source, destination);
    save({ ...layout, order });
  }

  function endDrag() {
    setDragging(null);
    setTarget(null);
  }

  if (!visible.length) {
    return (
      <div className="rounded-lg bg-ui-inset border border-dashed border-ui-subtle py-5 text-center text-sm text-ui-muted">
        {emptyMessages[filter]}
      </div>
    );
  }

  return (
    <div className="space-y-2.5">
      {saveFailed && (
        <p role="status" className="text-sm text-ui-gold-text">
          Browser storage unavailable. Planner layout changes won’t survive a reload.
        </p>
      )}
      {visible.map((card, index) => {
        const { key, completed, busy } = card;
        const collapsed = layout.collapsed.includes(key);
        const label = `${card.name} ${card.section === "custom" ? "goal" : "build"}`;
        const openToday = card.openToday && !completed;
        const dropBefore = dragging !== null && keys.indexOf(dragging) > index;

        return (
          <div
            key={key}
            data-build-card={key}
            className={`relative rounded-xl border p-3 transition-colors ${
              completed
                ? "bg-ui-inset/60 border-ui-subtle opacity-70"
                : openToday
                  ? "bg-ui-inset border-ui-gold-border"
                  : "bg-ui-inset border-ui-subtle"
            } ${dragging === key ? "opacity-50" : ""}`}
            onDragOver={(event) => {
              if (!dragging) return;
              event.preventDefault();
              event.dataTransfer.dropEffect = "move";
              setTarget(key);
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                setTarget(null);
              }
            }}
            onDrop={(event) => {
              if (!dragging) return;
              event.preventDefault();
              move(dragging, key);
              endDrag();
            }}
          >
            {target === key && dragging !== key && (
              <div className={`pointer-events-none absolute inset-x-0 h-0.5 rounded bg-ui-gold ${
                dropBefore ? "-top-1.5" : "-bottom-1.5"
              }`} />
            )}
            <div className="flex items-start gap-2">
              {keys.length > 1 && (
                <button
                  type="button"
                  draggable
                  aria-label={`Reorder ${label}, position ${index + 1} of ${keys.length}`}
                  aria-keyshortcuts="ArrowUp ArrowDown Home End"
                  title="Drag to reorder or use ↑ / ↓, Home or End"
                  className="-ml-2 shrink-0 cursor-grab rounded p-1 text-ui-muted hover:text-ui-gold-text active:cursor-grabbing"
                  onDragStart={(event) => {
                    event.dataTransfer.effectAllowed = "move";
                    event.dataTransfer.setData("application/x-planner-card", key);
                    setDragging(key);
                  }}
                  onDragEnd={endDrag}
                  onKeyDown={(event) => {
                    const positions: Record<string, number> = {
                      ArrowUp: index - 1,
                      ArrowDown: index + 1,
                      Home: 0,
                      End: keys.length - 1,
                    };
                    if (!(event.key in positions)) return;
                    event.preventDefault();
                    const destination = keys[positions[event.key]];
                    if (!destination || destination === key) return;
                    const handle = event.currentTarget;
                    move(key, destination);
                    requestAnimationFrame(() => {
                      handle.focus();
                      handle.scrollIntoView?.({ block: "nearest" });
                    });
                  }}
                >
                  <GripVertical className="h-4 w-4 pointer-events-none" />
                </button>
              )}
              <button
                type="button"
                disabled={busy || !card.onToggleComplete}
                onClick={card.onToggleComplete}
                aria-pressed={completed}
                title={completed ? "Mark incomplete" : "Mark completed"}
                aria-label={`Mark ${label} ${completed ? "incomplete" : "completed"}`}
                className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border transition-colors ${
                  completed
                    ? "bg-emerald-500 border-emerald-400 text-ui-gold-ink"
                    : "bg-ui-card border-ui-strong hover:border-[#D4AF37]"
                }`}
              >
                {completed && <Check className="w-4 h-4 stroke-[3]" />}
              </button>

              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className={`text-sm font-bold break-words min-w-0 ${
                    completed ? "line-through text-ui-secondary" : "text-ui-primary"
                  }`}>
                    {card.name}
                  </span>
                  {card.badges}
                  {openToday && (
                    <span className="rounded px-1.5 py-0.5 text-xs font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                      Open Today
                    </span>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-ui-secondary tabular-nums">
                  {collapsed ? card.compactSummary ?? card.summary : card.summary}
                </div>
              </div>

              <button
                type="button"
                aria-expanded={!collapsed}
                aria-label={`${collapsed ? "Expand" : "Collapse"} ${label}`}
                title={collapsed ? "Expand" : "Collapse"}
                onClick={() => save({
                  ...layout,
                  collapsed: collapsed
                    ? layout.collapsed.filter((id) => id !== key)
                    : [...layout.collapsed, key],
                })}
                className="shrink-0 rounded p-1 text-ui-secondary hover:bg-ui-card hover:text-ui-gold-text"
              >
                {collapsed ? <ChevronRight className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}
              </button>
              {card.onDelete && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={card.onDelete}
                  aria-label={`Delete ${label}`}
                  className="shrink-0 rounded p-1 text-ui-muted hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              )}
            </div>
            {!collapsed && card.renderDetails()}
          </div>
        );
      })}
    </div>
  );
}
