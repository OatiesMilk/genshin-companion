export interface PlannerLayout {
  order: string[];
  collapsed: string[];
}

const STORAGE_KEY = "genshin-companion-planner-layout-v1";

function cardKeys(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.filter(
    (key): key is string =>
      typeof key === "string" && /^(char|weapon|goal):\d+$/.test(key)
  ))];
}

export function readPlannerLayout(): PlannerLayout {
  try {
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "null");
    return { order: cardKeys(saved?.order), collapsed: cardKeys(saved?.collapsed) };
  } catch {
    return { order: [], collapsed: [] };
  }
}

export function savePlannerLayout(layout: PlannerLayout): boolean {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(layout));
    return true;
  } catch {
    return false;
  }
}

export function orderPlannerCards<T extends { key: string }>(
  cards: readonly T[],
  order: readonly string[]
): T[] {
  const rank = new Map(order.map((key, index) => [key, index]));
  return [...cards].sort(
    (a, b) => (rank.get(a.key) ?? order.length) - (rank.get(b.key) ?? order.length)
  );
}

// A filtered move only replaces visible slots in the full list.
export function movePlannerCard(
  order: readonly string[],
  visible: readonly string[],
  source: string,
  target: string
): string[] {
  const from = visible.indexOf(source);
  const to = visible.indexOf(target);
  if (from < 0 || to < 0 || from === to) return [...order];

  const moved = [...visible];
  moved.splice(from, 1);
  moved.splice(to, 0, source);
  const slots = new Set(visible);
  let i = 0;
  return order.map((key) => (slots.has(key) ? moved[i++] : key));
}
