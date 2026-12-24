"""Line repair crews as queued agents for the discrete-event model.

A crew is available at a depot time, takes a fixed travel time to every job
(an assumption: no geography), then spends the job's repair duration on it.
Jobs wait in a queue and are chosen by first come first served or by the
largest current overload/shed relief score supplied by the simulation.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CrewConfig:
    """Number of crews, fixed travel time and queue discipline."""

    n_crews: int = 2
    travel_h: float = 1.0
    queue_rule: str = "fcfs"

    def __post_init__(self) -> None:
        if self.n_crews < 1:
            raise ValueError("n_crews must be at least 1")
        if self.travel_h < 0.0:
            raise ValueError("travel_h must be non-negative")
        if self.queue_rule not in ("fcfs", "largest_relief"):
            raise ValueError("queue_rule must be 'fcfs' or 'largest_relief'")


@dataclass
class RepairJob:
    """One line waiting for or under repair."""

    job_id: int
    branch_pos: int
    arrival_h: float
    repair_h: float


@dataclass
class CrewPool:
    """Finite crew pool with a waiting queue."""

    config: CrewConfig

    def __post_init__(self) -> None:
        self.crew_free_times = [0.0] * self.config.n_crews
        self.waiting: list[RepairJob] = []
        self.jobs: dict[int, RepairJob] = {}
        self._next_id = 0
        self.n_submitted = 0
        self.n_assigned = 0
        self.max_queue = 0
        self.total_wait_h = 0.0

    def submit(self, branch_pos: int, arrival_h: float, repair_h: float) -> RepairJob:
        """Add a repair job and return it."""
        job = RepairJob(
            job_id=self._next_id,
            branch_pos=int(branch_pos),
            arrival_h=float(arrival_h),
            repair_h=float(repair_h),
        )
        self._next_id += 1
        self.jobs[job.job_id] = job
        self.waiting.append(job)
        self.n_submitted += 1
        self.max_queue = max(self.max_queue, len(self.waiting))
        return job

    def assign(
        self,
        now_h: float,
        score_fn=None,
    ) -> list[dict]:
        """Assign waiting jobs to crews that are free at ``now_h``."""
        available = sorted(
            (idx for idx, free in enumerate(self.crew_free_times) if free <= now_h + 1e-9),
            key=lambda idx: (self.crew_free_times[idx], idx),
        )
        assignments: list[dict] = []
        while available and self.waiting:
            if self.config.queue_rule == "fcfs":
                chosen = min(self.waiting, key=lambda job: (job.arrival_h, job.job_id))
            else:
                if score_fn is None:
                    chosen = max(
                        self.waiting,
                        key=lambda job: (0.0, -job.arrival_h, -job.job_id),
                    )
                else:
                    scored = [
                        (float(score_fn(job)), -job.arrival_h, -job.job_id, job)
                        for job in self.waiting
                    ]
                    chosen = max(scored, key=lambda item: (item[0], item[1], item[2]))[3]
            self.waiting.remove(chosen)
            crew_idx = available.pop(0)
            start_h = float(now_h)
            completion_h = start_h + self.config.travel_h + chosen.repair_h
            self.crew_free_times[crew_idx] = completion_h
            wait_h = max(0.0, start_h - chosen.arrival_h)
            self.total_wait_h += wait_h
            self.n_assigned += 1
            assignments.append(
                {
                    "job_id": chosen.job_id,
                    "branch_pos": chosen.branch_pos,
                    "crew_index": int(crew_idx),
                    "start_h": start_h,
                    "completion_h": completion_h,
                    "repair_h": chosen.repair_h,
                    "wait_h": wait_h,
                }
            )
        return assignments

    def waiting_count(self) -> int:
        return len(self.waiting)

    def stats(self) -> dict:
        return {
            "n_crews": self.config.n_crews,
            "travel_h": self.config.travel_h,
            "queue_rule": self.config.queue_rule,
            "n_submitted": self.n_submitted,
            "n_assigned": self.n_assigned,
            "max_queue": self.max_queue,
            "total_wait_h": float(self.total_wait_h),
            "final_waiting": len(self.waiting),
        }


def crew_hand_example() -> dict:
    """Hand example: three jobs, one crew, 0.5 h travel, two queue rules."""
    jobs = [
        {"branch": "A", "arrival_h": 0.0, "repair_h": 2.0, "relief": 20.0},
        {"branch": "B", "arrival_h": 0.5, "repair_h": 1.0, "relief": 80.0},
        {"branch": "C", "arrival_h": 1.0, "repair_h": 2.0, "relief": 100.0},
    ]
    results = {}
    for rule in ("fcfs", "largest_relief"):
        pool = CrewPool(CrewConfig(n_crews=1, travel_h=0.5, queue_rule=rule))
        timeline: list[dict] = []
        # Jobs arrive at 0, 0.5 and 1.0 h. Process arrivals and completions in time order.
        pending = sorted(jobs, key=lambda item: item["arrival_h"])
        next_arrival = 0
        now = 0.0
        jobs_by_id: dict[int, dict] = {}
        while next_arrival < len(pending) or pool.waiting or any(
            free > now + 1e-9 for free in pool.crew_free_times
        ):
            if next_arrival < len(pending) and pending[next_arrival]["arrival_h"] <= now + 1e-9:
                item = pending[next_arrival]
                job = pool.submit(next_arrival, item["arrival_h"], item["repair_h"])
                jobs_by_id[job.job_id] = item
                next_arrival += 1
                continue
            assignments = pool.assign(
                now,
                score_fn=lambda job: jobs_by_id[job.job_id]["relief"],
            )
            for assignment in assignments:
                item = jobs_by_id[assignment["job_id"]]
                assignment_record = dict(assignment)
                assignment_record["branch"] = item["branch"]
                timeline.append(assignment_record)
            next_times = [event["arrival_h"] for event in pending[next_arrival:]]
            next_times += [free for free in pool.crew_free_times if free > now + 1e-9]
            if not next_times:
                if not pool.waiting:
                    break
                continue
            now = min(next_times)
        results[rule] = {
            "assignments": [
                {
                    "branch": row["branch"],
                    "job_id": row["job_id"],
                    "start_h": row["start_h"],
                    "completion_h": row["completion_h"],
                    "wait_h": row["wait_h"],
                }
                for row in sorted(timeline, key=lambda r: (r["start_h"], r["job_id"]))
            ],
            "stats": pool.stats(),
        }
    return {
        "config": {"travel_h": 0.5, "n_crews": 1},
        "jobs": jobs,
        "results": results,
    }
