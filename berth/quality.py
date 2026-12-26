"""Whether answers are still right after a move.

Cost and latency can both improve while the answers get worse: a lower
precision, a different kernel path, a serving stack with another default. The
service-level check cannot see any of that, because a wrong answer delivered
on time is on time.

Two questions, asked at different moments with different data.

**Before the move**, both placements answer the same examples and the results
are compared pair by pair. This is what `may_execute` requires.

**After the move**, live requests on the held-back leg and the moved leg are
graded. The two legs answer different requests, so they are compared as two
separate rates. This is what `should_roll_back` reads.

**The customer grades. We count.** Input is an identifier and whether the
answer passed, never a prompt or an answer. What counts as right is theirs.

**The burden of proof sits on the move.** "No difference was found" and
"there is no difference beyond the limit" are different claims, and a small
sample supports only the first. So a comparison has three verdicts rather
than two, and too little evidence is never read as good news.

**A check that approves everything would pass every move.** So the evidence
also records how the check did on answers already known to be wrong, and a
check that has not been tried on enough of them proves nothing.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from .holdout import wilson_interval

Z95 = 1.6448536269514722     # one-sided 95 percent, as registered for B14
# While a trial is open its answers are looked at again and again, and at 95
# percent each look is another chance to undo a good move. In simulation,
# thirty daily looks at an unchanged model undid it 21 percent of the time at
# 50 answers a side a day. At this level it is 3
# percent, and a real 5 point fall is still caught, in 8 days at the median.
Z_OPEN = 2.807


class QualityError(ValueError):
    """The results cannot be compared as supplied."""


class Verdict(StrEnum):
    HOLDS = "holds"          # shown to be within the declared limit
    WORSE = "worse"          # shown to be worse, by more than the limit
    UNPROVEN = "unproven"    # neither, which is not permission


@dataclass(frozen=True)
class QualityRule:
    """What the customer will accept. Declared before anything is compared."""

    # Largest acceptable fall in the share of right answers. Absolute, so 0.02
    # is 97 percent falling to 95.
    max_drop: float = 0.02
    # Largest share of wrong answers the check itself may let through, at the
    # upper end of what its record supports. At 0.10 a check needs to catch 25
    # of 25 known-wrong answers. A convention, not a measured threshold.
    max_missed: float = 0.10
    # Evidence describes the model and stack it was collected on.
    max_age_days: int = 30

    def __post_init__(self):
        if not 0.0 < self.max_drop < 1.0:
            raise QualityError(
                f"max_drop must be between 0 and 1, got {self.max_drop}. A "
                f"limit of zero cannot be shown to hold with any sample.")
        if not 0.0 < self.max_missed < 1.0:
            raise QualityError("max_missed must be between 0 and 1")
        if self.max_age_days <= 0:
            raise QualityError("max_age_days must be positive")


@dataclass(frozen=True)
class QualityEvidence:
    """Counts only. The verdict is computed from them each time it is needed,
    so a stored file cannot carry a conclusion its own numbers do not
    support."""

    workload_class: str
    model_id: str                 # a grade says nothing about another model
    from_placement: str
    to_placement: str
    at_utc: str
    paired: bool
    from_right: int
    from_total: int
    to_right: int
    to_total: int
    only_from_right: int = 0      # paired: right before, wrong after
    only_to_right: int = 0        # paired: the reverse
    known_wrong: int = 0          # wrong answers the check was tried on
    missed: int = 0               # and how many of those it passed

    def __post_init__(self):
        for right, total in ((self.from_right, self.from_total),
                             (self.to_right, self.to_total),
                             (self.missed, self.known_wrong)):
            if not 0 <= right <= total:
                raise QualityError(f"{right} of {total} is not a count")
        if self.from_placement == self.to_placement:
            raise QualityError(f"both sides are {self.to_placement!r}, so "
                               f"this is not about a move")
        try:
            aware = _utc(self.at_utc).tzinfo is not None
        except ValueError:
            aware = False
        if not aware:
            raise QualityError(f"at_utc {self.at_utc!r} is not a time with a zone")
        if min(self.from_total, self.to_total) < 1:
            raise QualityError("no graded answers on one side")
        if self.paired:
            if self.from_total != self.to_total:
                raise QualityError("a paired comparison needs the same "
                                   "examples on both sides")
            if (min(self.only_from_right, self.only_to_right) < 0
                    or self.only_from_right > self.from_right
                    or self.only_to_right > self.to_right
                    or self.only_from_right - self.only_to_right
                    != self.from_right - self.to_right):
                raise QualityError("the paired counts do not add up")

    @property
    def drop(self) -> float:
        """Observed fall in the share of right answers. Negative is better."""
        return self.from_right / self.from_total - self.to_right / self.to_total

    def verdict(self, rule: QualityRule, now: datetime | None = None, *,
                open_trial: bool = False) -> tuple[Verdict, str]:
        """`open_trial` means this will be looked at again, so calling the
        answers worse takes stronger evidence."""
        now = now or datetime.now(UTC)
        seen = (f"{self.from_right / self.from_total:.1%} right on "
                f"{self.from_placement} ({self.from_total:,} graded), "
                f"{self.to_right / self.to_total:.1%} on {self.to_placement} "
                f"({self.to_total:,} graded)")

        # Worse is reported even from old evidence or an untested check. A
        # problem found with a poor instrument is still worth stopping for.
        if (self.drop > rule.max_drop
                and self._shown_worse(Z_OPEN if open_trial else Z95)):
            return Verdict.WORSE, (f"{seen}. The fall of {self.drop:.1%} is "
                                   f"larger than the {rule.max_drop:.1%} "
                                   f"allowed and larger than chance")

        age = (now - _utc(self.at_utc)).total_seconds() / 86400
        if not -1 <= age <= rule.max_age_days:
            return Verdict.UNPROVEN, (
                f"the quality evidence is dated {self.at_utc[:10]} and the "
                f"limit is {rule.max_age_days} days old")

        ceiling = wilson_interval(self.missed, self.known_wrong, Z95)[1]
        if ceiling > rule.max_missed:
            return Verdict.UNPROVEN, (
                f"the check was tried on {self.known_wrong} known-wrong "
                f"answers and passed {self.missed}, so it could be missing "
                f"{ceiling:.0%} of them. The limit is {rule.max_missed:.0%}")

        if self._shown_within(rule.max_drop):
            return Verdict.HOLDS, (f"{seen}. Any fall is smaller than the "
                                   f"{rule.max_drop:.1%} allowed")
        return Verdict.UNPROVEN, (f"{seen}. Too few graded answers to show the "
                                  f"fall is under {rule.max_drop:.1%}")

    # -- the two statistics -------------------------------------------------

    def _shown_within(self, margin: float) -> bool:
        if self.paired:
            return _tango_z(self.only_from_right, self.only_to_right,
                            self.from_total, margin) <= -Z95
        return self._live_bounds()[1] < margin

    def _shown_worse(self, z: float) -> bool:
        if self.paired:
            # Score test at no difference: the usual McNemar statistic.
            b, c = self.only_from_right, self.only_to_right
            return b + c > 0 and (b - c) / math.sqrt(b + c) > z
        return self._live_bounds(z)[0] > 0

    def _live_bounds(self, z: float = Z95) -> tuple[float, float]:
        """Newcombe's interval for a difference between two separate rates,
        built from each leg's Wilson interval so it stays honest near 0 and 1."""
        p1, p2 = self.from_right / self.from_total, self.to_right / self.to_total
        lo1, hi1 = wilson_interval(self.from_right, self.from_total, z)
        lo2, hi2 = wilson_interval(self.to_right, self.to_total, z)
        d = p1 - p2
        return (d - math.hypot(p1 - lo1, hi2 - p2),
                d + math.hypot(hi1 - p1, p2 - lo2))


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _tango_z(b: int, c: int, n: int, margin: float) -> float:
    """Tango's score statistic for paired answers, at a true drop of `margin`.

    Not the Wald form B14 registers. Wald's variance is zero when no pair
    disagrees, so three identical examples would pass. B14 is safe because it
    fixes the sample at 2,000. Here the customer picks the sample, so the
    variance is evaluated at the limit being tested instead.
    """
    qb = -b - c + (2 * n - b + c) * margin
    qc = -c * margin * (1 - margin)
    q = (math.sqrt(qb * qb - 8 * n * qc) - qb) / (4 * n)
    return (b - c - n * margin) / math.sqrt(n * (2 * q + margin * (1 - margin)))


# ------------------------------------------------------------ reading results

def read_results(path) -> dict[str, bool | None]:
    """JSON lines of {"id": ..., "ok": true | false | null}.

    Null means the check could not run. It is kept, because leaving it out
    would let a placement that crashes on hard examples look better on the
    ones that remain.
    """
    out: dict[str, bool | None] = {}
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            key, ok = str(row["id"]), row["ok"]
        except (ValueError, KeyError, TypeError) as e:
            raise QualityError(f"{path} line {n}: needs an id and ok") from e
        if ok is not None and not isinstance(ok, bool):
            raise QualityError(f"{path} line {n}: ok must be true, false or null")
        if key in out:
            raise QualityError(f"{path} line {n}: {key!r} appears twice")
        out[key] = ok
    if not out:
        raise QualityError(f"{path} holds no results")
    return out


def compare(before: dict, after: dict, *, workload_class: str, model_id: str,
            from_placement: str, to_placement: str, paired: bool,
            known_wrong: int = 0, missed: int = 0,
            at_utc: str = "") -> QualityEvidence:
    """Count two sets of results.

    A missing grade on the new placement counts as wrong and one on the old
    placement is left out. Both choices run against the move.
    """
    at = at_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if paired and set(before) != set(after):
        raise QualityError(
            f"{len(set(before) ^ set(after))} example(s) appear on one side "
            f"only. Both placements must answer the same examples")
    old = {k: v for k, v in before.items() if v is not None}
    new = {k: bool(v) for k, v in after.items() if not paired or k in old}
    b = c = 0
    if paired:
        b = sum(old[k] and not new[k] for k in old)
        c = sum(new[k] and not old[k] for k in old)
    return QualityEvidence(workload_class, model_id, from_placement, to_placement, at,
                           paired, sum(old.values()), len(old),
                           sum(new.values()), len(new), b, c,
                           known_wrong, missed)


def save(evidence: QualityEvidence, path):
    Path(path).write_text(json.dumps(asdict(evidence), indent=2) + "\n",
                          encoding="utf-8")


def load_dir(path) -> dict[tuple[str, str, str, str], QualityEvidence]:
    """Every evidence file in a directory, keyed by the move it is about."""
    out: dict = {}
    for f in sorted(Path(path).glob("*.json")):
        try:
            e = QualityEvidence(**json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, TypeError) as err:
            raise QualityError(f"{f}: {err}") from err
        key = (e.workload_class, e.model_id, e.from_placement, e.to_placement)
        if key not in out or _utc(e.at_utc) > _utc(out[key].at_utc):
            out[key] = e
    return out
