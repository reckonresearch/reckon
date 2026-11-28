"""berth audit: the facts table, the validator, and the model call around them.

The claim under test is narrow. A note that passes the validator holds no
figure the extractor did not compute from a published record, and says what
the records do not show. Every test here runs with no network and without
the audit extra; the model is a stub.
"""

import ast
import builtins
import json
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


def _facts(t):
    return {f["id"]: f for f in t["facts"]}


def compliant_note(t, variant=0):
    """A reply that follows the instructions, as a well-behaved model would."""
    f = _facts(t)

    def c(i):
        return f"{f[i]['display']} [{i}]"

    ttft = [i for i in t["required"] if i.startswith("ttft_median_")]
    tpot = [i for i in t["required"] if i.startswith("tpot_median_")]
    absent = [x["id"] for x in t["facts"] if x["kind"] == "absent"]
    if variant == 0:
        intro = (f"The cell holds {c('record_count')} at {c('schema')} from "
                 f"{c('label_silicon')} running {c('label_model')} in "
                 f"{c('label_precision')}. Records are {c('label_source')}; silicon "
                 f"is {c('label_silicon_provenance')}. Batch sizes {c('batch_sizes')}, "
                 f"prompts {c('prompt_tokens')}, outputs {c('output_tokens')}.")
        stops = (f"It covers the file whose source hash was {c('label_raw_md5')} "
                 f"and no other run, silicon or serving setting.")
        unverified = "Time to first token seems to grow with prompt length here."
    else:
        intro = (f"{c('label_model')} on {c('label_silicon')} "
                 f"({c('label_silicon_provenance')}, {c('label_source')}): "
                 f"{c('record_count')}, {c('schema')}, precision {c('label_precision')}, "
                 f"batch {c('batch_sizes')}, {c('prompt_tokens')} in, "
                 f"{c('output_tokens')} out.")
        stops = f"Nothing beyond the run with hash {c('label_raw_md5')}."
        unverified = "Larger batches look slower per token."
    parts = [
        "## What the run shows", "", intro, "",
        "Median TTFT by configuration: " + ", ".join(c(i) for i in ttft) + ".", "",
        "Median TPOT by configuration: " + ", ".join(c(i) for i in tpot) + ".", "",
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
            number, unit = fact["display"].split(" ")
            assert unit == "ms" and fact["unit"] == "ms"
            assert float(number) == float(f"{m:.3g}"), (fact["id"], number, m)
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
    medians = {i for i in ids if "_median_" in i}
    assert set(t["required"]) == absent | medians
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


# --------------------------------------------------------------------------
# A note that follows the instructions
# --------------------------------------------------------------------------


def _resolve(fact):
    """Recompute a cited fact from the lines it names, nothing else."""
    lines = (ROOT / fact["file"]).read_text().splitlines()
    picked = [lines[n - 1] for n in fact["lines"]]
    fid = fact["id"]
    if fact["kind"] == "derived":
        metric, stat = fid.split("_")[:2]
        key = {"ttft": "measured_ttft_ms", "tpot": "measured_tpot_ms"}[metric]
        vals = [json.loads(x)[key] for x in picked]
        v = {"median": statistics.median, "min": min, "max": max}[stat](vals)
        return float(fact["display"].split()[0]) == float(f"{v:.3g}")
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
    fid = [i for i in t["required"] if "_median_" in i][k]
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
    meds = [i for i in t["required"] if i.startswith("ttft_median_")]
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


def test_a_neighbouring_digit_cannot_extend_a_cited_figure(tables):
    t = tables[CELLS[0]]
    f = _facts(t)
    fid = t["required"][-1]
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
    fid = t["required"][-1]
    assert (f"{f[fid]['display']} [{fid}]({f[fid]['file']}#L{f[fid]['lines'][0]}) "
            f"(measured)") in md
    assert "[absent_power](data/measured/a100-80g_llama3-8b.jsonl#L1)." in md
    assert audit.validate_text(md, t) == []


def test_a_tampered_rendered_note_is_rejected(tables):
    t = tables[CELLS[0]]
    md = audit.render(compliant_note(t), t, model="m", generated="2026-01-01")
    f = _facts(t)
    fid = t["required"][-1]
    good = f"({f[fid]['file']}#L{f[fid]['lines'][0]})"
    assert "link must point" in reasons(
        audit.validate_text(md.replace(good, "(elsewhere.jsonl#L9)", 1), t))
    assert "missing provenance" in reasons(
        audit.validate_text(md.replace(good + " (measured)", good, 1), t))


def test_validate_command(tables, tmp_path, capsys):
    t = tables[CELLS[0]]
    facts = tmp_path / "facts.json"
    facts.write_text(audit.dumps(t))
    note = tmp_path / "note.md"
    note.write_text(compliant_note(t))
    with pytest.raises(SystemExit) as e:
        main(["audit", "--validate", str(note), "--facts", str(facts)])
    assert e.value.code == 0
    note.write_text(compliant_note(t).replace("## Where this stops",
                                              "About 412 ms.\n\n## Where this stops"))
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        main(["audit", "--validate", str(note), "--facts", str(facts)])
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
    monkeypatch.delitem(sys.modules, "berth.audit_writer", raising=False)
    import importlib
    mod = importlib.import_module("berth.audit_writer")
    with pytest.raises(mod.MissingExtra):
        mod.anthropic_call("m")


def test_no_em_dashes_in_the_feature():
    for p in ("berth/audit.py", "berth/audit_writer.py", "tests/test_audit.py",
              "docs/audit.md"):
        assert chr(0x2014) not in (ROOT / p).read_text(), p
