"""berth audit: the facts table, the validator, and the model call around them.

The claim under test is narrow. A note that passes the validator holds no
figure the extractor did not compute from a published record, and says what
the records do not show. Every test here runs with no network and without
the audit extra; the model is a stub.
"""

import ast
import builtins
import json
import re
import socket
import statistics
import subprocess
import sys
import types
from pathlib import Path

import pytest

from berth import audit
from berth import audit_writer as w
from berth.cli import main

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "measured" / "manifest.json"
CELLS = [Path(e["file"]).stem for e in json.loads(MANIFEST.read_text())]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test_audit must not touch the network")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(scope="module")
def tables():
    return {c: audit.extract(c) for c in CELLS}


def expected_display(ms):
    """The display rule, written independently of berth.audit.

    "%#.3g" keeps trailing zeros; the trailing point it leaves on a
    three-digit integer is dropped. Seconds from 1000 ms, judged after
    rounding.
    """
    def g(x):
        out = f"{x:#.3g}"
        assert "e" not in out, out
        return out.rstrip(".")
    if float(f"{ms:.3g}") >= 1000:
        return f"{g(ms / 1000)} s"
    return f"{g(ms)} ms"


def _facts(t):
    return {f["id"]: f for f in t["facts"]}


SUMMARY = ("summary_ttft_median_low", "summary_ttft_median_high",
           "summary_tpot_median_low", "summary_tpot_median_high")


def compliant_note(t, variant=0):
    """A reply that follows the instructions, as a well-behaved model would.

    It reads the cell rather than listing it: what was measured and on what,
    the range from the summary facts, the records behind each median and the
    widest spreads, what the records do not show, and where the note stops.
    It cites the required facts and the configurations they name, nothing
    else. Both variants cite the same facts in different words.
    """
    f = _facts(t)

    def c(i):
        return f"{f[i]['display']} [{i}]"

    tl, th, pl, ph = SUMMARY
    absent = [x["id"] for x in t["facts"] if x["kind"] == "absent"]
    lo, hi = audit.RECORDS_PER_CONFIG
    rpc = (c(lo) if hi not in t["required"]
           else f"{c(lo)} at {c(f[lo]['config'])} to {c(hi)} at {c(f[hi]['config'])}")
    st, sp = "spread_ttft_widest", "spread_tpot_widest"
    if variant == 0:
        shows = [
            f"The cell holds {c('record_count')} of {c('label_model')} on "
            f"{c('label_silicon')}, whose identity was {c('label_silicon_provenance')}.",
            "",
            f"Across configurations, each holding {rpc}, median time to first token "
            f"runs from {c(tl)} at "
            f"{c(f[tl]['config'])} to {c(th)} at {c(f[th]['config'])}. Median time per "
            f"output token runs from {c(pl)} at {c(f[pl]['config'])} to {c(ph)} at "
            f"{c(f[ph]['config'])}.",
            "",
            f"Repeated records differ by at most {c(st)} in time to first token, at "
            f"{c(f[st]['config'])}, and by at most {c(sp)} in time per output token, "
            f"at {c(f[sp]['config'])}.",
        ]
        stops = (f"It covers the file whose source hash was {c('label_raw_md5')} "
                 f"and no other run, silicon or serving setting.")
        unverified = "Time to first token seems to grow with prompt length here."
    else:
        shows = [
            f"Measured: {c('label_model')} on {c('label_silicon')} "
            f"({c('label_silicon_provenance')}), {c('record_count')}.",
            "",
            f"Median TTFT, over {rpc} per configuration, spans {c(tl)} "
            f"({c(f[tl]['config'])}) to {c(th)} "
            f"({c(f[th]['config'])}); median TPOT spans {c(pl)} ({c(f[pl]['config'])}) "
            f"to {c(ph)} ({c(f[ph]['config'])}).",
            "",
            f"The widest spread between repeated records is {c(st)} for TTFT "
            f"({c(f[st]['config'])}) and {c(sp)} for TPOT ({c(f[sp]['config'])}).",
        ]
        stops = f"Nothing beyond the run with hash {c('label_raw_md5')}."
        unverified = "Larger batches look slower per token."
    parts = [
        "## What the run shows", "", *shows, "",
        "## What the run does not show", "",
        " ".join(f"{f[i]['display'][0].upper()}{f[i]['display'][1:]} [{i}]."
                 for i in absent), "",
        "## Where this stops", "", stops, "",
        "## Unverified", "", unverified, "",
    ]
    return "\n".join(parts)


def stub(*replies):
    """A model stand-in that returns the given replies in order and records calls."""
    calls = []

    def call(system, user):
        calls.append((system, user))
        return replies[min(len(calls), len(replies)) - 1], "stub-model"
    call.calls = calls
    return call


def reasons(problems):
    return " | ".join(p.reason for p in problems)


# --------------------------------------------------------------------------
# Extractor
# --------------------------------------------------------------------------


@pytest.mark.parametrize("cell", CELLS)
def test_derived_medians_match_an_independent_recomputation(cell, tables):
    t = tables[cell]
    f = _facts(t)
    groups = {}
    for n, ln in enumerate((ROOT / t["file"]).read_text().splitlines(), start=1):
        r = json.loads(ln)
        groups.setdefault((r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"]),
                          []).append((n, r))
    assert groups
    for (b, p, o), rows in groups.items():
        for metric, key in (("ttft", "measured_ttft_ms"), ("tpot", "measured_tpot_ms")):
            fact = f[f"{metric}_median_b{b}_p{p}_o{o}"]
            m = statistics.median(r[key] for _, r in rows)
            assert fact["display"] == expected_display(m), (fact["id"], m)
            assert fact["unit"] == fact["display"].split(" ")[1]
            assert fact["lines"] == [n for n, _ in rows]
            assert fact["kind"] == "derived" and fact["provenance"] == "measured"


@pytest.mark.parametrize("cell", CELLS)
def test_facts_table_shape(cell, tables):
    t = tables[cell]
    keys = {"id", "kind", "display", "unit", "file", "lines", "provenance"}
    ids = [f["id"] for f in t["facts"]]
    assert len(ids) == len(set(ids))
    for f in t["facts"]:
        assert keys <= set(f), f["id"]
        assert f["kind"] in {"record", "derived", "label", "absent"}
        assert f["lines"] and all(isinstance(n, int) and n >= 1 for n in f["lines"])
    absent = {f["id"] for f in t["facts"] if f["kind"] == "absent"}
    assert {"absent_power", "absent_quality", "absent_per_request"} <= absent
    entry = next(e for e in json.loads(MANIFEST.read_text()) if Path(e["file"]).stem == cell)
    assert ("absent_device_identity" in absent) == (entry["silicon_provenance"] != "captured")
    for f in t["facts"]:
        if f["kind"] == "absent":
            assert not any(ch.isdigit() for ch in f["display"])
    assert set(t["required"]) == absent | set(SUMMARY) | {
        "spread_ttft_widest", "spread_tpot_widest", "records_per_config_min",
        "record_count", "label_silicon", "label_model", "label_silicon_provenance",
        "label_raw_md5"}
    assert _facts(t)["label_raw_md5"]["display"] == entry["raw_md5"]


def test_extractor_is_byte_identical_across_runs():
    for cell in CELLS:
        assert audit.dumps(audit.extract(cell)) == audit.dumps(audit.extract(cell))
    cmd = [sys.executable, "-m", "berth.cli", "audit", CELLS[0], "--facts-only"]
    a = subprocess.run(cmd, capture_output=True, cwd=ROOT, check=True).stdout
    b = subprocess.run(cmd, capture_output=True, cwd=ROOT, check=True).stdout
    assert a == b == audit.dumps(audit.extract(CELLS[0])).encode()


def test_a_cell_resolves_by_name_and_by_path():
    by_name = audit.extract("a100-80g_llama3-8b")
    by_path = audit.extract(str(ROOT / "data/measured/a100-80g_llama3-8b.jsonl"))
    assert audit.dumps(by_name) == audit.dumps(by_path)
    with pytest.raises(audit.AuditError):
        audit.extract("no-such-cell")


def test_sig3():
    assert audit.sig3(183.24458971619606) == "183"
    assert audit.sig3(3179.7700049355626) == "3180"
    assert audit.sig3(10.669611643735818) == "10.7"
    assert audit.sig3(9.996) == "10.0"
    assert audit.sig3(0.0123456) == "0.0123"


def test_display_rule():
    assert audit.fmt_ms(11000.4) == ("11.0 s", "s")
    assert audit.fmt_ms(1720.6) == ("1.72 s", "s")
    assert audit.fmt_ms(1000.0) == ("1.00 s", "s")
    assert audit.fmt_ms(999.6) == ("1.00 s", "s")   # rounds to 1000 ms, so seconds
    assert audit.fmt_ms(999.4) == ("999 ms", "ms")
    assert audit.fmt_ms(12.0) == ("12.0 ms", "ms")
    assert audit.fmt_ms(185.2) == ("185 ms", "ms")
    for v in (0.5, 7.0, 99.96, 101.0, 999.4, 999.6, 1000.0, 10949.9, 11000.4):
        assert audit.fmt_ms(v)[0] == expected_display(v), v


@pytest.mark.parametrize("cell", CELLS)
def test_every_timing_shows_three_figures(cell, tables):
    for f in tables[cell]["facts"]:
        if f["kind"] != "derived" or f["unit"] not in ("ms", "s"):
            continue
        number, unit = f["display"].split(" ")
        assert unit in ("ms", "s") and f["unit"] == unit
        assert len(number.replace(".", "").lstrip("0")) == 3, f["display"]
        assert unit == "s" or float(number) < 1000


@pytest.mark.parametrize("cell", CELLS)
def test_summary_facts_are_the_extremes_of_the_raw_medians(cell, tables):
    t = tables[cell]
    f = _facts(t)
    groups = {}
    for n, ln in enumerate((ROOT / t["file"]).read_text().splitlines(), start=1):
        r = json.loads(ln)
        groups.setdefault((r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"]),
                          []).append((n, r))
    for metric, key in (("ttft", "measured_ttft_ms"), ("tpot", "measured_tpot_ms")):
        meds = sorted((statistics.median(r[key] for _, r in rows), cfg, [n for n, _ in rows])
                      for cfg, rows in groups.items())
        for end, (value, (b, p, o), lines) in (("low", meds[0]), ("high", meds[-1])):
            fact = f[f"summary_{metric}_median_{end}"]
            suffix = f"b{b}_p{p}_o{o}"
            assert fact["display"] == expected_display(value), (fact["id"], value)
            assert fact["lines"] == lines
            assert fact["config"] == f"config_{suffix}" and fact["config"] in f
            assert fact["selects"] == f"{metric}_median_{suffix}"
            assert fact["display"] == f[fact["selects"]]["display"]
            assert fact["kind"] == "derived" and fact["provenance"] == "measured"


# --------------------------------------------------------------------------
# A note that follows the instructions
# --------------------------------------------------------------------------


def _resolve(fact):
    """Recompute a cited fact from the lines it names, nothing else."""
    lines = (ROOT / fact["file"]).read_text().splitlines()
    picked = [lines[n - 1] for n in fact["lines"]]
    fid = fact["id"]
    if fid.startswith("summary_"):
        _, metric, _, end = fid.split("_")
        key = {"ttft": "measured_ttft_ms", "tpot": "measured_tpot_ms"}[metric]
        groups = {}
        for n, ln in enumerate(lines, start=1):
            r = json.loads(ln)
            groups.setdefault((r["batch"], r["avg_prompt_tokens"],
                               r["avg_output_tokens"]), []).append((n, r[key]))
        meds = [(statistics.median(v for _, v in rows), [n for n, _ in rows])
                for rows in groups.values()]
        value, at = (min if end == "low" else max)(meds, key=lambda m: m[0])
        return fact["display"] == expected_display(value) and fact["lines"] == at
    if fid.startswith(("records_per_config_", "spread_")):
        return _resolve_repeats(fact)
    if fact["kind"] == "derived":
        metric, stat = fid.split("_")[:2]
        key = {"ttft": "measured_ttft_ms", "tpot": "measured_tpot_ms"}[metric]
        vals = [json.loads(x)[key] for x in picked]
        v = {"median": statistics.median, "min": min, "max": max}[stat](vals)
        return fact["display"] == expected_display(v)
    rs = [json.loads(x) for x in picked]
    if fid == "record_count":
        return fact["display"] == f"{len(rs)} records"
    if fid == "schema":
        return {f"schema {r['schema']}" for r in rs} == {fact["display"]}
    if fid in ("batch_sizes", "prompt_tokens", "output_tokens"):
        key = {"batch_sizes": "batch", "prompt_tokens": "avg_prompt_tokens",
               "output_tokens": "avg_output_tokens"}[fid]
        shown = ", ".join(str(v) for v in sorted({r[key] for r in rs}))
        return fact["display"] == shown + (" tokens" if fact["unit"] == "tokens" else "")
    if fid.startswith("config_"):
        return all(f"batch {r['batch']}, {r['avg_prompt_tokens']} prompt tokens, "
                   f"{r['avg_output_tokens']} output tokens" == fact["display"] for r in rs)
    raise AssertionError(f"no resolver for {fid}")


def _groups(path):
    """Records by configuration, in batch, prompt, output order, with line numbers."""
    groups = {}
    for n, ln in enumerate((ROOT / path).read_text().splitlines(), start=1):
        r = json.loads(ln)
        groups.setdefault((r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"]),
                          []).append((n, r))
    return [(f"config_b{b}_p{p}_o{o}", groups[(b, p, o)]) for b, p, o in sorted(groups)]


def expected_percent(x):
    return f"{x * 100:#.3g}".rstrip(".") + "%"


def _resolve_repeats(fact):
    """Records per configuration and the widest spread, from the whole file."""
    groups = _groups(fact["file"])
    fid = fact["id"]
    if fid.startswith("records_per_config_"):
        pick = min if fid.endswith("_min") else max
        cfg, rows = pick(groups, key=lambda g: len(g[1]))
        n = len(rows)
    else:
        key = {"ttft": "measured_ttft_ms", "tpot": "measured_tpot_ms"}[fid.split("_")[1]]

        def rel(g):
            v = [r[key] for _, r in g[1]]
            return (max(v) - min(v)) / statistics.median(v)
        cfg, rows = max((g for g in groups if len(g[1]) > 1), key=rel)
    uniform = len({len(r) for _, r in groups}) == 1
    if fid.startswith("records_per_config_") and uniform:
        ok = "config" not in fact and fact["lines"] == [n_ for n_, _ in rows]
    else:
        ok = fact["config"] == cfg and fact["lines"] == [n_ for n_, _ in rows]
    if fid.startswith("records_per_config_"):
        return ok and fact["display"] == f"{n} records"
    return ok and fact["display"] == expected_percent(rel((cfg, rows)))


def _resolve_any(fact):
    """Figures from the records, labels from the records or the manifest."""
    if fact["kind"] in ("derived", "record"):
        return _resolve(fact)
    lines = (ROOT / fact["file"]).read_text().splitlines()
    picked = [lines[n - 1] for n in fact["lines"]]
    if fact["file"].endswith("manifest.json"):
        text = "".join(picked)
        return all(part.strip() in text for part in fact["display"].split(";"))
    if fact["kind"] == "label":
        key = {"label_source": "source", "label_silicon": "silicon",
               "label_model": "model_name",
               "label_silicon_provenance": "silicon_provenance"}[fact["id"]]
        return {json.loads(x)[key] for x in picked} == {fact["display"]}
    return fact["kind"] == "absent"


@pytest.mark.parametrize("cell", CELLS)
def test_a_compliant_note_passes_and_every_figure_resolves(cell, tables):
    t = tables[cell]
    call = stub(compliant_note(t))
    note, model_id = w.write(t, call)
    assert model_id == "stub-model" and len(call.calls) == 1
    assert audit.validate(note, t) == []
    assert audit.word_count(note) <= audit.MAX_WORDS
    f = _facts(t)
    cited = audit.citations(note, t)
    assert cited
    for fid, _, _ in cited:
        assert _resolve_any(f[fid]), fid


def test_the_model_receives_the_table_and_the_instructions_only(tables):
    t = tables[CELLS[0]]
    call = stub(compliant_note(t))
    w.write(t, call)
    system, user = call.calls[0]
    assert system == w.INSTRUCTIONS
    assert json.loads(user) == t
    for h in audit.HEADINGS + (audit.UNVERIFIED,):
        assert h in system


def test_two_validated_notes_cite_the_same_ids(tables):
    for cell in CELLS:
        t = tables[cell]
        a, _ = w.write(t, stub(compliant_note(t, 0)))
        b, _ = w.write(t, stub(compliant_note(t, 1)))
        assert a != b
        assert ({i for i, _, _ in audit.citations(a, t)}
                == {i for i, _, _ in audit.citations(b, t)})
        again, _ = w.write(t, stub(compliant_note(t, 0)))
        assert again == a


# --------------------------------------------------------------------------
# Planted false figures: 20 trials, five kinds, every cell
# --------------------------------------------------------------------------


def _changed_digit(t, k):
    f = _facts(t)
    fid = SUMMARY[k]
    d = f[fid]["display"]
    pos = max(i for i, ch in enumerate(d) if ch.isdigit())
    new = d[:pos] + str((int(d[pos]) + 1) % 10) + d[pos + 1:]
    return lambda n: n.replace(f"{d} [{fid}]", f"{new} [{fid}]", 1), "figure does not match"


def _no_id(t, k):
    f = _facts(t)
    fid = [i for i in f if i.startswith(("ttft_max_", "tpot_min_"))][k * 7]
    sentence = f" The slowest request took {f[fid]['display']} to start."
    return (lambda n: n.replace("## What the run does not show",
                                sentence + "\n\n## What the run does not show", 1),
            "figure not supplied by a cited fact")


def _wrong_id(t, k):
    f = _facts(t)
    meds = [i for i in _facts(t) if i.startswith("ttft_median_")]
    a = meds[k]
    b = next(i for i in meds if f[i]["display"] != f[a]["display"] and i != a)
    sentence = f" Also {f[a]['display']} [{b}]."
    return (lambda n: n.replace("## Where this stops", sentence + "\n\n## Where this stops", 1),
            "figure does not match")


def _other_cell(t, k, tables):
    mine = _facts(t)
    others = [tables[c] for c in CELLS if tables[c]["cell"] != t["cell"]]
    other = others[k % len(others)]
    # The same position in the other cell's table: the same metric, statistic
    # and configuration shape, so the figure is plausible and still foreign.
    ours = [x for x in t["facts"] if x["kind"] == "derived"]
    theirs = [x for x in other["facts"] if x["kind"] == "derived"]
    own_displays = {x["display"] for x in ours}
    pairs = [(a["id"], b["display"]) for a, b in zip(ours, theirs, strict=True)
             if b["display"] not in own_displays]
    assert pairs, (t["cell"], other["cell"])
    fid, disp = pairs[(k * 5) % len(pairs)]
    assert mine[fid]["display"] != disp
    sentence = f" A further reading was {disp} [{fid}]."
    return (lambda n: n.replace("## What the run does not show",
                                sentence + "\n\n## What the run does not show", 1),
            "figure does not match")


_UNVERIFIED_PLANTS = [
    " It probably holds near 7 configurations per batch.",
    " The a100-80g card is likely the cheapest.",
    " Throughput is roughly 2x the next cell.",
    " Results below 90 ms seem stable.",
]


def _unverified_digit(t, k):
    plant = _UNVERIFIED_PLANTS[k]
    return lambda n: n.rstrip("\n") + plant + "\n", "Unverified must contain no digits"


def _trials(tables):
    out = []
    for k in range(4):
        out.append(("changed digit", CELLS[k], _changed_digit(tables[CELLS[k]], k)))
        out.append(("no id", CELLS[k + 1], _no_id(tables[CELLS[k + 1]], k)))
        out.append(("wrong id", CELLS[k + 2], _wrong_id(tables[CELLS[k + 2]], k)))
        c = CELLS[(k + 3) % len(CELLS)]
        out.append(("other cell", c, _other_cell(tables[c], k, tables)))
        c = CELLS[(k + 4) % len(CELLS)]
        out.append(("unverified digit", c, _unverified_digit(tables[c], k)))
    return out


def test_planted_false_figures_are_rejected_20_of_20(tables):
    trials = _trials(tables)
    assert len(trials) == 20
    assert len({kind for kind, _, _ in trials}) == 5
    rejected = 0
    for kind, cell, (mutate, expect) in trials:
        t = tables[cell]
        base = compliant_note(t)
        assert audit.validate(base, t) == [], (kind, cell)
        bad = mutate(base)
        assert bad != base, (kind, cell)
        problems = audit.validate(bad, t)
        assert problems, (kind, cell, "accepted a planted figure")
        assert expect in reasons(problems), (kind, cell, reasons(problems))
        for p in problems:
            if p.line:
                assert p.token and p.col >= 1
        rejected += 1
    assert rejected == 20


def test_rejection_reports_the_token_and_its_position(tables):
    t = tables[CELLS[0]]
    note = compliant_note(t).replace("## Where this stops", "About 412 ms.\n\n## Where this stops")
    [p] = [p for p in audit.validate(note, t) if p.token == "412"]
    line = note.splitlines()[p.line - 1]
    assert line[p.col - 1:p.col + 2] == "412"


def test_a_spelled_out_number_is_rejected(tables):
    t = tables[CELLS[0]]
    note = compliant_note(t).replace("## Where this stops",
                                     "Sixty records were read.\n\n## Where this stops")
    assert "number written as a word" in reasons(audit.validate(note, t))


def test_one_is_prose_and_two_is_a_figure(tables):
    t = tables[CELLS[0]]
    ok = compliant_note(t).replace("## Where this stops",
                                   "No one recorded power.\n\n## Where this stops")
    assert audit.validate(ok, t) == []
    bad = ok.replace("No one recorded power.", "Two records per configuration.")
    assert "number written as a word" in reasons(audit.validate(bad, t))


def test_a_neighbouring_digit_cannot_extend_a_cited_figure(tables):
    t = tables[CELLS[0]]
    f = _facts(t)
    fid = "summary_tpot_median_high"
    d = f[fid]["display"]
    note = compliant_note(t).replace(f"{d} [{fid}]", f"1{d} [{fid}]", 1)
    assert audit.validate(note, t)


# --------------------------------------------------------------------------
# What the run did not check
# --------------------------------------------------------------------------


def test_a_note_that_omits_an_absent_fact_is_rejected(tables):
    t = tables[CELLS[0]]
    base = compliant_note(t)
    dropped = base.replace("Power draw was not recorded [absent_power].", "")
    assert dropped != base
    r = reasons(audit.validate(dropped, t))
    assert "required fact is not cited" in r and "absent fact must be cited" in r


def test_an_absent_fact_outside_its_section_is_rejected(tables):
    t = tables[CELLS[0]]
    base = compliant_note(t)
    moved = base.replace("Power draw was not recorded [absent_power].", "").replace(
        "## Unverified", "Power draw was not recorded [absent_power].\n\n## Unverified")
    problems = audit.validate(moved, t)
    assert [p.token for p in problems] == ["absent_power"]


def test_headings_in_the_wrong_order_are_rejected(tables):
    t = tables[CELLS[0]]
    base = compliant_note(t)
    swapped = (base.replace("## What the run does not show", "## TMP")
               .replace("## Where this stops", "## What the run does not show")
               .replace("## TMP", "## Where this stops"))
    assert "in order" in reasons(audit.validate(swapped, t))
    extra = base.replace("## Unverified", "## Summary\n\nFine.\n\n## Unverified")
    assert "heading not allowed" in reasons(audit.validate(extra, t))


def test_a_note_over_300_words_is_rejected(tables):
    t = tables[CELLS[0]]
    long = compliant_note(t).replace("## Where this stops",
                                     "word " * 200 + "\n\n## Where this stops")
    assert "exceeds 300 words" in reasons(audit.validate(long, t))


# --------------------------------------------------------------------------
# The model call: retry once, never repair
# --------------------------------------------------------------------------


def test_one_retry_with_the_errors_appended(tables):
    t = tables[CELLS[0]]
    bad = compliant_note(t).replace("## Where this stops", "About 412 ms.\n\n## Where this stops")
    call = stub(bad, compliant_note(t))
    note, _ = w.write(t, call)
    assert note == compliant_note(t)
    assert len(call.calls) == 2
    assert call.calls[0][0] == w.INSTRUCTIONS
    assert "412" in call.calls[1][0] and call.calls[1][0].startswith(w.INSTRUCTIONS)
    assert call.calls[1][1] == call.calls[0][1]


def test_two_rejected_notes_fail_and_nothing_is_repaired(tables):
    t = tables[CELLS[0]]
    bad = compliant_note(t).replace("## Where this stops", "About 412 ms.\n\n## Where this stops")
    call = stub(bad, bad, compliant_note(t))
    with pytest.raises(w.Rejected) as e:
        w.write(t, call)
    assert len(call.calls) == 2 and e.value.attempts == 2


def test_cli_exits_nonzero_when_both_notes_fail(tables, monkeypatch, tmp_path, capsys):
    t = tables[CELLS[0]]
    bad = compliant_note(t).replace("## Where this stops", "About 412 ms.\n\n## Where this stops")
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(bad))
    out = tmp_path / "note.md"
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out)])
    assert e.value.code == audit.EXIT_REJECTED
    assert not out.exists()
    assert "412" in capsys.readouterr().err


def test_cli_writes_a_rendered_note(tables, monkeypatch, tmp_path):
    t = tables[CELLS[0]]
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(compliant_note(t)))
    out = tmp_path / "note.md"
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out)])
    assert e.value.code == 0
    md = out.read_text()
    assert t["raw_md5"] in md and "stub-model" in md and t["cell"] in md
    assert audit.validate_text(md, t) == []


def _fake_anthropic(monkeypatch, sent):
    mod = types.ModuleType("anthropic")

    class APIConnectionError(Exception):
        pass

    class APIStatusError(Exception):
        pass

    class Anthropic:
        def __init__(self, api_key):
            self.messages = self

        def create(self, **kw):
            sent.append(kw)
            t = audit.extract(CELLS[0])
            block = types.SimpleNamespace(type="text", text=compliant_note(t))
            thinking = types.SimpleNamespace(type="thinking", thinking="")
            return types.SimpleNamespace(stop_reason="end_turn", model=kw["model"],
                                         content=[thinking, block])

    mod.Anthropic = Anthropic
    mod.APIConnectionError = APIConnectionError
    mod.APIStatusError = APIStatusError
    monkeypatch.setitem(sys.modules, "anthropic", mod)


def test_the_request_carries_no_sampling_parameter_and_no_extra_context(monkeypatch):
    sent = []
    _fake_anthropic(monkeypatch, sent)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("BERTH_AUDIT_MODEL", raising=False)
    t = audit.extract(CELLS[0])
    note, model_id = w.write(t, w.anthropic_call(w.resolve_model()))
    assert model_id == w.DEFAULT_MODEL == "claude-opus-5-5"
    [kw] = sent
    assert set(kw) == {"model", "max_tokens", "system", "messages"}
    assert kw["system"] == w.INSTRUCTIONS
    assert [m["role"] for m in kw["messages"]] == ["user"]
    assert json.loads(kw["messages"][0]["content"]) == t


def test_the_model_name_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("BERTH_AUDIT_MODEL", "some-other-model")
    assert w.resolve_model() == "some-other-model"


def test_missing_extra_is_one_line_and_a_clear_exit_code(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import raises ImportError
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0]])
    assert e.value.code == audit.EXIT_NO_EXTRA
    err = capsys.readouterr().err.strip()
    assert len(err.splitlines()) == 1 and "pip install" in err and "[audit]" in err


def test_missing_key_is_refused_before_any_request(monkeypatch, capsys):
    sent = []
    _fake_anthropic(monkeypatch, sent)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0]])
    assert e.value.code == audit.EXIT_NO_KEY and sent == []
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


# --------------------------------------------------------------------------
# Rendering, and checking a rendered note
# --------------------------------------------------------------------------


def test_render_links_every_citation_and_labels_provenance(tables):
    t = tables[CELLS[0]]
    md = audit.render(compliant_note(t), t, model="m", generated="2026-01-01")
    head = md.split(audit._HEADER_END)[0]
    for s in (t["cell"], t["raw_md5"], "`m`", "2026-01-01"):
        assert s in head
    f = _facts(t)
    fid = "summary_tpot_median_high"
    assert (f"{f[fid]['display']} [{fid}]({f[fid]['file']}#L{f[fid]['lines'][0]}) "
            f"(measured)") in md
    assert "[absent_power](data/measured/a100-80g_llama3-8b.jsonl#L1)." in md
    assert audit.validate_text(md, t) == []


def test_a_tampered_rendered_note_is_rejected(tables):
    t = tables[CELLS[0]]
    md = audit.render(compliant_note(t), t, model="m", generated="2026-01-01")
    f = _facts(t)
    fid = "summary_tpot_median_high"
    good = f"({f[fid]['file']}#L{f[fid]['lines'][0]})"
    assert "link must point" in reasons(
        audit.validate_text(md.replace(good, "(elsewhere.jsonl#L9)", 1), t))
    assert "missing provenance" in reasons(
        audit.validate_text(md.replace(good + " (measured)", good, 1), t))


def _rendered(t):
    return audit.render(compliant_note(t), t, model="m", generated="2026-01-01")


def _appendix_rows(md):
    block = md[md.index(audit._APPENDIX_START):]
    return [ln for ln in block.splitlines() if ln.startswith("| [")]


@pytest.mark.parametrize("cell", CELLS)
def test_the_appendix_holds_every_configuration(cell, tables):
    t = tables[cell]
    f = _facts(t)
    md = _rendered(t)
    assert md.rstrip().endswith(audit._APPENDIX_END)
    assert f"## {audit.APPENDIX_TITLE}" in md
    rows = _appendix_rows(md)
    configs = [x["id"] for x in t["facts"] if x["id"].startswith("config_")]
    assert len(rows) == len(configs) == len(
        {(r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"])
         for r in map(json.loads, (ROOT / t["file"]).read_text().splitlines())})
    link = re.compile(r'\[([^\]]+)\]\(([^ )]+)#L(\d+) "([^"]+)"\)')
    for row, cfg in zip(rows, configs, strict=True):
        cells = link.findall(row)
        assert len(cells) == 5, row
        suffix = cfg[len("config_"):]
        b, p_, o = re.match(r"b(\d+)_p(\d+)_o(\d+)", suffix).groups()
        want = [(b, cfg), (p_, cfg), (o, cfg), (f[f"ttft_median_{suffix}"]["display"],
                f"ttft_median_{suffix}"), (f[f"tpot_median_{suffix}"]["display"],
                f"tpot_median_{suffix}")]
        for (text, target, line, fid), (wtext, wid) in zip(cells, want, strict=True):
            assert (text, fid) == (wtext, wid)
            assert target.endswith(Path(t["file"]).name)
            assert int(line) == f[fid]["lines"][0]


def test_the_appendix_is_outside_the_word_limit(tables):
    t = tables[CELLS[0]]
    md = _rendered(t)
    assert audit.word_count(compliant_note(t)) <= audit.MAX_WORDS
    assert audit.word_count(md) > audit.MAX_WORDS  # the appendix alone is long
    assert audit.validate_text(md, t) == []


def _tamperings(t, md):
    f = _facts(t)
    rows = _appendix_rows(md)
    first = rows[0]
    fid = "ttft_median_" + re.search(r'"config_([^"]+)"', first).group(1)
    d = f[fid]["display"]
    pos = max(i for i, ch in enumerate(d) if ch.isdigit())
    changed = d[:pos] + str((int(d[pos]) + 1) % 10) + d[pos + 1:]
    a = md.index(audit._APPENDIX_START)
    h = md.index(audit._HEADER_END) + len(audit._HEADER_END)
    line_no = f[fid]["lines"][0]
    return {
        "changed figure": md.replace(first, first.replace(f"[{d}](", f"[{changed}](", 1)),
        "deleted row": md.replace(first + "\n", "", 1),
        "swapped rows": md.replace(first + "\n" + rows[1], rows[1] + "\n" + first, 1),
        "added row": md.replace(first, first + "\n" + first, 1),
        "moved link": md.replace(first, first.replace(f"#L{line_no} ", "#L999 ", 1), 1),
        "relabeled id": md.replace(first, first.replace(f'"{fid}"', '"ttft_min_x"', 1), 1),
        "appendix removed": md[:a].rstrip() + "\n",
        "header and appendix removed": md[h:a],
        "text after appendix": md + "\nAlso 1.00 s.\n",
        "header md5 edited": md.replace(f"`{t['raw_md5']}`", "`" + "0" * 32 + "`", 1),
        "unclosed appendix": md.replace(audit._APPENDIX_END, "", 1),
    }


TAMPER_REASON = {
    "changed figure": "appendix does not match",
    "deleted row": "appendix does not match",
    "swapped rows": "appendix does not match",
    "added row": "appendix does not match",
    "moved link": "appendix does not match",
    "relabeled id": "appendix does not match",
    "appendix removed": "appendix is missing",
    "header and appendix removed": "not a rendered note",
    "text after appendix": "text after the appendix",
    "header md5 edited": "header does not match",
    "unclosed appendix": "appendix block is not closed",
}


def test_a_tampered_appendix_is_rejected(tables):
    for cell in CELLS:
        t = tables[cell]
        md = _rendered(t)
        assert audit.validate_text(md, t) == []
        for name, bad in _tamperings(t, md).items():
            assert bad != md, (cell, name)
            problems = audit.validate_text(bad, t)
            assert problems, (cell, name, "accepted a tampered note")
            assert TAMPER_REASON[name] in reasons(problems), (cell, name, reasons(problems))


def test_a_tampered_appendix_names_the_line(tables):
    t = tables[CELLS[0]]
    md = _rendered(t)
    first = _appendix_rows(md)[0]
    bad = md.replace(first, first.replace("](", "](x/", 1).replace("| [", "| [9", 1), 1)
    [p] = [p for p in audit.validate_text(bad, t) if "appendix" in p.reason]
    assert bad.splitlines()[p.line - 1] == first.replace("| [", "| [9", 1).replace(
        "](", "](x/", 1)


def test_validate_command(tables, tmp_path, capsys):
    t = tables[CELLS[0]]
    facts = tmp_path / "facts.json"
    facts.write_text(audit.dumps(t))
    note = tmp_path / "note.md"
    note.write_text(compliant_note(t))
    with pytest.raises(SystemExit) as e:
        main(["audit", "--validate", str(note), "--facts", str(facts), "--raw"])
    assert e.value.code == 0
    # Without --raw a bare reply is not a rendered note, so it is refused.
    with pytest.raises(SystemExit) as e:
        main(["audit", "--validate", str(note), "--facts", str(facts)])
    assert e.value.code == audit.EXIT_REJECTED
    note.write_text(compliant_note(t).replace("## Where this stops",
                                              "About 412 ms.\n\n## Where this stops"))
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        main(["audit", "--validate", str(note), "--facts", str(facts), "--raw"])
    assert e.value.code == audit.EXIT_REJECTED
    out = capsys.readouterr().out
    assert "'412'" in out and "figure not supplied" in out


def test_facts_only_needs_no_extra(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--facts-only"])
    assert e.value.code == 0
    assert json.loads(capsys.readouterr().out) == audit.extract(CELLS[0])


# --------------------------------------------------------------------------
# What the feature may and may not import
# --------------------------------------------------------------------------

FORBIDDEN = {"berth.pilot_cli", "berth.agent", "berth.api", "berth.calibrate",
             "berth.classes", "berth.estimate", "berth.place", "berth.execute",
             "berth.github", "berth.watch", "berth.client", "berth.backend"}


def _imports(path):
    top, nested = set(), set()
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            (top if node in tree.body else nested).update(names)
    return top, nested


def test_audit_modules_import_only_the_standard_library():
    stdlib = set(sys.stdlib_module_names)
    top, nested = _imports(ROOT / "berth" / "audit.py")
    assert all(n.split(".")[0] in stdlib for n in top | nested), top | nested
    top, nested = _imports(ROOT / "berth" / "audit_writer.py")
    assert all(n.split(".")[0] in stdlib or n == "berth.audit" for n in top), top
    assert nested == {"anthropic"}
    for f in ("audit.py", "audit_writer.py"):
        t, n = _imports(ROOT / "berth" / f)
        assert not (t | n) & FORBIDDEN


def test_importing_the_writer_does_not_import_the_client(monkeypatch):
    real = builtins.__import__

    def blocked(name, *a, **k):
        if name == "anthropic":
            raise ImportError("deliberately absent")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", blocked)
    # Re-importing rebinds berth.audit_writer to a fresh module. Restore the
    # package attribute afterwards, or later tests patch a stale module.
    import berth
    monkeypatch.setattr(berth, "audit_writer", berth.audit_writer)
    monkeypatch.delitem(sys.modules, "berth.audit_writer", raising=False)
    import importlib
    mod = importlib.import_module("berth.audit_writer")
    with pytest.raises(mod.MissingExtra):
        mod.anthropic_call("m")


def test_no_em_dashes_in_the_feature():
    for p in ("berth/audit.py", "berth/audit_writer.py", "tests/test_audit.py",
              "docs/audit.md"):
        assert chr(0x2014) not in (ROOT / p).read_text(), p


# --------------------------------------------------------------------------
# Number words: stated before the model writes, and a record of a failure
# --------------------------------------------------------------------------


def test_the_instructions_state_the_number_word_rule_before_the_note_rules():
    text = w.INSTRUCTIONS
    rule = text.index("never spell a number as a word")
    assert "never count items in prose" in text
    assert rule < text.index("The note is a reading") < text.index("Write at most")
    listed = text[rule:text.index("The note is a reading")]
    for word in audit.NUMBER_WORDS:
        assert re.search(rf"\b{word}\b", listed), word
    assert not re.search(r"\bone,", listed)  # "one" is allowed, so it is not listed
    assert 'Write "The records do not show the following."' in listed
    assert 'not "The records do not show three things."' in listed


def test_the_instruction_example_matches_the_validator(tables):
    """The sentence the instructions forbid is rejected; the one they give passes."""
    t = tables[CELLS[0]]
    base = compliant_note(t)
    anchor = "## What the run does not show\n\n"
    good = base.replace(anchor, anchor + "The records do not show the following. ", 1)
    bad = base.replace(anchor, anchor + "The records do not show three things. ", 1)
    assert audit.validate(good, t) == []
    [p] = audit.validate(bad, t)
    assert p.token == "three" and "number written as a word" in p.reason


def test_the_live_failure_is_rejected_and_its_fix_passes(tables):
    """The reported rejection: a count spelled out under the absent-facts section."""
    t = tables[CELLS[0]]
    base = compliant_note(t)
    sentence = "The records leave three things open: "
    anchor = "## What the run does not show\n\n"
    bad = base.replace(anchor, anchor + sentence, 1)
    assert [p.token for p in audit.validate(bad, t)] == ["three"]
    fixed = bad.replace(sentence, "The records leave the following open: ")
    assert audit.validate(fixed, t) == []


def _bad_reply(t, word):
    anchor = "## What the run does not show\n\n"
    return compliant_note(t).replace(anchor, anchor + f"There are {word} gaps. ", 1)


def test_save_rejected_writes_the_last_raw_reply_and_its_problems(
        tables, monkeypatch, tmp_path, capsys):
    t = tables[CELLS[0]]
    first, last = _bad_reply(t, "three"), _bad_reply(t, "two")
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(first, last))
    out, saved = tmp_path / "note.md", tmp_path / "rejected.txt"
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out), "--save-rejected", str(saved)])
    assert e.value.code == audit.EXIT_REJECTED
    assert not out.exists()
    text = saved.read_text()
    assert text.splitlines()[0] == "REJECTED, not a valid note"
    assert f"cell: {t['cell']}" in text and "model: stub-model" in text
    assert "attempts: 2" in text
    # The problems of the last attempt, and the last reply exactly as sent.
    assert "'two': number written as a word" in text
    assert "'three'" not in text
    assert text.endswith(last.rstrip("\n") + "\n")
    assert str(saved) in capsys.readouterr().err


def test_a_saved_rejection_never_passes_validation(tables, monkeypatch, tmp_path):
    t = tables[CELLS[0]]
    bad = _bad_reply(t, "three")
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(bad))
    saved = tmp_path / "rejected.txt"
    with pytest.raises(SystemExit):
        main(["audit", CELLS[0], "--save-rejected", str(saved)])
    text = saved.read_text()
    assert audit.validate_text(text, t)
    assert audit.validate_text(text, t, raw=True)


def test_save_rejected_writes_nothing_on_success(tables, monkeypatch, tmp_path):
    t = tables[CELLS[0]]
    monkeypatch.setattr(w, "anthropic_call",
                        lambda model: stub(_bad_reply(t, "three"), compliant_note(t)))
    out, saved = tmp_path / "note.md", tmp_path / "rejected.txt"
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out), "--save-rejected", str(saved)])
    assert e.value.code == 0 and out.exists()
    assert not saved.exists()  # a rejected first attempt is not a final failure


def test_save_rejected_writes_nothing_when_no_model_was_called(monkeypatch, tmp_path):
    saved = tmp_path / "rejected.txt"
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--save-rejected", str(saved)])
    assert e.value.code == audit.EXIT_NO_EXTRA and not saved.exists()


def test_save_rejected_usage_errors(tables, tmp_path):
    saved = tmp_path / "rejected.txt"
    facts = tmp_path / "facts.json"
    facts.write_text(audit.dumps(tables[CELLS[0]]))
    for argv in (["audit", CELLS[0], "--facts-only", "--save-rejected", str(saved)],
                 ["audit", "--validate", str(facts), "--facts", str(facts),
                  "--save-rejected", str(saved)],
                 ["audit", CELLS[0], "--out", str(saved), "--save-rejected", str(saved)]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == audit.EXIT_USAGE, argv
    assert not saved.exists()


# --------------------------------------------------------------------------
# Source links: repository-relative, or under a stated link base
# --------------------------------------------------------------------------

_TARGET_RE = re.compile(r"\]\(([^()\s]+#L\d+)")
BASE = "https://github.com/example/reckon/blob/0123456789abcdef0123456789abcdef01234567"


def _targets(md):
    return _TARGET_RE.findall(md)


def test_links_are_repository_relative_wherever_the_note_is_written(
        tables, monkeypatch, tmp_path):
    t = tables[CELLS[0]]
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(compliant_note(t)))
    # Deep inside a folder that is not the repository, so a path relative to
    # the output would have to climb out through the local layout.
    out = tmp_path / "far" / "away" / "note.md"
    out.parent.mkdir(parents=True)
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out)])
    assert e.value.code == 0
    md = out.read_text()
    targets = _targets(md)
    assert len(targets) > len(_appendix_rows(md))
    assert all(x.startswith(t["file"] + "#L") or x.startswith(t["manifest"] + "#L")
               for x in targets), targets
    assert ".." not in md and str(tmp_path) not in md and str(ROOT) not in md
    assert "| link base | repository root |" in md
    assert audit.validate_text(md, t) == []


def test_link_base_prefixes_every_link(tables, monkeypatch, tmp_path):
    t = tables[CELLS[0]]
    monkeypatch.setattr(w, "anthropic_call", lambda model: stub(compliant_note(t)))
    out = tmp_path / "note.md"
    with pytest.raises(SystemExit) as e:
        main(["audit", CELLS[0], "--out", str(out), "--link-base", BASE + "/"])
    assert e.value.code == 0
    md = out.read_text()
    targets = _targets(md)
    assert targets and all(x.startswith(BASE + "/data/measured/") for x in targets)
    f = _facts(t)
    fid = "summary_tpot_median_high"
    assert f"[{fid}]({BASE}/{f[fid]['file']}#L{f[fid]['lines'][0]})" in md
    assert f"| link base | `{BASE}` |" in md
    assert audit.validate_text(md, t) == []


def test_links_must_agree_with_the_stated_link_base(tables):
    t = tables[CELLS[0]]
    md = audit.render(compliant_note(t), t, model="m", generated="2026-01-01",
                      link_base=BASE)
    assert audit.validate_text(md, t) == []
    row = f"| link base | `{BASE}` |"
    # The header names another base, or none, while the links keep this one.
    for bad in (md.replace(row, "| link base | `https://example.org/x` |", 1),
                md.replace(row, "| link base | repository root |", 1)):
        assert "link must point" in reasons(audit.validate_text(bad, t))
        assert "appendix does not match" in reasons(audit.validate_text(bad, t))
    gone = audit.validate_text(md.replace(row + "\n", "", 1), t)
    assert "link base exactly once" in reasons(gone)
    # One body link rewritten to a path relative to some output folder.
    f = _facts(t)
    fid = "summary_tpot_median_high"
    good = f"({BASE}/{f[fid]['file']}#L{f[fid]['lines'][0]})"
    local = f"(../../{f[fid]['file']}#L{f[fid]['lines'][0]})"
    assert "link must point" in reasons(audit.validate_text(md.replace(good, local, 1), t))


def test_a_relative_link_in_the_appendix_is_rejected(tables):
    t = tables[CELLS[0]]
    md = _rendered(t)
    first = _appendix_rows(md)[0]
    bad = md.replace(first, first.replace("](", "](../../", 1), 1)
    assert "appendix does not match" in reasons(audit.validate_text(bad, t))


def test_link_base_usage_errors(tables, tmp_path):
    facts = tmp_path / "facts.json"
    facts.write_text(audit.dumps(tables[CELLS[0]]))
    for argv in (["audit", CELLS[0], "--link-base", "https://x.org/a b"],
                 ["audit", CELLS[0], "--link-base", "https://x.org/(a)"],
                 ["audit", CELLS[0], "--link-base", ""],
                 ["audit", CELLS[0], "--facts-only", "--link-base", BASE],
                 ["audit", "--validate", str(facts), "--facts", str(facts),
                  "--link-base", BASE]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == audit.EXIT_USAGE, argv


# --------------------------------------------------------------------------
# Records per configuration and the spread between repeated records
# --------------------------------------------------------------------------


@pytest.mark.parametrize("cell", CELLS)
def test_repeat_facts_match_an_independent_recomputation(cell, tables):
    t = tables[cell]
    f = _facts(t)
    groups = _groups(t["file"])
    counts = [len(rows) for _, rows in groups]
    assert f["records_per_config_min"]["display"] == f"{min(counts)} records"
    assert f["records_per_config_max"]["display"] == f"{max(counts)} records"
    for metric, key in (("ttft", "measured_ttft_ms"), ("tpot", "measured_tpot_ms")):
        spreads = []
        for cfg, rows in groups:
            if len(rows) > 1:
                v = [r[key] for _, r in rows]
                spreads.append(((max(v) - min(v)) / statistics.median(v), cfg))
        widest, cfg = max(spreads, key=lambda s: s[0])
        fact = f[f"spread_{metric}_widest"]
        assert fact["display"] == expected_percent(widest), (fact["id"], widest)
        assert fact["config"] == cfg and cfg in f
        assert fact["lines"] == f[cfg]["lines"]
        assert f[cfg]["display"] in fact["what"]  # it names its configuration
        assert fact["kind"] == "derived" and fact["provenance"] == "measured"
    for fid in ("records_per_config_min", "records_per_config_max",
                "spread_ttft_widest", "spread_tpot_widest"):
        assert _resolve(f[fid]), fid
    # Every cell in the corpus has two records per configuration.
    assert {"spread_ttft_widest", "spread_tpot_widest",
            "records_per_config_min"} <= set(t["required"])
    assert "records_per_config_max" not in t["required"]
    assert "config" not in f["records_per_config_min"]


def test_records_per_config_names_the_extremes_when_they_differ(tmp_path):
    """A synthetic cell where one configuration has a third record."""
    src = ROOT / "data" / "measured"
    entries = json.loads(MANIFEST.read_text())
    entry = dict(next(e for e in entries if Path(e["file"]).stem == CELLS[0]))
    lines = (ROOT / entry["file"]).read_text().splitlines()
    extra = json.loads(lines[0])
    extra["measured_ttft_ms"] *= 1.5
    lines.append(json.dumps(extra))
    cell = tmp_path / Path(entry["file"]).name
    cell.write_text("\n".join(lines) + "\n")
    entry["n"] = len(lines)
    (tmp_path / "manifest.json").write_text(json.dumps([entry], indent=2))
    assert src.exists()
    t = audit.extract(str(cell))
    f = _facts(t)
    assert f["records_per_config_min"]["display"] == "2 records"
    assert f["records_per_config_max"]["display"] == "3 records"
    b, p_, o = (extra["batch"], extra["avg_prompt_tokens"], extra["avg_output_tokens"])
    assert f["records_per_config_max"]["config"] == f"config_b{b}_p{p_}_o{o}"
    assert f["spread_ttft_widest"]["config"] == f"config_b{b}_p{p_}_o{o}"
    # When the two differ, the first median sentence must cite both.
    note = compliant_note(t)
    assert audit.validate(note, t) == []
    assert {"records_per_config_min", "records_per_config_max"} <= set(t["required"])
    hi_cfg = f["records_per_config_max"]["config"]
    tail = f" to 3 records [records_per_config_max] at {f[hi_cfg]['display']} [{hi_cfg}]"
    only_min = note.replace(tail, "", 1)
    assert only_min != note
    probs = audit.validate(only_min, t)
    assert any("records_per_config_max" in p.reason and "median" in p.token.lower()
               for p in probs), reasons(probs)


def test_a_cell_with_no_repeats_says_so_and_has_no_spread(tmp_path):
    entries = json.loads(MANIFEST.read_text())
    entry = dict(next(e for e in entries if Path(e["file"]).stem == CELLS[0]))
    seen, kept = set(), []
    for ln in (ROOT / entry["file"]).read_text().splitlines():
        r = json.loads(ln)
        k = (r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"])
        if k not in seen:
            seen.add(k)
            kept.append(ln)
    cell = tmp_path / Path(entry["file"]).name
    cell.write_text("\n".join(kept) + "\n")
    entry["n"] = len(kept)
    (tmp_path / "manifest.json").write_text(json.dumps([entry], indent=2))
    f = _facts(audit.extract(str(cell)))
    assert "spread_ttft_widest" not in f and "spread_tpot_widest" not in f
    assert f["absent_repeats"]["kind"] == "absent"
    t = audit.extract(str(cell))
    assert "absent_repeats" in t["required"]
    assert not [i for i in t["required"] if i.startswith("spread_")]
    assert f["records_per_config_max"]["display"] == "1 record"


def test_the_instructions_govern_agreement_and_all_configuration_claims():
    text = w.INSTRUCTIONS
    agree = text.index("agreement between repeated records")
    assert "spread_ttft_widest" in text[agree:] and "spread_tpot_widest" in text[agree:]
    assert "A statement about all configurations may not rest on one example" in text
    median = text.index('Where you first write the word "median"')
    assert "records_per_config_min" in text[median:median + 300]
    assert "records_per_config_max" in text[median:median + 300]
    assert "absent_repeats" in text


# --------------------------------------------------------------------------
# The first "median" must carry the records per configuration
# --------------------------------------------------------------------------


def test_the_first_median_without_records_per_config_is_rejected(tables):
    for cell in CELLS:
        t = tables[cell]
        f = _facts(t)
        rpc = f"{f['records_per_config_min']['display']} [records_per_config_min]"
        for variant in (0, 1):
            note = compliant_note(t, variant)
            assert audit.validate(note, t) == []
            # Drop the count from the median sentence and move it to a later one.
            cut = (note.replace(f", each holding {rpc},", "", 1) if variant == 0
                   else note.replace(f", over {rpc} per configuration,", "", 1))
            assert cut != note
            moved = cut.replace("## Where this stops\n\n",
                                f"## Where this stops\n\nEach configuration holds {rpc}. ",
                                1)
            # Cut, it is also an uncited required fact; moved, only misplaced.
            for bad, also in ((cut, ["records_per_config_min"]), (moved, [])):
                problems = audit.validate(bad, t)
                assert [x.token for x in problems
                        if x.reason == "required fact is not cited"] == also
                [p] = [x for x in problems if x.reason != "required fact is not cited"]
                assert p.token.lower() == "median" and "records per configuration" in \
                    p.reason
                assert bad.splitlines()[p.line - 1][p.col - 1:].lower().startswith("median")


def test_the_median_rule_ignores_ids_and_counts_any_case(tables):
    t = tables[CELLS[0]]
    f = _facts(t)
    rpc = f"{f['records_per_config_min']['display']} [records_per_config_min]"
    lo = f"{f['summary_ttft_median_low']['display']} [summary_ttft_median_low]"
    # "median" inside a bracketed id is not a use of the word.
    note = ("## What the run shows\n\nIt starts at " + lo + ". Medians are over "
            + rpc + ".\n\n## What the run does not show\n\n## Where this stops\n")
    assert not [p for p in audit.validate(note, t) if "records per" in p.reason]
    bad = note.replace("Medians are over " + rpc, "MEDIANS are shown")
    [p] = [p for p in audit.validate(bad, t) if "records per" in p.reason]
    assert p.token == "MEDIANS"
    # Either fact satisfies the rule when the two displays are equal.
    either = note.replace("[records_per_config_min]", "[records_per_config_max]")
    assert not [p for p in audit.validate(either, t) if "records per" in p.reason]


def test_a_note_that_never_says_median_is_not_held_to_the_rule(tables):
    t = tables[CELLS[0]]
    note = compliant_note(t)
    plain = re.sub(r"\b([Mm])edian\b ", "", note)
    assert not re.search(r"\bmedian\b", re.sub(r"\[[^\]]*\]", "", plain), re.I)
    assert not [p for p in audit.validate(plain, t) if "records per" in p.reason]


# --------------------------------------------------------------------------
# Exit criterion: one false figure, planted in 20 positions, rejected 20 of 20
# --------------------------------------------------------------------------

FALSE_FIGURE = "7.77 ms"


def _plant_positions(note, n=20):
    """n distinct offsets spread over the note, one after each chosen space.

    Taken from the body of every section and never from a heading line, so
    the plants land in prose, beside citations and in Unverified, and each
    one tests the false figure alone.
    """
    heading = set()
    for _, start, body in audit._sections(note):
        heading |= set(range(start, body))
    spaces = [i for i, ch in enumerate(note) if ch == " " and i not in heading]
    step = len(spaces) / n
    picked = [spaces[int(k * step)] + 1 for k in range(n)]
    assert len(set(picked)) == n
    return picked


def test_exit_criterion_a_false_figure_in_20_positions_is_rejected_20_of_20(tables):
    t = tables[CELLS[0]]
    base = compliant_note(t)
    assert FALSE_FIGURE not in {f["display"] for f in t["facts"]}
    assert audit.validate(base, t) == []
    assert audit.validate_text(audit.render(base, t, model="m", generated="d"), t) == []
    positions = _plant_positions(base)
    sections = set()
    rejected = 0
    for at in positions:
        bad = base[:at] + FALSE_FIGURE + " " + base[at:]
        line, col = bad.count("\n", 0, at) + 1, at - (bad.rfind("\n", 0, at) + 1) + 1
        sections.add(next(h for h in reversed(audit._sections(bad)) if h[1] <= at)[0])
        problems = audit.validate(bad, t)
        hit = [p for p in problems if p.reason == "figure not supplied by a cited fact"
               and (p.line, p.col) == (line, col) and p.token == "7.77"]
        assert hit, (at, reasons(problems))
        # The same plant in a rendered note is rejected too.
        md = audit.render(bad, t, model="m", generated="d")
        assert audit.validate_text(md, t), at
        rejected += 1
    assert rejected == 20
    assert sections == set(audit.HEADINGS) | {audit.UNVERIFIED}


# --------------------------------------------------------------------------
# Two runs must cite the same facts: required spreads, and configurations
# named in the sentence of the fact that belongs to them
# --------------------------------------------------------------------------

CONFIG_BOUND = SUMMARY + ("spread_ttft_widest", "spread_tpot_widest")


@pytest.mark.parametrize("cell", CELLS)
def test_spread_facts_are_required_when_they_exist(cell, tables):
    t = tables[cell]
    for fid in ("spread_ttft_widest", "spread_tpot_widest"):
        assert fid in t["required"]
        note = compliant_note(t)
        a, b = audit._sentence(note, note.index(f"[{fid}]"))
        dropped = note[:a] + note[b:]
        assert f"[{fid}]" not in dropped
        assert fid in [p.token for p in audit.validate(dropped, t)
                       if p.reason == "required fact is not cited"]


def _without_config(note, fid, cfg, display, elsewhere=False):
    """Remove the config citation from the sentence that cites fid (every
    occurrence, since two facts there may share it); optionally put it in a
    sentence of its own after the section."""
    a, b = audit._sentence(note, note.index(f"[{fid}]"))
    cite = f"{display} [{cfg}]"
    sentence = note[a:b]
    assert cite in sentence, (fid, sentence)
    out = note[:a] + sentence.replace(cite, "that configuration") + note[b:]
    if elsewhere:
        out = out.replace("\n\n## What the run does not show",
                          f" It is {cite}.\n\n## What the run does not show", 1)
    return out


@pytest.mark.parametrize("cell", CELLS)
def test_a_config_bound_fact_without_its_configuration_is_rejected(cell, tables):
    t = tables[cell]
    f = _facts(t)
    for variant in (0, 1):
        note = compliant_note(t, variant)
        assert audit.validate(note, t) == []
        for fid in CONFIG_BOUND:
            cfg = f[fid]["config"]
            for elsewhere in (False, True):
                bad = _without_config(note, fid, cfg, f[cfg]["display"], elsewhere)
                problems = [p for p in audit.validate(bad, t) if "belongs to one" in p.reason]
                # Only fid, or fid and a fact in its sentence sharing its config.
                assert all(f[p.token]["config"] == cfg for p in problems), reasons(problems)
                [p] = [p for p in problems if p.token == fid]
                assert p.reason == (f"{fid} belongs to one configuration: cite {cfg} "
                                    "in the same sentence")
                assert bad.splitlines()[p.line - 1][p.col - 1:].startswith(f"[{fid}]")


def test_a_second_citation_needs_its_configuration_too(tables):
    t = tables[CELLS[0]]
    f = _facts(t)
    fid = "spread_ttft_widest"
    extra = f" Again, {f[fid]['display']} [{fid}]."
    note = compliant_note(t).replace("\n\n## What the run does not show",
                                     extra + "\n\n## What the run does not show", 1)
    [p] = audit.validate(note, t)
    assert p.token == fid and f[fid]["config"] in p.reason


def test_a_uniform_count_names_no_configuration(tables):
    t = tables[CELLS[0]]
    f = _facts(t)
    assert "config" not in f["records_per_config_min"]
    assert "config" not in f["records_per_config_max"]
    note = compliant_note(t)
    assert "[records_per_config_min]" in note and audit.validate(note, t) == []


def test_a_non_uniform_count_needs_its_configuration(tmp_path):
    entries = json.loads(MANIFEST.read_text())
    entry = dict(next(e for e in entries if Path(e["file"]).stem == CELLS[0]))
    lines = (ROOT / entry["file"]).read_text().splitlines()
    lines.append(lines[0])
    cell = tmp_path / Path(entry["file"]).name
    cell.write_text("\n".join(lines) + "\n")
    entry["n"] = len(lines)
    (tmp_path / "manifest.json").write_text(json.dumps([entry], indent=2))
    t = audit.extract(str(cell))
    f = _facts(t)
    note = compliant_note(t)
    assert audit.validate(note, t) == []
    for fid in audit.RECORDS_PER_CONFIG:
        cfg = f[fid]["config"]
        bad = _without_config(note, fid, cfg, f[cfg]["display"])
        assert fid in [p.token for p in audit.validate(bad, t) if "belongs to one" in p.reason]


@pytest.mark.parametrize("cell", CELLS)
def test_two_differently_worded_notes_cite_equal_id_sets(cell, tables):
    t = tables[cell]
    a, b = compliant_note(t, 0), compliant_note(t, 1)
    assert a != b
    assert audit.word_count(a) != audit.word_count(b)
    assert audit.validate(a, t) == [] and audit.validate(b, t) == []
    ids_a = {i for i, _, _ in audit.citations(a, t)}
    ids_b = {i for i, _, _ in audit.citations(b, t)}
    assert ids_a == ids_b == audit.expected_citations(t)
    f = _facts(t)
    for fid in CONFIG_BOUND:
        assert f[fid]["config"] in ids_a


def test_the_live_repeat_failure_now_fails_the_note_that_skipped_the_configurations(tables):
    """Run 2 cited the configurations of the two widest spreads; run 1 did not.
    A run-1 style note is now rejected, so both accepted runs cite them."""
    t = tables[CELLS[0]]
    f = _facts(t)
    run2 = compliant_note(t, 0)
    run1 = run2
    for fid in ("spread_ttft_widest", "spread_tpot_widest"):
        cfg = f[fid]["config"]
        run1 = _without_config(run1, fid, cfg, f[cfg]["display"])
    assert {f["spread_ttft_widest"]["config"], f["spread_tpot_widest"]["config"]} == {
        "config_b1_p2049_o128", "config_b8_p7681_o128"}
    assert audit.validate(run2, t) == []
    missing = {p.token for p in audit.validate(run1, t) if "belongs to one" in p.reason}
    assert missing == {"spread_ttft_widest", "spread_tpot_widest"}


def test_the_instructions_state_the_citation_set_rules():
    text = w.INSTRUCTIONS
    assert "spread_ttft_widest and spread_tpot_widest whenever the table has them" in text
    assert 'Some facts carry a "config" field' in text
    assert "cite the configuration fact it names in the same sentence" in text
    assert "Cite nothing beyond the required ids and the configuration facts they name" \
        in text
    assert "no per-configuration figure" in text and "every note on a cell cites the same" \
        in text
    assert "illustrate a point, such as one" not in text  # the old invitation is gone


# --------------------------------------------------------------------------
# Only the expected citation set may be cited
# --------------------------------------------------------------------------


def _add_sentence(note, sentence):
    anchor = "\n\n## What the run does not show"
    assert anchor in note
    return note.replace(anchor, f" {sentence}{anchor}", 1)


def _outside(t):
    return [x["id"] for x in t["facts"] if x["id"] not in audit.expected_citations(t)]


def _extra_reason(fid):
    return (f"{fid} is not in the expected citation set (the required facts and the "
            "configurations they name); the appendix covers every per-configuration "
            "figure")


@pytest.mark.parametrize("cell", CELLS)
def test_one_extra_per_configuration_citation_is_rejected(cell, tables):
    t = tables[cell]
    f = _facts(t)
    note = compliant_note(t)
    assert audit.validate(note, t) == []
    expected = audit.expected_citations(t)
    configs = [x["id"] for x in t["facts"] if x["id"].startswith("config_")]
    # A configuration the note does not already cite, and its median TTFT.
    cfg = next(c for c in configs[len(configs) // 2:] if c not in expected)
    fid = "ttft_median_" + cfg[len("config_"):]
    assert fid not in expected
    bad = _add_sentence(note, f"For example, it is {f[fid]['display']} [{fid}].")
    [p] = audit.validate(bad, t)  # that citation and nothing else
    assert p.token == fid and p.reason == _extra_reason(fid)
    assert "appendix covers every per-configuration figure" in p.reason
    assert bad.splitlines()[p.line - 1][p.col - 1:].startswith(f"[{fid}]")
    # The same note, rendered, is rejected by --validate's path too.
    md = audit.render(bad, t, model="m", generated="2026-01-01")
    assert fid in [x.token for x in audit.validate_text(md, t)]


@pytest.mark.parametrize("cell", CELLS)
def test_every_fact_outside_the_expected_set_is_rejected_when_cited(cell, tables):
    t = tables[cell]
    f = _facts(t)
    note = compliant_note(t)
    outside = _outside(t)
    # Per-configuration figures, other configurations, and the remaining labels.
    assert any(i.startswith("tpot_max_") for i in outside)
    assert any(i.startswith("config_") for i in outside)
    assert {"label_precision", "label_source", "schema", "batch_sizes"} <= set(outside)
    for fid in outside:
        bad = _add_sentence(note, f"Also {f[fid]['display']} [{fid}].")
        problems = audit.validate(bad, t)
        assert [p.token for p in problems] == [fid], (fid, reasons(problems))


@pytest.mark.parametrize("cell", CELLS)
def test_every_expected_id_may_be_cited_again(cell, tables):
    t = tables[cell]
    f = _facts(t)
    note = compliant_note(t)
    for fid in sorted(audit.expected_citations(t)):
        cite = f"{f[fid]['display']} [{fid}]"
        if f[fid].get("config"):
            cfg = f[fid]["config"]
            cite += f" at {f[cfg]['display']} [{cfg}]"
        if f[fid]["kind"] == "absent":
            continue  # its place is the absent-facts section, checked elsewhere
        bad = _add_sentence(note, f"Again, {cite}.")
        assert audit.validate(bad, t) == [], (fid, reasons(audit.validate(bad, t)))


def test_an_unknown_id_is_reported_once_and_not_as_outside_the_set(tables):
    t = tables[CELLS[0]]
    bad = _add_sentence(compliant_note(t), "Also [no_such_fact].")
    [p] = audit.validate(bad, t)
    assert p.reason == "not a fact id in the table"


def test_the_instructions_say_the_citation_set_is_enforced():
    text = w.INSTRUCTIONS
    rule = text.index("Cite nothing beyond the required ids")
    assert "The validator enforces this" in text[rule:]
    assert "rejects any citation outside that set" in text[rule:]


# --------------------------------------------------------------------------
# Context the note may not cite, stated in the tool-written header
# --------------------------------------------------------------------------

HEADER_ROWS = {"schema": "schema", "source": "label_source", "precision": "label_precision",
               "batch sizes": "batch_sizes", "prompt tokens": "prompt_tokens",
               "output tokens": "output_tokens"}
_ROW_RE = re.compile(r'^\| ([a-z ]+) \| \[(.*)\]\(([^ )]+)#L(\d+) "([a-z_]+)"\) \|$')


def _header_block(md):
    return md[:md.index(audit._HEADER_END)].splitlines()


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("base", [None, BASE])
def test_the_header_states_the_context_rows_from_the_facts(cell, base, tables):
    t = tables[cell]
    f = _facts(t)
    md = audit.render(compliant_note(t), t, model="m", generated="2026-01-01",
                      link_base=base)
    rows = {}
    for ln in _header_block(md):
        m = _ROW_RE.match(ln)
        if m:
            rows[m.group(1)] = m.groups()[1:]
    assert set(rows) == set(HEADER_ROWS)
    for label, fid in HEADER_ROWS.items():
        text, target, line, title = rows[label]
        fact = f[fid]
        assert (text, title, int(line)) == (fact["display"], fid, fact["lines"][0])
        assert target == (f"{base}/{fact['file']}" if base else fact["file"])
        assert _resolve_any(fact), fid  # the display is what the source says
    assert rows["precision"][1].endswith("manifest.json")
    # Stated by the tool, so the note itself does not cite them.
    for fid in HEADER_ROWS.values():
        assert fid not in audit.expected_citations(t)
        assert f"[{fid}]" not in compliant_note(t)
    assert audit.validate_text(md, t) == []


def _header_tamperings(t, md):
    f = _facts(t)
    out = {}
    for label, fid in HEADER_ROWS.items():
        row = next(ln for ln in _header_block(md) if ln.startswith(f"| {label} |"))
        d = f[fid]["display"]
        line = f[fid]["lines"][0]
        out[(label, "changed display")] = md.replace(row, row.replace(f"[{d}]", f"[{d}x]", 1))
        out[(label, "moved link")] = md.replace(row, row.replace(f"#L{line} ", "#L999 ", 1))
        out[(label, "relabeled id")] = md.replace(row, row.replace(f'"{fid}"', '"schema_x"'))
        out[(label, "local path")] = md.replace(row, row.replace("](", "](../../", 1))
        out[(label, "removed")] = md.replace(row + "\n", "", 1)
        out[(label, "duplicated")] = md.replace(row, row + "\n" + row, 1)
    return out


@pytest.mark.parametrize("cell", CELLS)
def test_a_tampered_header_row_is_rejected(cell, tables):
    t = tables[cell]
    md = _rendered(t)
    assert audit.validate_text(md, t) == []
    for (label, kind), bad in _header_tamperings(t, md).items():
        assert bad != md, (label, kind)
        problems = audit.validate_text(bad, t)
        mine = [p for p in problems if f"{label} row" in p.reason]
        assert problems == mine and len(mine) == 1, (label, kind, reasons(problems))
        if kind in ("removed", "duplicated"):
            assert mine[0].reason == f"header must have exactly one {label} row"
        else:
            assert "does not match the facts table" in mine[0].reason
            assert bad.splitlines()[mine[0].line - 1].startswith(f"| {label} |")


def test_header_rows_follow_the_link_base(tables):
    t = tables[CELLS[0]]
    md = audit.render(compliant_note(t), t, model="m", generated="d", link_base=BASE)
    # Name another base in the header: the context rows no longer match it.
    bad = md.replace(f"| link base | `{BASE}` |", "| link base | repository root |", 1)
    labels = {p.reason.split(" row")[0].removeprefix("header ")
              for p in audit.validate_text(bad, t) if " row " in p.reason}
    assert labels == set(HEADER_ROWS)


def test_header_rows_escape_markdown_in_a_display():
    t = audit.extract(CELLS[0])
    for x in t["facts"]:
        if x["id"] == "label_precision":
            x["display"] = "bf16 | [odd]"
    row = next(r for r in audit.header_fact_rows(t) if r.startswith("| precision |"))
    assert r"[bf16 \| \[odd\]](" in row


def test_the_instructions_say_the_header_states_the_context():
    text = w.INSTRUCTIONS
    at = text.index("The tool writes a header above your note")
    rule = text[at:at + 300]
    for word in ("schema", "source", "precision", "batch sizes", "prompt tokens",
                 "output tokens", "Do not restate them"):
        assert word in rule, word
