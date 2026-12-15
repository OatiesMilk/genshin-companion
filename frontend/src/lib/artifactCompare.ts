import type {
  CharacterBuildResponse,
  ScannedArtifact,
} from "../types/api";

export interface SubstatComparisonRow {
  key: string;
  label: string;
  isPercent: boolean;
  baselineValue: number | null;
  candidateValue: number | null;
  delta: number | null;
  baselineRv: number | null;
  candidateRv: number | null;
}

export interface ArtifactComparisonResult {
  baselineId: number;
  candidateId: number;
  sameSlot: boolean;
  cvDelta: number;
  rvDelta: number;
  projectedAvgCvDelta: number;
  substatRows: SubstatComparisonRow[];
}

function normalizeName(name: string): string {
  return name.trim().toLowerCase().replace(/\s+/g, " ");
}

/**
 * Extract normalized active (non-completed) character names from Planner builds
 * so the Artifact Scorer can highlight characters the user is actively building.
 */
export function getPlannerBuildCharacterNames(
  builds: readonly Pick<CharacterBuildResponse, "character_name" | "completed">[]
): Set<string> {
  const names = new Set<string>();
  for (const build of builds) {
    if (build.completed) continue;
    const norm = normalizeName(build.character_name);
    if (norm) names.add(norm);
  }
  return names;
}

export function isCharacterInActiveBuilds(
  characterName: string,
  activeBuildNames: ReadonlySet<string>
): boolean {
  if (activeBuildNames.size === 0) return false;
  return activeBuildNames.has(normalizeName(characterName));
}

/**
 * Compare a candidate scanned artifact against a pinned baseline artifact.
 * Positive deltas mean the candidate is higher than the baseline.
 */
export function compareArtifacts(
  baseline: ScannedArtifact,
  candidate: ScannedArtifact
): ArtifactComparisonResult {
  const baselineByKey = new Map(baseline.substats.map((s) => [s.key, s]));
  const candidateByKey = new Map(candidate.substats.map((s) => [s.key, s]));

  const orderedKeys: string[] = [];
  for (const sub of candidate.substats) {
    orderedKeys.push(sub.key);
  }
  for (const sub of baseline.substats) {
    if (!candidateByKey.has(sub.key)) {
      orderedKeys.push(sub.key);
    }
  }

  const substatRows: SubstatComparisonRow[] = orderedKeys.map((key) => {
    const base = baselineByKey.get(key) ?? null;
    const cand = candidateByKey.get(key) ?? null;
    const ref = cand ?? base!;
    const baselineValue = base ? base.value : null;
    const candidateValue = cand ? cand.value : null;
    const delta =
      baselineValue !== null && candidateValue !== null
        ? Number((candidateValue - baselineValue).toFixed(2))
        : null;

    return {
      key,
      label: ref.label,
      isPercent: ref.is_percent,
      baselineValue,
      candidateValue,
      delta,
      baselineRv: base ? base.rv_percent : null,
      candidateRv: cand ? cand.rv_percent : null,
    };
  });

  return {
    baselineId: baseline.id,
    candidateId: candidate.id,
    sameSlot: baseline.slot === candidate.slot,
    cvDelta: Number((candidate.cv - baseline.cv).toFixed(1)),
    rvDelta: Number((candidate.rv_percent - baseline.rv_percent).toFixed(1)),
    projectedAvgCvDelta: Number(
      (candidate.projected_avg_cv - baseline.projected_avg_cv).toFixed(1)
    ),
    substatRows,
  };
}
