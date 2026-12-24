// Reference player with human reaction time and action gap in REAL seconds.
// It sees only the same views as the browser player and advances the model
// with the real clock pacing function used by the browser loop.

import { createSession } from "../web/js/game/index.js";
import { advanceClock, clockRate, takeClockSteps } from "../web/js/game/pacing.js";
import { networkOnlineRule } from "../web/js/game/networkLevel.js";
import { onlineStormRule } from "../web/js/game/storm.js";

const BALANCE_BASE_MW = 25000;

export function playHumanLevel(levelId, seed, data, options = {}) {
  const reactionS = Number(options.reactionS ?? 0);
  const gapS = Number(options.gapS ?? 0);
  const speed = Number(options.speed ?? 1);
  const realDt = Number(options.realDt ?? 0.05);
  const session = createSession(levelId, seed, data);
  let realTime = 0;
  let accumulator = 0;
  let lastActionReal = -1e9;
  let overloadStartReal = null;
  let wasOverloaded = false;
  let pendingStorm = null;
  const demandHistory = [];
  const expanded = Math.max(0, reactionS) + 0.01;
  const maxRealSeconds = Number(options.maxRealSeconds ?? 1000);
  let guard = 0;

  while (!session.isDone() && realTime < maxRealSeconds && guard < 2000000) {
    guard += 1;
    const view = session.getView();

    if (levelId === "balance") {
      demandHistory.push([realTime, Number(view.demand_mw)]);
      const delayed = demandHistory.filter(
        ([seenAt]) => seenAt <= realTime - reactionS + 1e-9,
      );
      const seen = delayed[delayed.length - 1];
      if (seen && realTime - lastActionReal >= gapS - 1e-9) {
        const gap = seen[1] - BALANCE_BASE_MW - Number(view.plant_target_mw);
        if (Math.abs(gap) >= 50) {
          try {
            session.applyAction({
              t: session.time,
              type: "delta",
              mw: Math.sign(gap) * 100,
            });
            lastActionReal = realTime;
          } catch (error) {
            // An action can be rejected if the state changed while reacting.
          }
        }
      }
    } else if (levelId === "network") {
      const overloaded = (view.overloads || []).length > 0;
      if (overloaded && !wasOverloaded) overloadStartReal = realTime;
      if (!overloaded) overloadStartReal = null;
      wasOverloaded = overloaded;
      if (
        overloaded &&
        overloadStartReal !== null &&
        realTime - overloadStartReal >= reactionS - 1e-9 &&
        realTime - lastActionReal >= gapS - 1e-9
      ) {
        const action = networkOnlineRule({ ...view });
        if (action) {
          try {
            session.applyAction({ t: session.time, ...action });
            lastActionReal = realTime;
          } catch (error) {
            // Ignore a rejected action; the next overloaded view retries.
          }
        }
      }
    } else if (levelId === "storm") {
      const rule = onlineStormRule(view);
      const key = JSON.stringify([rule.policy, rule.order, rule.hire]);
      if (!pendingStorm || pendingStorm.key !== key) {
        pendingStorm = { key, real: realTime };
      }
      if (realTime - pendingStorm.real >= reactionS - 1e-9) {
        const day = Math.floor(session.time / 24 + 1e-9) + 1;
        if (rule.policy !== session.policy && session.lastPolicyDay !== day) {
          try {
            session.applyAction({ t: session.time, type: "policy", value: rule.policy });
          } catch (error) {
            // Ignore a rejected policy change.
          }
        }
        if (rule.order.length > 1 && rule.order.join() !== session.priority.join()) {
          try {
            session.applyAction({
              t: session.time,
              type: "priority",
              order: rule.order.slice(),
            });
          } catch (error) {
            // Ignore a rejected priority change.
          }
        }
        if (rule.hire && !session.secondCrewHired) {
          try {
            session.applyAction({ t: session.time, type: "hire_crew" });
          } catch (error) {
            // Ignore a rejected hire.
          }
        }
      }
    }

    const rate = clockRate(levelId, view, speed);
    accumulator = advanceClock(accumulator, realDt, rate);
    const { steps, accumulator: remainder } = takeClockSteps(accumulator, session.fixedDt);
    accumulator = remainder;
    for (let i = 0; i < steps && !session.isDone(); i += 1) session.step();
    realTime += realDt;
  }

  if (!session.isDone()) {
    throw new Error(
      `human player did not finish ${levelId} seed ${seed} within ${expanded} s; sim time ${session.time}`,
    );
  }
  return { realSeconds: realTime, result: session.result };
}

export function humanWinRate(levelId, data, options = {}, seeds = 20) {
  let wins = 0;
  let score = 0;
  let realSeconds = 0;
  for (let seed = 1; seed <= seeds; seed += 1) {
    const run = playHumanLevel(levelId, seed, data, options);
    if (run.result.won) wins += 1;
    score += run.result.score;
    realSeconds += run.realSeconds;
  }
  return {
    wins,
    seeds,
    meanScore: score / seeds,
    meanRealSeconds: realSeconds / seeds,
  };
}
