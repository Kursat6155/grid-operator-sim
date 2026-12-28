// Plain-language result and event sentences. Pure functions, no DOM access.

function fixed(value, digits) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(digits) : "—";
}

function millions(value) {
  const number = Number(value);
  return Number.isFinite(number) ? `$${(number / 1e6).toFixed(2)}M` : "—";
}

function trimmed(value, digits) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number.toFixed(digits).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}

function actionPhrase(count) {
  const n = Number(count) || 0;
  if (n === 0) return "no plant commands";
  return `${n} plant command${n === 1 ? "" : "s"}`;
}

function outcomeOf(result, outcomeOverride) {
  if (outcomeOverride) return outcomeOverride;
  if (result?.tie) return "tie";
  return result?.won ? "win" : "loss";
}

function balanceSentence(result, outcome) {
  const duration = Number(result.duration_s ?? 120);
  const pct = fixed(Number(result.in_band_fraction ?? 0) * 100, 1);
  const commands = actionPhrase(result.action_count);
  if (outcome === "win") {
    return `Frequency stayed in the 49.8–50.2 Hz band for ${pct}% of the ${fixed(duration, 0)} s shift, clearing the 90% goal with ${commands}.`;
  }
  if (outcome === "tie") {
    return `Frequency stayed in the 49.8–50.2 Hz band for ${pct}% of the ${fixed(duration, 0)} s shift, exactly on the 90% goal with ${commands}.`;
  }
  return `Frequency stayed in the 49.8–50.2 Hz band for ${pct}% of the ${fixed(duration, 0)} s shift, below the 90% goal (lowest ${fixed(result.min_frequency_hz, 3)} Hz, highest ${fixed(result.max_frequency_hz, 3)} Hz) with ${commands}.`;
}

function bigLossSentence(result, outcome) {
  const minimum = fixed(result.minimum_hz, 3);
  const speed = fixed(Math.abs(Number(result.rocof_500ms_hz_per_s)), 3);
  const cost = fixed(result.cost, 0);
  const budget = fixed(result.budget ?? 2200, 0);
  const target = fixed(result.target_hz ?? 49.2, 1);
  const rocofLimit = fixed(result.rocof_limit_hz_per_s ?? 0.125, 3);
  if (outcome === "win") {
    return `Met both limits: minimum ${minimum} Hz (limit ${target} Hz), 500 ms speed of frequency change ${speed} Hz/s (limit ${rocofLimit} Hz/s) and cost ${cost} of ${budget} teaching units.`;
  }
  if (outcome === "tie") {
    return `Finished on the boundary: minimum ${minimum} Hz, 500 ms speed of frequency change ${speed} Hz/s and cost ${cost} of ${budget} teaching units.`;
  }
  const missed = [];
  if (!result.frequency_ok || Number(result.minimum_hz) < Number(result.target_hz ?? 49.2) - 1e-9) {
    missed.push(`minimum ${minimum} Hz below the ${target} Hz limit`);
  }
  if (
    !result.rocof_ok ||
    Math.abs(Number(result.rocof_500ms_hz_per_s)) > Number(result.rocof_limit_hz_per_s ?? 0.125) + 1e-9
  ) {
    missed.push(`500 ms speed of frequency change ${speed} Hz/s above the ${rocofLimit} Hz/s limit`);
  }
  if (!result.within_budget || Number(result.cost) > Number(result.budget ?? 2200) + 1e-9) {
    missed.push(`cost ${cost} above the ${budget} teaching-unit budget`);
  }
  if (missed.length === 0) missed.push("the result did not meet the win rule");
  return `Missed ${missed.join("; ")}.`;
}

function aug9Sentence(result, outcome) {
  const minimum = trimmed(result.minimum_hz, 4);
  const cost = fixed(result.cost, 0);
  const budget = fixed(result.budget ?? 1200, 0);
  const trigger = result.lfdd_trigger_time_s;
  if (outcome === "win") {
    return `Held minimum ${minimum} Hz above the 48.8 Hz limit without automatic demand cut at cost ${cost} of ${budget} teaching units.`;
  }
  if (outcome === "tie") {
    return `Finished on the boundary at minimum ${minimum} Hz and cost ${cost} of ${budget} teaching units.`;
  }
  const missed = [];
  if (trigger !== null && trigger !== undefined) {
    missed.push(`automatic demand cut triggered at ${fixed(trigger, 2)} s`);
  }
  if (Number(result.minimum_hz) < 48.8 - 1e-9) {
    missed.push(`minimum ${minimum} Hz fell below the 48.8 Hz limit`);
  }
  if (!result.within_budget || Number(result.cost) > Number(result.budget ?? 1200) + 1e-9) {
    missed.push(`cost ${cost} exceeded the ${budget} teaching-unit budget`);
  }
  if (missed.length === 0) missed.push("the 180 s event did not clear the win rule");
  return `Did not clear the goal: ${missed.join("; ")}.`;
}

function networkSentence(result, outcome) {
  const shed = fixed(result.load_shed_mw, 0);
  const pct = fixed(Number(result.load_shed_fraction ?? 0) * 100, 1);
  const labels =
    result.tripped_branch_labels && result.tripped_branch_labels.length > 0
      ? result.tripped_branch_labels
      : (result.tripped_branches || []).map((pos) => String(pos));
  const trips = labels.length;
  const tripPhrase =
    trips === 0
      ? "no extra line tripped"
      : `extra line${trips === 1 ? "" : "s"} ${labels.join(", ")} tripped`;
  const actionCount = Number(result.action_count) || 0;
  const actions = `${actionCount} control action${actionCount === 1 ? "" : "s"}`;
  if (outcome === "win") {
    return `No extra line tripped and load shed was ${shed} MW (${pct}%, within the 5% limit) after ${actions}.`;
  }
  if (outcome === "tie") {
    const noTrips = trips === 0 ? "No extra line tripped" : `Extra line${trips === 1 ? "" : "s"} ${labels.join(", ")} tripped`;
    return `${noTrips} and load shed was ${shed} MW (${pct}%), exactly on the 5% limit after ${actions}.`;
  }
  const shedPhrase =
    Number(result.load_shed_fraction ?? 0) > 0.05 + 1e-12
      ? `load shed was ${shed} MW (${pct}%, above the 5% limit)`
      : `load shed was ${shed} MW (${pct}%, within the 5% limit)`;
  return `Goal not met: ${tripPhrase} and ${shedPhrase} after ${actions}.`;
}

function stormSentence(result, outcome) {
  const baselines = result.baselines || null;
  const cheap = baselines ? millions(baselines.cheap.objective_cost_usd) : "not available";
  const safe = baselines ? millions(baselines.secure.objective_cost_usd) : "not available";
  const crew = result.second_crew_hired ? "hired second crew" : "single crew";
  const breakdown = `generation ${millions(result.generation_cost_usd)}, unserved energy ${fixed(result.eens_mwh, 0)} MWh, hire ${millions(result.hire_cost_usd)}`;
  const total = millions(result.objective_cost_usd);
  if (outcome === "win") {
    return `Total cost ${total} beat both comparison operators (always-cheapest ${cheap}, always-safe ${safe}) with ${breakdown}; the daily policy, repair order and ${crew} decided the week.`;
  }
  if (outcome === "tie") {
    const best =
      baselines
        ? millions(Math.min(baselines.cheap.objective_cost_usd, baselines.secure.objective_cost_usd))
        : total;
    return `Total cost ${total} tied the lower comparison operator at ${best} (always-cheapest ${cheap}, always-safe ${safe}) with ${breakdown} and a ${crew}.`;
  }
  return `Total cost ${total} did not finish below both comparison operators (always-cheapest ${cheap}, always-safe ${safe}): ${breakdown} with a ${crew}.`;
}

function apr28Sentence(result, outcome) {
  const lost = Number(result.lost_mw).toLocaleString("en-US");
  const cost = fixed(result.cost, 0);
  const budget = fixed(result.budget ?? 600, 0);
  const limit = fixed(result.max_lost_mw ?? 355, 0);
  const trips = Array.isArray(result.trips) ? result.trips.length : null;
  if (outcome === "win") {
    if (Number(result.lost_mw ?? 0) <= 1e-9) {
      return `No plant group tripped and the plan cost ${cost} of ${budget} teaching units.`;
    }
    const groupPhrase =
      trips === 1 || (trips === null && Number(result.lost_mw) <= 355 + 1e-9)
        ? "One plant group"
        : `${trips ?? "Some"} plant groups`;
    return `${groupPhrase} (${lost} MW) tripped, within the ${limit} MW limit, at cost ${cost} of ${budget} teaching units.`;
  }
  if (outcome === "tie") {
    return `Finished on the boundary with ${lost} MW lost at cost ${cost} of ${budget} teaching units.`;
  }
  const missed = [];
  if (Number(result.lost_mw ?? 0) > Number(result.max_lost_mw ?? 355) + 1e-9) {
    missed.push(`lost ${lost} MW above the ${limit} MW limit`);
  }
  if (
    !result.within_budget ||
    Number(result.cost) > Number(result.budget ?? 600) + 1e-9
  ) {
    missed.push(`cost ${cost} exceeded the ${budget}-unit budget`);
  }
  if (missed.length === 0) missed.push("the 90 s run did not clear the win rule");
  return `Did not clear the goal: ${missed.join("; ")}.`;
}

function formatMw(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return Number.isInteger(number) ? String(number) : number.toFixed(1).replace(/\.0$/, "");
}

export function apr28Explanation(result) {
  if (!result) return [];
  const lost = Number(result.lost_mw ?? 0);
  const cost = fixed(result.cost, 0);
  const budget = fixed(result.budget ?? 600, 0);
  const maxKv = fixed(result.max_kv, 1);
  const trips = Array.isArray(result.trips)
    ? result.trips
    : (result.trip_times_s || [])
        .map((time, index) => (time === null ? null : { time_s: time, group_index: index }))
        .filter(Boolean);
  const firstTrip =
    trips.length > 0
      ? Math.min(...trips.map((trip) => Number(trip.time_s)))
      : result.first_trip_s !== null && result.first_trip_s !== undefined
        ? Number(result.first_trip_s)
        : null;
  const sentences = [];
  if (trips.length === 0) {
    sentences.push(
      `By 12:33:30 no plant group had tripped; the highest voltage was ${maxKv} kV and the plan cost ${cost} of ${budget} units.`,
    );
  } else if (lost <= 355 + 1e-9) {
    sentences.push(
      `By 12:33:30 one plant group (${formatMw(lost)} MW) had tripped at ${fixed(firstTrip, 1)} s; the highest voltage was ${maxKv} kV and the plan cost ${cost} of ${budget} units.`,
    );
  } else {
    sentences.push(
      `By 12:33:30, ${trips.length} plant groups had tripped, losing ${Number(lost).toLocaleString("en-US")} MW; the first went at ${fixed(firstTrip, 1)} s and the highest voltage was ${maxKv} kV.`,
    );
  }
  sentences.push(
    `Losing a plant raises the voltage because it stops absorbing reactive power and the line carries less active power${
      trips.length > 1 ? ", so each loss pushed the next group closer to its limit" : ""
    }.`,
  );
  if (!result.won) {
    if (
      result.latest_command_s !== null &&
      result.latest_command_s !== undefined &&
      Number(result.latest_command_s) > 16.1 + 1e-9
    ) {
      sentences.push(
        "The last useful moment was 12:32:16 (16.1 s), when the voltage still looked normal at 413.4 kV; a command sent later connects after the second group has gone.",
      );
    }
    if (!result.within_budget || Number(result.cost) > Number(result.budget ?? 600) + 1e-9) {
      sentences.push(
        "Try a plan within 600 units: protection review alone costs 400 and keeps every group connected.",
      );
    } else {
      sentences.push(
        "Try protection review before starting, or send a reactor command early: it needs 60 s to connect.",
      );
    }
  } else if (lost <= 1e-9) {
    if (result.config?.protection_review) {
      sentences.push(
        "Try 50% voltage control without protection review to compare two ways to keep every group connected.",
      );
    } else if (Number(result.config?.control_pct ?? 0) >= 50) {
      sentences.push(
        "Try protection review instead: it also keeps every group connected and costs 400 units.",
      );
    } else {
      sentences.push(
        "Try protection review or 50% voltage control to compare two ways to keep every group connected.",
      );
    }
  } else {
    sentences.push(
      "Try protection review or 50% voltage control to keep every group connected; both fit the 600-unit budget.",
    );
  }
  return sentences;
}


export function resultSentence(levelId, result, outcomeOverride = null) {
  if (!result) return "No result is available yet.";
  const outcome = outcomeOf(result, outcomeOverride);
  if (levelId === "balance") return balanceSentence(result, outcome);
  if (levelId === "bigloss") return bigLossSentence(result, outcome);
  if (levelId === "aug9") return aug9Sentence(result, outcome);
  if (levelId === "network") return networkSentence(result, outcome);
  if (levelId === "storm") return stormSentence(result, outcome);
  if (levelId === "apr28") return apr28Sentence(result, outcome);
  return "The sandbox has no score; the curve shows how inertia, reserves and automatic demand cut act.";
}

export function stormFailureSentence(failure, cascade, lineLabel) {
  const time = fixed(failure?.time_h, 2).replace(/\.?0+$/, "");
  const label = lineLabel || `branch ${failure?.branch_id ?? "?"}`;
  const shed = Number(cascade?.load_shed_mw ?? 0);
  const tripped = (cascade?.tripped_branches || []).length;
  const shedText = shed > 1e-6 ? `${fixed(shed, 0)} MW of load was shed` : "no load was shed";
  const tripText =
    tripped > 0
      ? `${tripped} overloaded line${tripped === 1 ? "" : "s"} tripped`
      : "no extra line tripped";
  return `${label.charAt(0).toUpperCase()}${label.slice(1)} failed at ${time} h; ${tripText} and ${shedText}.`;
}
