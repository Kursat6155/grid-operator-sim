// Optional equations panels for each level.

import { el } from "./dom.js";

function p(text) {
  return el("p", { text });
}

function code(text) {
  return el("pre", { class: "equation-block", text });
}

export function equationsNode(levelId) {
  const details = el("details", { class: "panel equations-panel" });
  details.appendChild(el("summary", { text: "Show equations" }));
  const body = el("div", { class: "equations-body" });
  body.appendChild(
    p(
      "One-machine centre-of-inertia model used in levels 1–3 and the sandbox, identical to the Python package:",
    ),
  );
  body.appendChild(
    code("2E/f0 · df/dt = P_response(t) − loss(t) + D(f0 − f)"),
  );
  body.appendChild(
    p(
      "E is kinetic energy (GVA·s), f0 = 50 Hz, f is frequency (Hz), loss(t) is lost generation or imports (MW), D = 350/0.5 × (demand / 29,000) MW/Hz. Dynamic and enhanced response are proportional to frequency deviation, reach full output at 0.5 Hz below 50 Hz, and follow a first-order lag. Static blocks latch at their trigger and ramp to full output over their delivery time. Low frequency demand disconnection latches at 48.8 Hz. Integration is fixed-step classical RK4 with dt = 0.05 s in the exported test vectors.",
    ),
  );

  if (levelId === "balance") {
    body.appendChild(
      p(
        "Level 1: the controllable plant has 500 MW of automatic droop response with a 2 s lag and saturates at 0.5 Hz deviation. Each raise or lower changes the plant baseline by 100 MW; demand changes in scheduled steps. Frequency is the same shared signal as in the Python model.",
      ),
    );
  } else if (levelId === "bigloss") {
    body.appendChild(
      p(
        "Level 2: a 1,000 MW loss occurs at t = 0 at 29 GW demand. Cost in teaching units = 5 per GVA·s of inertia + 2 per MW of dynamic reserve + 2 per MW of fast enhanced reserve + 2 per MW of static reserve (49.6 Hz trigger, 1 s delivery). Budget = 2,200. Win requires minimum frequency ≥ 49.2 Hz AND the 500 ms average RoCoF no steeper than 0.125 Hz/s.",
      ),
    );
    body.appendChild(
      p(
        "The 0.125 Hz/s relay setting is a common loss-of-mains protection threshold; the looser alternative of 0.5 Hz/s would allow a 60 GVA·s machine (about 0.38 Hz/s) to pass and would not force enough inertia. The 500 ms average is ((f(0.5 s) − f(0))/0.5 s).",
      ),
    );
  } else if (levelId === "aug9") {
    body.appendChild(
      p(
        "Level 3: 9 August 2019, 0–180 s after the fault, using the operator's later figures with as-delivered response. Extra fast response adds to the 0.5 s enhanced lag; extra inertia adds GVA·s; timed pumped storage injects its chosen MW from the chosen delay onward. Cost = 4 per MW of extra fast response + 3 per GVA·s of extra inertia + 2 per MW of pumped storage; budget = 1,200 teaching units. The -200 MW protection item is applied by a 49.0 Hz trigger and low frequency demand disconnection (LFDD) at 48.8 Hz by a 48.8 Hz trigger.",
      ),
    );
    body.appendChild(
      p(
        "The operator model inputs are partly circular: the -430 MW RoCoF loss, -100 MW drift and -200 MW protection item were inferred from the same frequency trace. The report timeline rows are the published account; the game adds these inferred items to the operator account. The calibration lags (2.0 s dynamic, 0.5 s enhanced) were chosen on 1 July 2019 only.",
      ),
    );
  } else if (levelId === "network") {
    body.appendChild(
      p(
        "Level 4: DC power flow on the IEEE RTS-24 network (100 MVA base):",
      ),
    );
    body.appendChild(
      code(
        "P_ij = (100 / x_ij) · (θ_i − θ_j),   B θ = P injections",
      ),
    );
    body.appendChild(
      p(
        "Each island is solved separately with its own reference bus. Overload timers use the three ratings (rate A continuous, rate B long-time emergency, rate C short-time emergency): above rate A for 900 s, above rate B for 60 s, above rate C for 1 s (a modelling choice). If a line trips and an island forms, load and generation are balanced proportionally inside the island. Level 4 starts with line 6-10 out and line 1-2 overloaded; a second line fails between 10 and 16 s depending on the storm number. Control actions are limited to 10 MW and generator output ramps at 5 MW/s; shedding load also ramps generation down by the same MW.",
      ),
    );
  } else if (levelId === "storm") {
    body.appendChild(
      p(
        "Level 5: storm week on the week-51 RTS load curve. Three line failures chosen from the storm number are drawn from six candidate branches; repair times are 1.4–2.2 times the branch table mean plus 1 h crew travel. Each failure runs the same cascade model as level 4 from the dispatch in force at that moment. Load lost in a cascade stays lost for 1 h; overload-tripped lines then return and the exported O1 or O2 dispatch for the remaining outages applies.",
      ),
    );
    body.appendChild(
      p(
        "The exported dispatch table contains the real Python OperatorModel O1 (cheapest within continuous ratings) and O2 (preventive N-1 dispatch with its N-1 limit 1% inside the continuous rating, so one non-islanding failure sheds no load) results for every subset of the six candidate lines at five load levels. A day's policy can be changed once per day; a second crew costs 200,000 USD and can be hired once.",
      ),
    );
    body.appendChild(
      code(
        "objective = generation cost + hire cost + 10,000 USD/MWh × unserved energy (EENS)",
      ),
    );
    body.appendChild(
      p(
        "Comparison operators on the same storm are always-cheapest and always-safe, both first-come-first-served with no second crew. The goal is to beat both objectives; the result chart compares all three.",
      ),
    );
  } else if (levelId === "sandbox") {
    body.appendChild(
      p(
        "Sandbox: every slider changes the same frequency equation directly. Static reserve triggers at 49.6 Hz and delivers over 1 s; low frequency demand disconnection (LFDD) disconnects the chosen demand at 48.8 Hz. Use the 1,000 MW loss with no reserves to see the pure inertial slope, then add inertia or response.",
      ),
    );
  }
  details.appendChild(body);
  return details;
}
