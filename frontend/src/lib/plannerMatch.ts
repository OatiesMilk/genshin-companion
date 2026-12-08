import type { DomainScheduleItem, FarmingGoalResponse } from "../types/api";

/**
 * Returns true if an active farming goal matches a specific domain reward series
 * (not just the shared domain building name, which drops 3 different series on Sunday).
 */
export function goalMatchesDomainSeries(
  goal: Pick<FarmingGoalResponse, "domain_name" | "material_name" | "completed">,
  domain: Pick<DomainScheduleItem, "domain_name" | "series_name" | "materials">
): boolean {
  if (goal.completed) return false;

  const goalDomain = goal.domain_name.trim().toLowerCase();
  const domName = domain.domain_name.trim().toLowerCase();
  if (!goalDomain || goalDomain !== domName) {
    return false;
  }

  const goalMaterial = goal.material_name.trim().toLowerCase();
  if (!goalMaterial) {
    return false;
  }

  const matchesExactMaterial = domain.materials.some(
    (mat) => mat.trim().toLowerCase() === goalMaterial
  );
  if (matchesExactMaterial) {
    return true;
  }

  const seriesLower = domain.series_name.trim().toLowerCase();
  return Boolean(seriesLower && goalMaterial.includes(seriesLower));
}

/**
 * Maps each DomainScheduleItem.id to the list of active goal target names needing that series.
 */
export function buildGoalsByDomainId(
  goals: FarmingGoalResponse[],
  domains: DomainScheduleItem[]
): Map<string, string[]> {
  const map = new Map<string, string[]>();
  for (const dom of domains) {
    const matchedTargets: string[] = [];
    for (const goal of goals) {
      if (goalMatchesDomainSeries(goal, dom)) {
        matchedTargets.push(goal.target_name);
      }
    }
    if (matchedTargets.length > 0) {
      map.set(dom.id, matchedTargets);
    }
  }
  return map;
}
