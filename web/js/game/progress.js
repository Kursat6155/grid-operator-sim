// Progress summary for the six scored levels; the free sandbox never counts.

export const SCORED_LEVEL_IDS = Object.freeze([
  "balance",
  "bigloss",
  "aug9",
  "network",
  "storm",
  "apr28",
]);

export function progressSummary(best = {}) {
  const cleared = SCORED_LEVEL_IDS.filter((id) => best[id]?.won).length;
  const played = SCORED_LEVEL_IDS.filter((id) => best[id]).length;
  if (played === 0) return "No levels completed yet.";
  return `${cleared} of ${SCORED_LEVEL_IDS.length} levels cleared. Best scores are saved for played levels (${played}).`;
}
