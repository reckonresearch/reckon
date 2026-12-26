"""Execution. pilot moves the workload, within bounds the customer declared.

A placement system that only proposes is a recommendation engine with extra
steps. If every change waits on someone noticing a pull request, the loop is
as slow as the human in it, and the whole argument for adaptive placement is
that the answer changes faster than anyone checks.

So pilot executes. The question was never whether, it was under what authority.

**Authority is declared once, in advance, in the customer's own repository.**
Not per change. They commit an autonomy policy to `.berth/classes.yaml`, and
that commit is the authorization: a change they reviewed, in their history,
signed by their credential. Terraform auto-apply, ArgoCD auto-sync and
Dependabot auto-merge all work this way, and they work because the human
decision moved from "approve this change" to "approve this class of change
under these conditions", which is the decision a human is actually good at.

**Four autonomy levels**, declared per class:

    propose    open a pull request and stop. The default.
    window     execute inside declared windows, propose outside them
    execute    execute whenever the hurdle is cleared
    frozen     do nothing, not even propose

**Eight guardrails, all of which can stop an execution:**

Blast radius, so a bad estimate cannot move a whole fleet in one pass.
Rate limit, so a class cannot oscillate.
Blackout windows, so nothing moves during a freeze.
A minimum margin above the hurdle, higher than the proposal threshold,
because the bar for acting unattended should be higher than for asking.
Measurement basis, so an unmeasured placement is never executed unattended
regardless of how good it looks.
Answer quality, so a cheaper placement that gives worse answers is not moved
to unattended. Missing evidence stops a move the same way bad evidence does.
Memory, so a move that was undone is not made again until a person decides.
And rollback, which is the one that matters most: a move that degrades the
service level, the cost or the answers is undone by `undo` without waiting for
a window or an approval, wherever the policy allowed the move itself.

**The kill switch is deleting a file.** Remove `.berth/classes.yaml` and
nothing runs. That is deliberate: an autonomy system whose off switch requires
contacting the vendor is not one anyone should install.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from .quality import QualityEvidence, QualityRule, Verdict


class Autonomy(StrEnum):
    """What pilot may do with a decision, declared per workload class."""

    FROZEN = "frozen"        # do nothing, not even propose
    PROPOSE = "propose"      # open a pull request and stop. The default.
    WINDOW = "window"        # execute inside declared windows only
    EXECUTE = "execute"      # execute whenever the hurdle is cleared


class Refused(RuntimeError):
    """An execution was blocked by a guardrail.

    Distinct from a failure. A refusal is the system working, and the reason
    is recorded and reported rather than swallowed, because a guardrail that
    fires silently is indistinguishable from one that never fires.
    """


@dataclass(frozen=True)
class AutonomyPolicy:
    """The bounds, declared in the customer's repository.

    Every default here is the conservative one. A policy that has not been
    thought about should behave like a policy that says propose and nothing
    else, because the failure mode of a permissive default is a workload
    moving at three in the morning on a four percent estimate.
    """

    level: Autonomy = Autonomy.PROPOSE

    # Executions permitted per pass across all classes. One bad corpus update
    # should not be able to move a fleet.
    max_moves_per_pass: int = 1

    # Minimum hours between executions for one class. Without this, two
    # placements a few percent apart trade the lead every time a rate card
    # moves, and each swap costs real money.
    min_hours_between_moves: int = 168

    # The margin required to act unattended, on top of the confidence band and
    # the switching cost. Higher than the proposal threshold on purpose: the
    # bar for moving production without being asked should exceed the bar for
    # asking.
    min_margin_to_execute: float = 0.25

    # Whether an unmeasured placement may be executed. Off by default. A
    # spec-sheet prior has been observed above 40 percent error, and moving
    # production onto one unattended is the single worst thing this system
    # could do.
    allow_unmeasured: bool = False

    # What counts as the answers still being right, and whether a move may go
    # ahead without that being shown. On by default, for the same reason an
    # unmeasured placement is refused: cost and latency cannot see it.
    quality: QualityRule = QualityRule()
    allow_unchecked_quality: bool = False

    # Hours of the week when execution is permitted, as (weekday, start, end)
    # with Monday as 0. Empty means any time, which is only reachable at level
    # EXECUTE.
    windows: tuple[tuple[int, int, int], ...] = ()

    # Dates when nothing moves. A freeze is a real thing in most
    # organisations and a placement system that ignores it gets uninstalled.
    blackout_dates: tuple[str, ...] = ()

    # Consecutive periods of degraded service level that trigger a revert.
    rollback_after_breaches: int = 1


@dataclass
class ExecutionRecord:
    """One execution, or one refusal, with the reason either way."""

    workload_class: str
    from_placement: str
    to_placement: str
    at_utc: str
    executed: bool
    reason: str
    pull_request: str | None = None
    expected_cost: float = 0.0       # per Mtok, what the move was meant to cost
    rolled_back: bool = False
    rollback_reason: str = ""
    undo_number: int = 0             # the pull request that puts it back
    undo_url: str = ""


@dataclass
class ExecutionState:
    """What pilot has executed, so rate limits and rollback can be enforced."""

    records: list[ExecutionRecord] = field(default_factory=list)

    def last_move(self, workload_class: str) -> ExecutionRecord | None:
        moves = [r for r in self.records
                 if r.workload_class == workload_class and r.executed]
        return moves[-1] if moves else None

    def undone(self, workload_class: str, to_placement: str):
        """The record of this same move having been undone, if there is one."""
        for r in reversed(self.records):
            if (r.workload_class == workload_class
                    and r.to_placement == to_placement and r.executed):
                return r if r.rolled_back else None
        return None

    def to_json(self) -> list[dict]:
        return [asdict(r) for r in self.records]

    @classmethod
    def from_json(cls, rows) -> ExecutionState:
        return cls([ExecutionRecord(**r) for r in rows])

    def moves_this_pass(self, since: datetime) -> int:
        return sum(1 for r in self.records
                   if r.executed
                   and datetime.fromisoformat(r.at_utc.replace("Z", "+00:00")) >= since)


# ------------------------------------------------------------------ the gate

def may_execute(decision, policy: AutonomyPolicy, state: ExecutionState,
                workload_class: str, *, now: datetime | None = None,
                moves_already: int = 0,
                model_id: str = "") -> tuple[bool, str]:
    """Whether this decision may be executed unattended.

    Returns (permitted, reason). The reason is recorded either way. Every
    check below can only ever say no: there is no path where a guardrail
    permits something the level did not already allow.
    """
    now = now or datetime.now(UTC)

    if policy.level == Autonomy.FROZEN:
        return False, "class is frozen, nothing is proposed or executed"
    if policy.level == Autonomy.PROPOSE:
        return False, "autonomy is propose, so this opens a pull request"

    if not decision.clears_band:
        return False, ("the margin does not clear the confidence band plus the "
                       "cost of moving, so there is nothing to execute")

    if decision.margin < policy.min_margin_to_execute:
        return False, (f"margin {decision.margin:.1%} is below the "
                       f"{policy.min_margin_to_execute:.0%} required to act "
                       f"unattended. It clears the bar for proposing and not "
                       f"the bar for moving production without being asked")

    if not decision.rests_on_measurement and not policy.allow_unmeasured:
        return False, ("the recommended placement has never been measured for "
                       "this model. A spec-sheet prior has been observed above "
                       "40 percent error, so it is proposed rather than "
                       "executed")

    if not policy.allow_unchecked_quality:
        q = decision.quality
        if q is None:
            return False, ("nothing shows the answers are still right on the "
                           "recommended placement, so it is proposed rather "
                           "than executed")
        if ((q.workload_class, q.from_placement, q.to_placement)
                != (workload_class, decision.incumbent, decision.recommended)):
            return False, ("the quality evidence is about a different move")
        if model_id and q.model_id != model_id:
            return False, (f"the quality evidence is for {q.model_id}, and "
                           f"this class runs {model_id}")
        verdict, why = q.verdict(policy.quality, now)
        if verdict != Verdict.HOLDS:
            return False, f"answer quality is {verdict.value}: {why}"

    undone = state.undone(workload_class, decision.recommended)
    if undone:
        return False, (f"this move was made and undone on "
                       f"{undone.at_utc[:10]}: {undone.rollback_reason}. "
                       f"Making it again is a person's decision")

    today = now.strftime("%Y-%m-%d")
    if today in policy.blackout_dates:
        return False, f"{today} is a declared blackout date"

    if policy.level == Autonomy.WINDOW:
        if not policy.windows:
            return False, ("autonomy is window and no windows are declared, "
                           "which permits nothing. This is a configuration "
                           "error rather than a refusal")
        if not _in_window(now, policy.windows):
            return False, (f"{now.strftime('%a %H:%M')} UTC is outside the "
                           f"declared execution windows, so this is proposed "
                           f"instead")

    last = state.last_move(workload_class)
    if last:
        hours = (now - datetime.fromisoformat(
            last.at_utc.replace("Z", "+00:00"))).total_seconds() / 3600
        if hours < policy.min_hours_between_moves:
            return False, (f"this class moved {hours:.0f} hours ago and the "
                           f"rate limit is {policy.min_hours_between_moves}. "
                           f"A placement that moves twice in a week is "
                           f"oscillating, not adapting")

    if moves_already >= policy.max_moves_per_pass:
        return False, (f"{moves_already} execution(s) already this pass, and "
                       f"the blast radius is {policy.max_moves_per_pass}. One "
                       f"bad estimate must not move a fleet")

    return True, (f"{decision.margin:.1%} margin, measured, inside policy, "
                  f"executing")


def _in_window(now: datetime, windows) -> bool:
    """Whether the moment falls inside a declared window.

    Windows are (weekday, start_hour, end_hour) with Monday as 0 and hours in
    UTC. A window that wraps midnight is expressed as two windows, because a
    single range that silently spans days is the kind of thing that executes
    on the wrong Tuesday.
    """
    wd, hour = now.weekday(), now.hour
    return any(d == wd and s <= hour < e for d, s, e in windows)


# --------------------------------------------------------------- the rollback

def should_roll_back(policy: AutonomyPolicy, breaches: int,
                     observed_cost: float, expected_cost: float,
                     tolerance: float = 0.15,
                     quality: QualityEvidence | None = None,
                     closing: bool = False,
                     now: datetime | None = None) -> tuple[bool, str]:
    """Whether an executed move must be reverted.

    Three triggers, and the first outranks everything. A move that breaches the
    service level reverts regardless of what it saved, because a placement
    that misses the bound is not a cheap placement, it is not a placement.

    The second is the answers. Worse answers revert at once. When the trial
    period is closing, answers not shown to hold revert too, because the burden
    of proof sits on the move and an open question is not a pass.

    The third is a cost estimate that did not survive contact. If the
    observed cost exceeds the estimate by more than the tolerance, the model
    was wrong about this cell and acting on it further would compound the
    error.
    """
    if breaches >= policy.rollback_after_breaches:
        return True, (f"the service level was breached in {breaches} "
                      f"consecutive period(s). A placement that misses its "
                      f"bound reverts regardless of what it saved")

    if quality is not None or (closing and not policy.allow_unchecked_quality):
        verdict, why = (quality.verdict(policy.quality, now, open_trial=not closing)
                        if quality else
                        (Verdict.UNPROVEN, "no live answers were graded"))
        if verdict == Verdict.WORSE:
            return True, f"the answers got worse. {why}"
        if closing and verdict != Verdict.HOLDS:
            return True, (f"the trial ended without showing the answers hold. "
                          f"{why}")

    if expected_cost > 0 and observed_cost > expected_cost * (1 + tolerance):
        over = observed_cost / expected_cost - 1
        return True, (f"observed cost is {over:.0%} above the estimate that "
                      f"justified the move. The model was wrong about this "
                      f"cell, so the move reverts and the cell is flagged for "
                      f"measurement")

    return False, ""


# ------------------------------------------------------------------ executing

def execute(client, repo, proposal, policy: AutonomyPolicy,
            state: ExecutionState, *, open_proposal_fn, now=None):
    """Open the pull request and merge it, under a declared policy.

    The change still lands as a commit in the customer's history with a diff
    and the evidence attached. The difference between propose and execute is
    who presses merge, not whether there is a record: an executed change is as
    auditable and as revertible as a merged one, because it is a merged one.

    The authorization is the autonomy policy in their repository, committed by
    them. pilot never has standing permission to write to a default branch; it
    has permission to merge a pull request it opened, for a class whose policy
    allows it, when every guardrail passes.
    """
    now = now or datetime.now(UTC)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    cls = proposal.watched.workload_class
    d = proposal.decision

    result = open_proposal_fn(client, repo, proposal)
    pr = result.get("html_url") or str(result.get("number", ""))

    permitted, reason = may_execute(
        d, policy, state, cls, now=now,
        moves_already=state.moves_this_pass(now - timedelta(hours=1)),
        model_id=proposal.watched.model_id)

    if not permitted:
        rec = ExecutionRecord(cls, d.incumbent, d.recommended, stamp,
                              False, reason, pr, d.recommended_cost)
        state.records.append(rec)
        return rec

    client.merge_proposal(repo, result, policy_reason=reason)
    rec = ExecutionRecord(cls, d.incumbent, d.recommended, stamp,
                          True, reason, pr, d.recommended_cost)
    state.records.append(rec)
    return rec


def undo(client, repo, watched, policy: AutonomyPolicy,
         state: ExecutionState, reason: str, *, open_proposal_fn, now=None):
    """Put the last executed move back, through the same reviewable path.

    Merged where the policy allowed the move: whoever let pilot move a class
    unattended also let it move the class back, and a guardrail that delayed
    the way out would keep production on the placement that failed. So
    windows, blackout dates and the rate limit do not apply here.

    Where the policy no longer allows moves, the pull request is opened and a
    person merges it. The move is marked undone only once it is.

    Safe to call again. An undo that could not be merged, because a check was
    pending or a person has not got to it, is picked up where it stopped
    instead of opening a second pull request.
    """
    from .agent import Decision, Proposal, Trigger, default_diff

    now = now or datetime.now(UTC)
    rec = state.last_move(watched.workload_class)
    if rec is None or rec.rolled_back:
        raise Refused(f"{watched.workload_class} has no move to undo")
    if policy.level == Autonomy.FROZEN:
        raise Refused(f"{watched.workload_class} is frozen, so nothing is "
                      f"opened. The reason to undo it was: {reason}")
    if not reason:
        raise Refused("an undo needs a reason, because it blocks the same "
                      "move from being made again")

    if rec.undo_number:
        found = client.pr_state(repo, rec.undo_number)
        if found == "closed":
            raise Refused(f"a person closed {rec.undo_url} without merging it, "
                          f"so the move stays until they decide otherwise")
        if found == "open" and policy.level != Autonomy.PROPOSE:
            client.merge_proposal(repo, {"number": rec.undo_number,
                                         "title": f"undo {rec.workload_class}"},
                                  policy_reason=f"Undo. {reason}")
            found = "merged"
        if found == "merged":
            rec.rolled_back, rec.rollback_reason = True, reason
        return rec.rolled_back, rec.undo_url

    # Costs are not restated: this is not a claim that the old place is cheaper.
    back = Decision(recommended=rec.from_placement, incumbent=rec.to_placement,
                    recommended_cost=0.0, incumbent_cost=0.0,
                    confidence_band=0.0, measured_cells=0, prior_cells=0,
                    feasible=True)
    result = open_proposal_fn(client, repo, Proposal(
        watched=watched, trigger=Trigger.ROLLBACK, decision=back,
        config_diff=default_diff(watched, back),
        title=(f"placement: undo {watched.workload_class}, back to "
               f"{rec.from_placement} from {rec.to_placement}"),
        body=(f"This puts back the move made on {rec.at_utc[:10]}.\n\n"
              f"**Why:** {reason}.\n\nThe move was: {rec.pull_request}")),
        branch_prefix=f"berth/undo-{now.strftime('%Y%m%d%H%M%S')}")
    pr = result.get("html_url") or str(result.get("number", ""))
    # Remembered before the merge is tried, because the merge can be refused.
    rec.undo_number, rec.undo_url = int(result.get("number") or 0), pr
    if policy.level == Autonomy.PROPOSE:
        return False, pr
    client.merge_proposal(repo, result, policy_reason=f"Undo. {reason}")
    rec.rolled_back, rec.rollback_reason = True, reason
    return True, pr
