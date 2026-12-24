// Scenario naming for seeded levels and the storm week.

export function scenarioNaming(levelId, seed = 1) {
  if (levelId === "storm") {
    return {
      show: true,
      badge: `Storm number ${seed}`,
      button: "New storm",
      noun: "Storm number",
    };
  }
  if (levelId === "balance" || levelId === "network") {
    return {
      show: true,
      badge: `Scenario ${seed}`,
      button: "New scenario",
      noun: "Scenario",
    };
  }
  return { show: false, badge: "", button: "", noun: "" };
}
