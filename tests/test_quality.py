"""Answer quality: the comparison, the gate, and the way back.

Both directions are tested throughout: that a bad move is stopped, and that a
good one is let through.
"""

import base64
import json
import random
from datetime import UTC, datetime, timedelta

import pytest

from berth import cli
from berth.agent import Decision, Trigger, WatchedClass, build_proposal
from berth.declaration import DeclarationError, parse
from berth.execute import (
    Autonomy,
    AutonomyPolicy,
    ExecutionRecord,
    ExecutionState,
    Refused,
    execute,
    may_execute,
    should_roll_back,
    undo,
)
from berth.github import GitHubClient, GitHubError, RepoTarget, open_proposal
from berth.quality import (
    QualityError,
    QualityEvidence,
    QualityRule,
    Verdict,
    compare,
    load_dir,
    read_results,
    save,
)

NOW = datetime(2026, 8, 12, 14, 0, tzinfo=UTC)
AT = "2026-08-10T00:00:00Z"
RULE = QualityRule()


def paired(n=1000, right=950, lost=10, gained=10, known=40, missed=0, **kw):
    base = dict(workload_class="v", model_id="x/y", from_placement="a", to_placement="b", at_utc=AT)
    return QualityEvidence(**{**base, **kw}, paired=True, from_right=right,
                           from_total=n, to_right=right - lost + gained,
                           to_total=n, only_from_right=lost,
                           only_to_right=gained, known_wrong=known, missed=missed)


def live(r1, n1, r2, n2, known=40, missed=0):
    return QualityEvidence("v", "x/y", "a", "b", AT, False, r1, n1, r2, n2, 0, 0, known, missed)


# ---------------------------------------------------------- the verdicts

def test_answers_that_hold_are_said_to_hold():
    assert paired().verdict(RULE, NOW)[0] == Verdict.HOLDS
    assert live(1900, 2000, 1900, 2000).verdict(RULE, NOW)[0] == Verdict.HOLDS


def test_answers_that_got_worse_are_said_to_be_worse():
    assert paired(lost=60, gained=5).verdict(RULE, NOW)[0] == Verdict.WORSE
    assert live(1900, 2000, 1780, 2000).verdict(RULE, NOW)[0] == Verdict.WORSE


def test_a_few_identical_answers_prove_nothing():
    """A Wald interval has zero width here and would pass three examples."""
    assert paired(n=3, right=3, lost=0, gained=0).verdict(RULE, NOW)[0] == Verdict.UNPROVEN
    assert paired(n=500, right=475, lost=0, gained=0).verdict(RULE, NOW)[0] == Verdict.HOLDS


def test_a_real_fall_inside_the_limit_is_accepted():
    """The limit is the customer's. A fall they said was fine is not worse,
    however certain we are that it happened."""
    e = paired(n=20_000, right=19_000, lost=300, gained=100)
    assert e.verdict(RULE, NOW)[0] == Verdict.HOLDS


def test_a_check_that_was_never_tested_cannot_prove_quality():
    assert paired(known=0).verdict(RULE, NOW)[0] == Verdict.UNPROVEN
    assert paired(known=100, missed=20).verdict(RULE, NOW)[0] == Verdict.UNPROVEN
    assert paired(known=25, missed=0).verdict(RULE, NOW)[0] == Verdict.HOLDS


def test_a_poor_check_can_still_raise_the_alarm():
    assert paired(lost=60, gained=5, known=0).verdict(RULE, NOW)[0] == Verdict.WORSE


def test_old_or_future_evidence_is_not_proof():
    assert paired().verdict(RULE, NOW + timedelta(days=60))[0] == Verdict.UNPROVEN
    assert paired(at_utc="2027-08-10T00:00:00Z").verdict(RULE, NOW)[0] == Verdict.UNPROVEN


@pytest.mark.parametrize("n,flip", [(300, 0.04), (1000, 0.06)])
def test_a_move_at_the_limit_rarely_passes(n, flip):
    """Blind: draws from a known 2 point fall. At most about 1 in 20 may pass."""
    r, passed = random.Random(7), 0
    up, down = (flip + 0.02) / 2, (flip - 0.02) / 2
    for _ in range(1000):
        u = [r.random() for _ in range(n)]
        lost = sum(x < up for x in u)
        gained = sum(up <= x < up + down for x in u)
        passed += paired(n=n, right=int(.95 * n), lost=lost,
                         gained=gained).verdict(RULE, NOW)[0] == Verdict.HOLDS
    assert passed <= 75


def test_an_unchanged_model_usually_passes_with_enough_examples():
    r, passed = random.Random(8), 0
    for _ in range(300):
        u = [r.random() for _ in range(1500)]
        passed += paired(n=1500, right=1425, lost=sum(x < .025 for x in u),
                         gained=sum(.025 <= x < .05 for x in u)
                         ).verdict(RULE, NOW)[0] == Verdict.HOLDS
    assert passed >= 270


# ------------------------------------------------------- counting results

KW = dict(workload_class="v", model_id="x/y", from_placement="a", to_placement="b")


def test_a_missing_grade_counts_against_the_move():
    old = {"1": True, "2": True, "3": None}
    e = compare(old, {"1": True, "2": None, "3": True}, paired=True, **KW)
    assert (e.from_right, e.from_total, e.to_right, e.only_from_right) == (2, 2, 1, 1)
    e = compare(old, {"8": None, "9": True}, paired=False, **KW)
    assert (e.from_total, e.to_right, e.to_total) == (2, 1, 2)


def test_different_examples_are_not_paired():
    with pytest.raises(QualityError, match="same examples"):
        compare({"1": True}, {"2": True}, paired=True, **KW)


@pytest.mark.parametrize("text", ["", '{"id": 1}', '{"id": 1, "ok": "yes"}',
                                  '{"id": 1, "ok": 1}', "nonsense",
                                  '{"id": 1, "ok": true}\n{"id": "1", "ok": true}'])
def test_unreadable_results_are_refused(tmp_path, text):
    f = tmp_path / "r.jsonl"
    f.write_text(text)
    with pytest.raises(QualityError):
        read_results(f)


def test_edited_counts_that_do_not_add_up_are_refused(tmp_path):
    save(paired(), tmp_path / "v.json")
    assert load_dir(tmp_path)[("v", "x/y", "a", "b")] == paired()
    d = json.loads((tmp_path / "v.json").read_text())
    d["to_right"] = 999
    (tmp_path / "v.json").write_text(json.dumps(d))
    with pytest.raises(QualityError, match="add up"):
        load_dir(tmp_path)


# ---------------------------------------------------------------- the gate

def decision(quality=None, **kw):
    return Decision(**{**dict(recommended="b", incumbent="a", recommended_cost=.6,
                              incumbent_cost=1.0, confidence_band=.1, measured_cells=2,
                              prior_cells=0, feasible=True, quality=quality), **kw})


RUN = AutonomyPolicy(level=Autonomy.EXECUTE)


@pytest.mark.parametrize("q,word", [
    (None, "nothing shows"), (paired(n=20, right=19, lost=0, gained=0), "unproven"),
    (paired(lost=60, gained=5), "worse"), (paired(to_placement="c"), "different move")])
def test_no_unattended_move_without_proof(q, word):
    ok, why = may_execute(decision(q), RUN, ExecutionState(), "v", now=NOW)
    assert not ok and word in why


def test_a_proven_move_goes_ahead():
    assert may_execute(decision(paired()), RUN, ExecutionState(), "v", now=NOW)[0]


def test_the_quality_check_can_be_waived_only_by_declaration():
    p = AutonomyPolicy(level=Autonomy.EXECUTE, allow_unchecked_quality=True)
    assert may_execute(decision(), p, ExecutionState(), "v", now=NOW)[0]


def _raw(**auto):
    return {"version": 1, "repo": {"allowed_paths": ["d.yaml"]}, "classes": [dict(
        name="v", model_id="x/y", model="llama3-8b", running_on="a", config_path="d.yaml",
        slo={"bound_ms": 800}, workload=dict(concurrency=8, prompt_tokens=512, output_tokens=128),
        autonomy={"level": "execute", **auto})]}


def test_the_limits_are_read_from_the_declaration():
    p = parse(_raw(quality_max_drop=0.01)).autonomy["v"]
    assert p.quality.max_drop == 0.01 and not p.allow_unchecked_quality
    waived = parse(_raw(allow_unchecked_quality=True, reason="r")).autonomy["v"]
    assert waived.allow_unchecked_quality
    for bad in (dict(allow_unchecked_quality=True), dict(quality_max_drop=0),
                dict(quality_max_drop="two")):
        with pytest.raises(DeclarationError):
            parse(_raw(**bad))


def test_the_proposal_says_whether_answers_were_checked():
    w = WatchedClass("v", "x/y", "m", "a", "", "p99_ttft_ms", 800, 8, 512, 128, "d.yaml", "o/r")
    for q, word in ((None, "not checked"), (paired(), "950 of 1,000")):
        body = build_proposal(w, Trigger.PRICE_CHANGE, decision(q), config_diff="",
                              traces_url="").body
        assert word in body


# ------------------------------------------------------------- the way back

def back(**kw):
    return should_roll_back(RUN, 0, 1.0, 1.0, now=NOW, **kw)


def test_worse_answers_revert_even_when_cost_and_latency_are_fine():
    ok, why = back(quality=live(1900, 2000, 1780, 2000))
    assert ok and "worse" in why


def test_an_open_question_waits_until_the_trial_closes():
    q = live(95, 100, 95, 100)
    assert not back(quality=q)[0]
    assert back(quality=q, closing=True)[0]
    assert back(closing=True)[0], "closing with nothing graded is not a pass"


def test_a_move_that_held_stays():
    assert not back(quality=live(1900, 2000, 1900, 2000), closing=True)[0]


class FakeGitHub:
    """One repository in memory. Merging applies the branch to main."""

    def __init__(self, text):
        self.main, self.branches, self.merged = text, {}, []
        self.opened, self.state, self.block = 0, {}, False

    def __call__(self, method, url, token, body=None):
        if "/git/ref/" in url:
            return {"object": {"sha": "s"}}
        if "/pulls/" in url and method == "GET":
            s = self.state[int(url.rsplit("/", 1)[1])]
            return {"state": "open" if s == "open" else "closed", "merged": s == "merged"}
        if method == "GET":
            return {"content": base64.b64encode(self.main.encode()).decode(), "sha": "f"}
        if url.endswith("/git/refs"):
            assert body["ref"] not in self.branches, "that branch already exists"
            self.branches[body["ref"]] = None
            return {}
        if "/contents/" in url:
            text = base64.b64decode(body["content"]).decode()
            self.branches["refs/heads/" + body["branch"]] = text
            return {}
        if url.endswith("/pulls"):
            self.last = body["head"]
            self.opened += 1
            self.state[self.opened] = "open"
            return {"number": self.opened, "html_url": f"pr/{self.opened}", "title": body["title"]}
        if self.block:
            raise GitHubError("405: required checks have not passed")
        self.main = self.branches["refs/heads/" + self.last]
        self.merged.append(body["commit_message"])
        return {}


W = WatchedClass("v", "x/y", "m", "a", "", "p99_ttft_ms", 800, 8, 512, 128, "d.yaml", "o/r")
REPO = RepoTarget("o", "r", allowed_paths=("d.yaml",))


def _moved():
    gh = FakeGitHub("  accelerator: a\n")
    client, state = GitHubClient("t", request=gh), ExecutionState()
    p = build_proposal(W, Trigger.PRICE_CHANGE, decision(paired()), config_diff="", traces_url="")
    rec = execute(client, REPO, p, RUN, state, open_proposal_fn=open_proposal, now=NOW)
    assert rec.executed and "accelerator: b" in gh.main
    return gh, client, state


def test_a_move_is_undone_and_not_made_again():
    gh, client, state = _moved()
    frozen_day = AutonomyPolicy(level=Autonomy.EXECUTE,
                                blackout_dates=((NOW + timedelta(hours=1)).strftime("%Y-%m-%d"),))
    merged, _ = undo(client, REPO, W, frozen_day, state, "the answers got worse",
                     open_proposal_fn=open_proposal, now=NOW + timedelta(hours=1))
    assert merged and gh.main == "  accelerator: a\n"
    assert "answers got worse" in gh.merged[-1]
    ok, why = may_execute(decision(paired()), RUN, state, "v", now=NOW + timedelta(days=9))
    assert not ok and "made and undone" in why
    with pytest.raises(Refused):
        undo(client, REPO, W, RUN, state, "again", open_proposal_fn=open_proposal)


def test_an_undo_waits_for_a_person_where_the_policy_says_ask():
    gh, client, state = _moved()
    merged, _ = undo(client, REPO, W, AutonomyPolicy(), state, "slow",
                     open_proposal_fn=open_proposal, now=NOW)
    assert not merged and "accelerator: b" in gh.main and not state.records[-1].rolled_back


def test_move_history_survives_between_runs():
    """The rate limit read a list that began empty on every run, so a weekly
    limit allowed a move per run."""
    _, _, state = _moved()
    again = ExecutionState.from_json(json.loads(json.dumps(state.to_json())))
    ok, why = may_execute(decision(paired(), recommended="c"),
                          AutonomyPolicy(level=Autonomy.EXECUTE, allow_unchecked_quality=True),
                          again, "v", now=NOW + timedelta(hours=5))
    assert not ok and "rate limit" in why


def _undo(client, state, policy=RUN, minutes=0):
    return undo(client, REPO, W, policy, state, "too slow", open_proposal_fn=open_proposal,
                now=NOW + timedelta(minutes=minutes))


def test_a_blocked_undo_is_picked_up_and_not_opened_twice():
    gh, client, state = _moved()
    gh.block, before = True, gh.opened
    for i in range(3):
        with pytest.raises(GitHubError):
            _undo(client, state, minutes=i)
        state = ExecutionState.from_json(json.loads(json.dumps(state.to_json())))
    gh.block = False
    assert _undo(client, state, minutes=9)[0]
    assert gh.opened == before + 1 and gh.main == "  accelerator: a\n"


def test_waiting_for_a_person_opens_one_request_and_notices_the_answer():
    gh, client, state = _moved()
    before = gh.opened
    assert [_undo(client, state, AutonomyPolicy(), i)[0] for i in range(3)] == [False] * 3
    assert gh.opened == before + 1
    gh.state[gh.opened] = "merged"
    assert _undo(client, state, AutonomyPolicy())[0] and state.records[-1].rolled_back


def test_an_undo_a_person_closed_is_not_forced_through():
    gh, client, state = _moved()
    _undo(client, state, AutonomyPolicy())
    gh.state[gh.opened] = "closed"
    with pytest.raises(Refused, match="person closed"):
        _undo(client, state)


def test_evidence_for_another_model_does_not_count():
    gh = FakeGitHub("  accelerator: a\n")
    p = build_proposal(W, Trigger.PRICE_CHANGE, decision(paired(model_id="x/old")),
                       config_diff="", traces_url="")
    rec = execute(GitHubClient("t", request=gh), REPO, p, RUN, ExecutionState(),
                  open_proposal_fn=open_proposal, now=NOW)
    assert not rec.executed and "x/old" in rec.reason


@pytest.mark.parametrize("bad", [dict(to_placement="a"), dict(at_utc="2026-08-10T00:00:00"),
                                 dict(at_utc="yesterday")])
def test_evidence_that_makes_no_sense_is_refused(bad):
    with pytest.raises(QualityError):
        paired(**bad)


def test_looking_every_day_does_not_undo_a_good_move():
    """At 95 percent a look, thirty looks undid an unchanged model 1 time in 5."""
    r, undone = random.Random(5), 0
    for _ in range(200):
        a = b = n = 0
        for _ in range(30):
            n += 50
            a += sum(r.random() < .95 for _ in range(50))
            b += sum(r.random() < .95 for _ in range(50))
            if back(quality=live(a, n, b, n))[0]:
                undone += 1
                break
    assert undone <= 12


# -------------------------------------------------------- from the terminal

def _files(tmp_path, lost=0, n=1000):
    import yaml
    c = tmp_path / "classes.yaml"
    c.write_text(yaml.safe_dump(_raw()))
    for name, bad in (("old", 0), ("new", lost)):
        (tmp_path / name).write_text("\n".join(
            json.dumps({"id": i, "ok": i >= bad}) for i in range(n)))
    return ["--classes", str(c), "--class", "v", "--old-results", str(tmp_path / "old"),
            "--new-results", str(tmp_path / "new"), "--known-wrong", "40"]


def _run(argv):
    a = cli.build_parser().parse_args(argv)
    return a.func(a)


@pytest.mark.needs_pyyaml
def test_before_writes_evidence_pilot_can_read(tmp_path, capsys):
    out = tmp_path / "q"
    out.mkdir()
    args = _files(tmp_path)
    assert _run(["quality", "before", *args, "--to", "b", "--out", str(out / "v.json")]) == 0
    assert "HOLDS" in capsys.readouterr().out
    assert ("v", "x/y", "a", "b") in load_dir(out)
    assert _run(["quality", "before", *_files(tmp_path, lost=80), "--to", "b"]) == 1


@pytest.mark.needs_pyyaml
def test_after_says_undo_and_touches_nothing_by_default(tmp_path, capsys):
    st = tmp_path / "state.json"
    rec = ExecutionRecord("v", "a", "b", "2026-08-12T14:00:00Z", True, "r", "pr", .6)
    st.write_text(json.dumps({"moves": ExecutionState([rec]).to_json()}))
    assert _run(["quality", "after", *_files(tmp_path, lost=80), "--state", str(st)]) == 1
    said = capsys.readouterr().out
    assert "UNDO" in said and "Nothing was changed" in said
    assert _run(["quality", "after", *_files(tmp_path), "--state", str(st), "--closing"]) == 0
    assert "KEEP" in capsys.readouterr().out


@pytest.mark.needs_pyyaml
def test_live_moves_need_somewhere_to_remember_them(tmp_path):
    args = _files(tmp_path)
    with pytest.raises(SystemExit, match="--state"):
        _run(["pilot", *args[:2], "--live", "--repo", "o/r"])


@pytest.mark.needs_pyyaml
def test_a_slow_move_can_be_undone_with_no_graded_answers(tmp_path, capsys):
    """A latency breach is the emergency. Nobody has grades in hand for it."""
    st = tmp_path / "state.json"
    rec = ExecutionRecord("v", "a", "b", "2026-08-12T14:00:00Z", True, "r", "pr", .6)
    st.write_text(json.dumps({"moves": ExecutionState([rec]).to_json()}))
    args = ["quality", "after", *_files(tmp_path)[:4], "--state", str(st)]
    assert _run([*args, "--breaches", "9"]) == 1
    assert "UNDO: the service level" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="nothing to review"):
        _run(args)
