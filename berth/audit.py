"""berth audit: a one-page note on one measured cell, checkable line by line.

Three parts. The extractor reads one cell file and its manifest entry and
builds a facts table: every figure the note may use, already rounded, with
the file and line numbers it came from. The validator takes a note and the
table and rejects the note unless every figure in it is a cited table entry
written exactly as the table writes it. The renderer turns a validated note
into Markdown whose citations link to their source lines, between a header
and an appendix of every configuration that the tool writes and the
validator checks against the table.

The model that writes the prose lives in berth.audit_writer, behind the
`audit` extra. Nothing here calls a model or the network, and nothing here
imports anything outside the standard library. The table describes measured
records only: it reads no estimate, no calibration and no fitted parameter.
"""

import json
import re
import statistics
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

# Exit codes for `berth audit`. Argparse already owns 2 for a usage error.
EXIT_OK = 0
EXIT_REJECTED = 1
EXIT_USAGE = 2
EXIT_NO_EXTRA = 3
EXIT_NO_KEY = 4
EXIT_MODEL = 5

HEADINGS = ("What the run shows", "What the run does not show", "Where this stops")
UNVERIFIED = "Unverified"
MAX_WORDS = 300

# The default corpus, for a cell given by name. A path given on the command
# line is resolved against its own directory instead.
_REPO = Path(__file__).resolve().parent.parent
DEFAULT_MEASURED = Path("data") / "measured"

# Spelled-out numbers. The task's rule is about digits, but "sixty records" or
# "twice as fast" is a figure the table did not supply, and a rule that only
# looks at digits lets it through. Kept to words that are figures in every
# reading; ordinals are left out because "second" is also a unit, and "one"
# because "one configuration" and "no one" are ordinary prose.
NUMBER_WORDS = tuple((
    "zero two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty "
    "thirty forty fifty sixty seventy eighty ninety hundred hundreds thousand "
    "thousands million millions billion dozen dozens half halves twice double "
    "doubled triple tripled quadruple percent percentage"
).split())
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.IGNORECASE)

_CITE_RE = re.compile(r"\[([^\[\]\n]*)\]")
_MEDIAN_RE = re.compile(r"\bmedians?\b", re.IGNORECASE)
# Where a sentence ends: terminal punctuation then whitespace, a blank line,
# or a line break before a heading or a list item.
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s)|\n[ \t]*\n|\n(?=[ \t]*(?:#|[-*+][ \t]|\d+[.)][ \t]))")
RECORDS_PER_CONFIG = ("records_per_config_min", "records_per_config_max")
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)[ \t]*#*[ \t]*$")
_HEADER_START = "<!-- berth-audit:header"
_HEADER_END = "<!-- /berth-audit:header -->"
_APPENDIX_START = "<!-- berth-audit:appendix"
_APPENDIX_END = "<!-- /berth-audit:appendix -->"
APPENDIX_TITLE = "Every configuration"


class AuditError(Exception):
    """A cell that cannot be resolved or a corpus that contradicts itself."""


# --------------------------------------------------------------------------
# Part 1. Extractor
# --------------------------------------------------------------------------


def sig3(x):
    """Round to three significant figures and write without an exponent.

    Rounds the exact binary value half to even, which is what "%.3g" does, so
    an independent check written with the format operator agrees with it.
    """
    d = Decimal(float(x))
    if d == 0:
        return "0"
    exp = d.adjusted()
    r = d.quantize(Decimal(1).scaleb(exp - 2), rounding=ROUND_HALF_EVEN)
    if r.adjusted() > exp:  # 9.996 rounds up to 10.0, one more digit than asked
        r = d.quantize(Decimal(1).scaleb(exp - 1), rounding=ROUND_HALF_EVEN)
    return format(r, "f")


def fmt_ms(ms):
    """A timing in milliseconds as (display, unit).

    Three significant figures, trailing zeros kept: 12.0 ms, 185 ms. A value
    that is 1000 ms or more once rounded is shown in seconds instead, 1.72 s or
    11.0 s, because "11000 ms" hides that only three of its figures are
    significant. Deciding on the rounded value means 999.6 ms is 1.00 s, not
    a four-figure "1000 ms".
    """
    shown = sig3(ms)
    if Decimal(shown) >= 1000:
        return f"{sig3(ms / 1000)} s", "s"
    return f"{shown} ms", "ms"


def _manifest_path_for(cell_path):
    return cell_path.parent / "manifest.json"


def resolve_cell(cell, measured_dir=None):
    """A path to a cell file, or a cell name looked up in manifest.json.

    Returns (cell_path, manifest_path, manifest_entry).
    """
    p = Path(cell)
    if p.exists() or len(p.parts) > 1:
        if not p.is_file():
            raise AuditError(f"no cell file at {p}")
        manifest = _manifest_path_for(p)
        name = p.name
    else:
        candidates = ([Path(measured_dir)] if measured_dir else
                      [DEFAULT_MEASURED, _REPO / DEFAULT_MEASURED])
        manifest = next((c / "manifest.json" for c in candidates
                         if (c / "manifest.json").is_file()), None)
        if manifest is None:
            raise AuditError(
                f"no manifest.json under {', '.join(str(c) for c in candidates)}")
        name = cell if cell.endswith(".jsonl") else f"{cell}.jsonl"
        p = None
    if not manifest.is_file():
        raise AuditError(f"no manifest.json beside {p}")
    entries = json.loads(manifest.read_text())
    matches = [e for e in entries if Path(e["file"]).name == name]
    if not matches:
        known = ", ".join(Path(e["file"]).stem for e in entries)
        raise AuditError(f"no manifest entry for {name}. known cells: {known}")
    entry = matches[0]
    if p is None:
        p = manifest.parent / name
        if not p.is_file():
            raise AuditError(f"manifest names {entry['file']} but {p} does not exist")
    return p, manifest, entry


def _manifest_lines(manifest_text, file_value, key):
    """Line numbers (1-based) of `key` inside the entry for `file_value`."""
    lines = manifest_text.splitlines()
    anchor = f'"file": {json.dumps(file_value)}'
    start = next((i for i, ln in enumerate(lines) if anchor in ln), None)
    if start is None:
        raise AuditError(f"manifest entry for {file_value} not found by line")
    # The entry runs to the next "file" key or the end of the file.
    end = next((i for i in range(start + 1, len(lines)) if '"file":' in lines[i]),
               len(lines))
    for i in range(start, end):
        if lines[i].lstrip().startswith(f'"{key}":'):
            j = i
            if lines[i].rstrip().endswith("["):
                while j < end and not lines[j].strip().startswith("]"):
                    j += 1
            return list(range(i + 1, j + 2))
    raise AuditError(f"manifest entry for {file_value} has no {key}")


def _fact(id_, kind, display, unit, file, lines, provenance, what):
    return {"id": id_, "kind": kind, "display": display, "unit": unit,
            "file": file, "lines": lines, "provenance": provenance, "what": what}


def _one(records, key, cell_file):
    values = {r[key] for r in records}
    if len(values) != 1:
        raise AuditError(f"{cell_file}: {key} is not uniform: {sorted(map(str, values))}")
    return values.pop()


def extract(cell, measured_dir=None):
    """Build the facts table for one cell. Deterministic: same input, same bytes."""
    cell_path, manifest_path, entry = resolve_cell(cell, measured_dir)
    cell_file = entry["file"]
    manifest_file = str(Path(cell_file).parent / "manifest.json")
    raw_lines = cell_path.read_text().splitlines()
    records = []  # (line_number, record)
    for i, ln in enumerate(raw_lines, start=1):
        if ln.strip():
            records.append((i, json.loads(ln)))
    if not records:
        raise AuditError(f"{cell_file} holds no records")
    recs = [r for _, r in records]
    every = [i for i, _ in records]

    source = _one(recs, "source", cell_file)
    silicon_prov = _one(recs, "silicon_provenance", cell_file)
    silicon = _one(recs, "silicon", cell_file)
    model = _one(recs, "model_name", cell_file)
    schema = _one(recs, "schema", cell_file)
    # The manifest and the records must agree before either is quoted.
    for k_rec, k_man, v in (("source", "source", source),
                            ("silicon_provenance", "silicon_provenance", silicon_prov),
                            ("silicon", "silicon", silicon), ("model_name", "model", model),
                            ("schema", "schema_out", schema)):
        if entry.get(k_man) != v:
            raise AuditError(f"{cell_file}: record {k_rec}={v!r} but manifest "
                             f"{k_man}={entry.get(k_man)!r}")
    if entry.get("n") != len(recs):
        raise AuditError(f"{cell_file}: {len(recs)} records but manifest n={entry.get('n')}")

    facts = []
    facts.append(_fact("record_count", "record", f"{len(recs)} records", "records",
                       cell_file, every, source, "number of records in the cell file"))
    facts.append(_fact("schema", "record", f"schema {schema}", "", cell_file, every,
                       source, "record schema number"))
    batches = sorted({r["batch"] for r in recs})
    prompts = sorted({r["avg_prompt_tokens"] for r in recs})
    outputs = sorted({r["avg_output_tokens"] for r in recs})
    facts.append(_fact("batch_sizes", "record", ", ".join(map(str, batches)), "",
                       cell_file, every, source, "distinct batch sizes"))
    facts.append(_fact("prompt_tokens", "record", ", ".join(map(str, prompts)) + " tokens",
                       "tokens", cell_file, every, source,
                       "distinct avg_prompt_tokens values"))
    facts.append(_fact("output_tokens", "record", ", ".join(map(str, outputs)) + " tokens",
                       "tokens", cell_file, every, source,
                       "distinct avg_output_tokens values"))

    groups = {}
    for i, r in records:
        groups.setdefault((r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"]),
                          []).append((i, r))
    medians = {"ttft": [], "tpot": []}  # (exact median, fact id, config id)
    per_config = []  # (config id, lines, records, {metric: (min, max, median)})
    for (b, p, o) in sorted(groups):
        rows = groups[(b, p, o)]
        lines = [i for i, _ in rows]
        suffix = f"b{b}_p{p}_o{o}"
        desc = f"batch {b}, {p} prompt tokens, {o} output tokens"
        facts.append(_fact(f"config_{suffix}", "record", desc, "", cell_file, lines,
                           source, f"one configuration, {len(rows)} records"))
        stats = {}
        per_config.append((f"config_{suffix}", lines, len(rows), stats))
        for metric, key in (("ttft", "measured_ttft_ms"), ("tpot", "measured_tpot_ms")):
            vals = [r[key] for _, r in rows]
            stats[metric] = (min(vals), max(vals), statistics.median(vals))
            for stat, fn in (("median", statistics.median), ("min", min), ("max", max)):
                fid = f"{metric}_{stat}_{suffix}"
                display, unit = fmt_ms(fn(vals))
                facts.append(_fact(fid, "derived", display, unit, cell_file,
                                   lines, source,
                                   f"{stat} of {key} over the records at {desc}"))
            medians[metric].append((statistics.median(vals), f"{metric}_median_{suffix}",
                                    f"config_{suffix}"))

    by_id = {f["id"]: f for f in facts}

    # How many records stand behind each median, and how far repeated records
    # at one configuration disagree. A note that says the repeats agree must
    # cite the widest spread in the cell, not one example. Ties go to the
    # first configuration in batch, prompt, output order.
    uniform = len({c[2] for c in per_config}) == 1
    for end, pick, word in (("min", min, "fewest"), ("max", max, "most")):
        cfg, lines, n, _ = pick(per_config, key=lambda c: c[2])
        where = ("the same at every configuration" if uniform else
                 f"{word} records at any one configuration, at {by_id[cfg]['display']}")
        fact = _fact(f"records_per_config_{end}", "derived",
                     f"{n} record" + ("" if n == 1 else "s"), "records", cell_file, lines,
                     source, f"records per configuration, {where}; each median, minimum "
                     "and maximum is taken over one configuration's records")
        if not uniform:
            # Only a count that differs between configurations belongs to one.
            fact["config"] = cfg
        facts.append(fact)
    rpc_ids = ["records_per_config_min"] + ([] if uniform else ["records_per_config_max"])
    repeated = [c for c in per_config if c[2] >= 2]
    spread_ids = []
    if repeated:
        for metric, key in (("ttft", "measured_ttft_ms"), ("tpot", "measured_tpot_ms")):
            def rel(c, metric=metric):
                lo, hi, med = c[3][metric]
                return (hi - lo) / med if med else 0.0
            best = max(repeated, key=rel)
            cfg, lines = best[0], best[1]
            fact = _fact(f"spread_{metric}_widest", "derived",
                         f"{sig3(rel(best) * 100)}%", "%", cell_file, lines, source,
                         f"widest relative spread of {key} between repeated records at "
                         f"one configuration, (maximum - minimum) / median, across every "
                         f"configuration with more than one record; it is at "
                         f"{by_id[cfg]['display']}")
            fact["config"] = cfg
            facts.append(fact)
            spread_ids.append(fact["id"])

    # The range of the cell, chosen here so the model never compares figures.
    # Chosen on the exact medians, not the rounded displays; a tie goes to the
    # first configuration in batch, prompt, output order.
    summary_ids = []
    for metric, name in (("ttft", "TTFT"), ("tpot", "TPOT")):
        ranked = medians[metric]
        for end, pick in (("low", min), ("high", max)):
            value, median_id, config_id = pick(ranked, key=lambda m: m[0])
            m = by_id[median_id]
            fid = f"summary_{metric}_median_{end}"
            word = "lowest" if end == "low" else "highest"
            fact = _fact(fid, "derived", m["display"], m["unit"], cell_file, m["lines"],
                         source, f"{word} median {name} across configurations, at "
                         f"{by_id[config_id]['display']}")
            fact["config"] = config_id
            fact["selects"] = median_id
            facts.append(fact)
            summary_ids.append(fid)

    manifest_text = manifest_path.read_text()
    precision = "; ".join(entry["precision"])
    facts += [
        _fact("label_source", "label", source, "", cell_file, every, source,
              "the source field on every record"),
        _fact("label_silicon", "label", silicon, "", cell_file, every, silicon_prov,
              "the silicon field on every record"),
        _fact("label_model", "label", model, "", cell_file, every, source,
              "the model_name field on every record"),
        _fact("label_silicon_provenance", "label", silicon_prov, "", cell_file, every,
              silicon_prov, "how the silicon identity was established"),
        _fact("label_precision", "label", precision, "", manifest_file,
              _manifest_lines(manifest_text, cell_file, "precision"), "manifest",
              "numeric precision as the manifest states it"),
        _fact("label_raw_md5", "label", entry["raw_md5"], "", manifest_file,
              _manifest_lines(manifest_text, cell_file, "raw_md5"), "manifest",
              "md5 of the source file before migration to this schema"),
    ]

    absent = []
    if all(r.get("power_w") is None for r in recs):
        absent.append(("absent_power", "power draw was not recorded",
                       "power_w is null on every record"))
    absent.append(("absent_quality", "output quality was not recorded",
                   "no field in the records holds output quality"))
    absent.append(("absent_per_request", "per-request timing was not recorded",
                   "each record holds aggregate timings, not a per-request distribution"))
    if silicon_prov != "captured":
        absent.append(("absent_device_identity",
                       "device identity was not captured on the machine",
                       f"silicon_provenance is {silicon_prov}, not captured"))
    if not repeated:
        absent.append(("absent_repeats", "no configuration was measured more than once",
                       "every configuration holds a single record, so no spread "
                       "between repeated records can be computed"))
    if any("assumed" in p for p in entry["precision"]):
        absent.append(("absent_precision", "precision was not recorded by the run",
                       "the manifest marks the precision as assumed"))
    for fid, display, what in absent:
        facts.append(_fact(fid, "absent", display, "", cell_file, every, "", what))

    # Required: what the records lack, the range, the repeats behind it, and
    # what was measured. With the configuration facts these name (see
    # expected_citations), this is every fact a note should cite, so two
    # notes on one cell cite the same set.
    required = ([fid for fid, _, _ in absent] + summary_ids + spread_ids + rpc_ids
                + ["record_count", "label_silicon", "label_model",
                   "label_silicon_provenance", "label_raw_md5"])
    return {
        "cell": Path(cell_file).stem,
        "file": cell_file,
        "manifest": manifest_file,
        "raw_md5": entry["raw_md5"],
        "facts": facts,
        "required": required,
    }


def expected_citations(table):
    """The ids a note following the instructions cites: required, plus the
    configuration fact of every required fact that names one."""
    facts = {f["id"]: f for f in table["facts"]}
    out = set(table["required"])
    return out | {facts[i]["config"] for i in out if facts[i].get("config")}


def dumps(table):
    """The canonical serialization. Two runs on one cell give the same bytes."""
    return json.dumps(table, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# --------------------------------------------------------------------------
# Part 3. Validator
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    line: int     # 1-based; 0 when the problem is an absence, not a token
    col: int      # 1-based; 0 likewise
    token: str
    reason: str

    def __str__(self):
        where = f"{self.line}:{self.col}" if self.line else "note"
        return f"{where}: {self.token!r}: {self.reason}"


def _has_numeral(s):
    return any(ch.isnumeric() for ch in s)


def _is_numeral(ch):
    # isnumeric covers ASCII digits plus fractions, superscripts, full-width
    # and other scripts, so none of them is a way around the rule.
    return ch.isnumeric() or unicodedata.category(ch) == "Nd"


def _pos(text, offset):
    line = text.count("\n", 0, offset) + 1
    col = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, col


def _sections(note):
    """Headings in order, as (title, start_offset_of_heading, body_start)."""
    out = []
    offset = 0
    for ln in note.splitlines(keepends=True):
        m = _HEADING_RE.match(ln.rstrip("\r\n"))
        if m:
            out.append((m.group(1).strip(), offset, offset + len(ln)))
        offset += len(ln)
    return out


def citations(note, table):
    """Every bracketed citation that names a fact: (id, start, end)."""
    ids = {f["id"] for f in table["facts"]}
    return [(m.group(1), m.start(), m.end()) for m in _CITE_RE.finditer(note)
            if m.group(1) in ids]


def validate(note, table):
    """Return the list of problems. An empty list means the note is accepted.

    Never repairs anything. A note either holds only figures the table
    supplies, cited and written as the table writes them, or it is rejected.
    """
    facts = {f["id"]: f for f in table["facts"]}
    problems = []
    covered = [False] * len(note)

    def cover(a, b):
        for k in range(a, b):
            covered[k] = True

    # Citations. A figure fact must be written exactly as its display string,
    # then at most one space, then the bracketed id.
    cited = []  # (id, start)
    for m in _CITE_RE.finditer(note):
        fid = m.group(1)
        cover(m.start(), m.end())
        if fid not in facts:
            problems.append(Problem(*_pos(note, m.start()), m.group(0),
                                    "not a fact id in the table"))
            continue
        cited.append((fid, m.start()))
        display = facts[fid]["display"]
        before = note[:m.start()]
        gap = 1 if before.endswith(" ") else 0
        start = m.start() - gap - len(display)
        ok = (start >= 0 and note[start:m.start() - gap] == display
              and (start == 0 or not (note[start - 1].isalnum()
                                      or note[start - 1] in ".,-_+")))
        if ok:
            cover(start, m.end())
        elif _has_numeral(display):
            # Show what the note wrote in front of the id, up to the last
            # space-separated stretch the length of the display.
            shown = before[-(len(display) + gap):] if before else ""
            problems.append(Problem(
                *_pos(note, max(start, 0)), shown + m.group(0),
                f"figure does not match {fid}, whose display is {display!r}"))

    # Any numeral outside a cited value or a bracketed id.
    i = 0
    while i < len(note):
        if _is_numeral(note[i]):
            j = i
            while j < len(note) and (_is_numeral(note[j]) or
                                     (note[j] in ".," and j + 1 < len(note)
                                      and _is_numeral(note[j + 1]))):
                j += 1
            if not all(covered[i:j]):
                problems.append(Problem(*_pos(note, i), note[i:j],
                                        "figure not supplied by a cited fact"))
            i = j
        else:
            i += 1

    for m in _NUMBER_WORD_RE.finditer(note):
        if not all(covered[m.start():m.end()]):
            problems.append(Problem(*_pos(note, m.start()), m.group(0),
                                    "number written as a word; use a cited display string"))

    # Headings: the three required, in order, once each; Unverified optional
    # and last; nothing else.
    secs = _sections(note)
    titles = [t for t, _, _ in secs]
    for t, off, _ in secs:
        if t not in HEADINGS and t != UNVERIFIED:
            problems.append(Problem(*_pos(note, off), t, "heading not allowed in a note"))
    for t in HEADINGS + (UNVERIFIED,):
        if titles.count(t) > 1:
            problems.append(Problem(0, 0, t, "heading appears more than once"))
    present = [t for t in titles if t in HEADINGS]
    if present != list(HEADINGS):
        missing = [t for t in HEADINGS if t not in titles]
        problems.append(Problem(0, 0, " / ".join(present) or "(none)",
                                f"required headings must appear in order: "
                                f"{' / '.join(HEADINGS)}"
                                + (f"; missing {', '.join(missing)}" if missing else "")))
    if UNVERIFIED in titles and titles[-1] != UNVERIFIED:
        problems.append(Problem(0, 0, UNVERIFIED, "Unverified must be the last section"))
    if secs and note[:secs[0][1]].strip():
        problems.append(Problem(1, 1, note[:secs[0][1]].strip()[:40],
                                "text before the first heading"))

    def span(title):
        for k, (t, _, body) in enumerate(secs):
            if t == title:
                end = secs[k + 1][1] if k + 1 < len(secs) else len(note)
                return body, end
        return None

    cited_ids = {fid for fid, _ in cited}
    for fid in table["required"]:
        if fid not in cited_ids:
            problems.append(Problem(0, 0, fid, "required fact is not cited"))

    problems += _median_rule(note, table, facts, cited)
    problems += _config_rule(note, facts, cited)
    problems += _citation_set_rule(note, table, cited)

    dns = span(HEADINGS[1])
    for f in table["facts"]:
        if f["kind"] != "absent":
            continue
        inside = dns and any(fid == f["id"] and dns[0] <= at < dns[1] for fid, at in cited)
        if not inside:
            problems.append(Problem(0, 0, f["id"],
                                    f"absent fact must be cited under {HEADINGS[1]}"))

    unv = span(UNVERIFIED)
    if unv:
        k = unv[0]
        while k < unv[1]:
            if _is_numeral(note[k]):
                j = k
                while j < unv[1] and _is_numeral(note[j]):
                    j += 1
                problems.append(Problem(*_pos(note, k), note[k:j],
                                        "Unverified must contain no digits"))
                k = j
            else:
                k += 1

    words = word_count(note)
    if words > MAX_WORDS:
        problems.append(Problem(0, 0, f"{words} words", f"body exceeds {MAX_WORDS} words"))

    problems.sort(key=lambda p: (p.line == 0, p.line, p.col, p.reason))
    return problems


def _sentence(note, at):
    """(start, end) of the sentence that holds offset `at`."""
    start, end = 0, len(note)
    for m in _SENTENCE_END_RE.finditer(note):
        if m.end() <= at:
            start = m.end()
        elif m.start() >= at:
            end = m.end()
            break
    return start, end


def _citation_set_rule(note, table, cited):
    """Only the expected citation set may be cited.

    The required facts and the configurations they name are every fact a
    note needs. Anything else, a per-configuration median for example, is a
    choice that differs from run to run, and the appendix already prints
    every per-configuration figure. So two accepted notes on one cell cite
    the same facts however they are worded.
    """
    allowed = expected_citations(table)
    return [Problem(*_pos(note, at), fid,
                    f"{fid} is not in the expected citation set (the required facts "
                    "and the configurations they name); the appendix covers every "
                    "per-configuration figure")
            for fid, at in cited if fid not in allowed]


def _config_rule(note, facts, cited):
    """A cited fact that belongs to one configuration must name it.

    Summary facts, spread facts and a non-uniform records-per-configuration
    fact carry a `config` field. Each citation of one needs that
    configuration fact cited in the same sentence, so the reader sees where
    the figure comes from and every note names the same configurations.
    """
    out = []
    for fid, at in cited:
        cfg = facts[fid].get("config")
        if not cfg:
            continue
        a, b = _sentence(note, at)
        if not any(c == cfg and a <= pos < b for c, pos in cited):
            out.append(Problem(*_pos(note, at), fid,
                               f"{fid} belongs to one configuration: cite {cfg} in "
                               "the same sentence"))
    return out


def _median_rule(note, table, facts, cited):
    """The first use of the word median must say how many records it is over.

    A median of two records is not a median of fifty, and the reader cannot
    tell which without the count. The sentence that first says "median" must
    cite records_per_config_min, and records_per_config_max too when the two
    differ. The word inside a bracketed id does not count.
    """
    if not all(i in facts for i in RECORDS_PER_CONFIG):
        return []
    brackets = [(m.start(), m.end()) for m in _CITE_RE.finditer(note)]
    first = next((m for m in _MEDIAN_RE.finditer(note)
                  if not any(a <= m.start() < b for a, b in brackets)), None)
    if first is None:
        return []
    lo, hi = RECORDS_PER_CONFIG
    need = [lo] if facts[lo]["display"] == facts[hi]["display"] else [lo, hi]
    a, b = _sentence(note, first.start())
    here = {fid for fid, at in cited if a <= at < b}
    if len(need) == 1 and here & set(RECORDS_PER_CONFIG):
        return []
    missing = [i for i in need if i not in here]
    if not missing:
        return []
    what = " or ".join(RECORDS_PER_CONFIG) if len(need) == 1 else " and ".join(missing)
    return [Problem(*_pos(note, first.start()), first.group(0),
                    "the first sentence that says median must state the records per "
                    f"configuration: cite {what} in it")]


def word_count(note):
    """Whitespace-separated words, headings included, citation brackets not.

    A bracketed id is a reference rather than prose, and counting it would
    spend a third of the budget on the identifiers the note is required to
    carry. Markdown markers with no letter or digit (#, -, *) are not words.
    """
    stripped = _CITE_RE.sub(" ", note)
    return sum(1 for w in stripped.split() if any(ch.isalnum() for ch in w))


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def _link(fact, link_base=None):
    """A source link: the repository-relative path and first line.

    Never relative to where the note is written, so a note moved or written
    outside the repository does not encode the local folder layout. With a
    link base, such as a blob URL at a commit, the path is appended to it.
    """
    target = f"{Path(fact['file']).as_posix()}#L{fact['lines'][0]}"
    return f"{link_base.rstrip('/')}/{target}" if link_base else target


def check_link_base(link_base):
    """None if usable as a link prefix, else the reason it is not."""
    if not link_base or not link_base.rstrip("/"):
        return "--link-base must not be empty"
    bad = sorted({ch for ch in link_base if ch.isspace() or ch in '()<>"`|[]'})
    if bad:
        return f"--link-base must not contain {' '.join(map(repr, bad))}"
    return None


_CONFIG_ID_RE = re.compile(r"^config_b(\d+)_p(\d+)_o(\d+)$")
_LINK_BASE_RE = re.compile(r"^\| link base \| (?:`([^`]*)`|repository root) \|$")


def _link_base_row(link_base):
    return (f"| link base | `{link_base.rstrip('/')}` |" if link_base
            else "| link base | repository root |")


# Context the note may not cite, stated by the tool instead: (row label, fact id).
HEADER_FACTS = (("schema", "schema"), ("source", "label_source"),
                ("precision", "label_precision"), ("batch sizes", "batch_sizes"),
                ("prompt tokens", "prompt_tokens"), ("output tokens", "output_tokens"))


def _md_text(text):
    """Text safe inside a link label in a table cell."""
    return re.sub(r"([\\\[\]|])", r"\\\1", text)


def header_fact_rows(table, link_base=None):
    """The header rows for HEADER_FACTS: each fact's display string, linked to
    its first source line with the fact id as the link title, as in the
    appendix."""
    facts = {f["id"]: f for f in table["facts"]}
    return [f'| {label} | [{_md_text(facts[fid]["display"])}]'
            f'({_link(facts[fid], link_base)} "{fid}") |'
            for label, fid in HEADER_FACTS]


def _header(table, model, generated, link_base=None):
    where = (f"Links are prefixed with `{link_base.rstrip('/')}`." if link_base
             else "Links are relative to the repository root.")
    return [
        f"{_HEADER_START} written by berth, not by the model -->",
        f"# Audit note: {table['cell']}",
        "",
        "| | |",
        "| --- | --- |",
        f"| cell | `{table['cell']}` |",
        f"| file | `{table['file']}` |",
        f"| raw_md5 | `{table['raw_md5']}` |",
        f"| model | `{model}` |",
        f"| generated | {generated} |",
        _link_base_row(link_base),
        *header_fact_rows(table, link_base),
        "",
        "Every figure in the body is a cited row of the facts table, written exactly "
        f"as the table writes it. Each link opens the first source line. {where} "
        f"Reproduce the table with `berth audit {table['cell']} --facts-only`.",
        _HEADER_END,
    ]


def appendix(table, *, link_base=None):
    """The tool-written table of every configuration, as Markdown lines.

    One row per configuration: batch, prompt tokens, output tokens, median
    TTFT and median TPOT. Each figure is a fact's display string (or, for the
    first three columns, a number taken from the configuration fact) linked to
    the first source line, with the fact id as the link title.
    """
    facts = {f["id"]: f for f in table["facts"]}

    def cell(text, fact):
        return f'[{text}]({_link(fact, link_base)} "{fact["id"]}")'

    rows, provs = [], set()
    for f in table["facts"]:
        m = _CONFIG_ID_RE.match(f["id"])
        if not m:
            continue
        suffix = f["id"][len("config_"):]
        ttft, tpot = facts[f"ttft_median_{suffix}"], facts[f"tpot_median_{suffix}"]
        provs |= {f["provenance"], ttft["provenance"], tpot["provenance"]}
        rows.append("| " + " | ".join([cell(m.group(1), f), cell(m.group(2), f),
                                       cell(m.group(3), f), cell(ttft["display"], ttft),
                                       cell(tpot["display"], tpot)]) + " |")
    return [
        f"{_APPENDIX_START} written by berth, not by the model -->",
        f"## {APPENDIX_TITLE}",
        "",
        "One row per configuration, from the facts table. Each figure links to the "
        "first source line of its configuration; hover a link for its fact id. "
        f"Provenance of every figure in this table: {', '.join(sorted(provs))}.",
        "",
        "| batch | prompt tokens | output tokens | median TTFT | median TPOT |",
        "| ---: | ---: | ---: | ---: | ---: |",
        *rows,
        _APPENDIX_END,
    ]


def render(note, table, *, model, generated, link_base=None):
    """Markdown for a validated note: header, linked body, appendix.

    The header and the appendix are written here, not by the model. Each
    citation in the body becomes a link to its source file and first line,
    and each figure carries the provenance label of the fact it came from.
    Links are repository-relative, or prefixed with link_base.
    """
    facts = {f["id"]: f for f in table["facts"]}

    def sub(m):
        fid = m.group(1)
        if fid not in facts:
            return m.group(0)
        f = facts[fid]
        out = f"[{fid}]({_link(f, link_base)})"
        if f["provenance"]:
            out += f" ({f['provenance']})"
        return out

    body = _CITE_RE.sub(sub, note.strip())
    return "\n".join([*_header(table, model, generated, link_base), "", body, "",
                      *appendix(table, link_base=link_base)]) + "\n"


def _block(text, start, end, name, problems):
    """(start, end) offsets of a marked block, or None when it is absent."""
    a = text.find(start)
    if a < 0:
        return None
    b = text.find(end, a)
    if b < 0:
        problems.append(Problem(*_pos(text, a), name, f"{name} block is not closed"))
        return a, len(text)
    return a, b + len(end)


def unrender(text, table, *, raw=False):
    """Recover the model's body from a rendered note, and check what the tool wrote.

    A rendered note is what a reader sees, so it is checked as well as the
    body: the header must name this cell, the appendix must be exactly the one
    the facts table produces, every link must point at its fact's file and
    first line under the link base the header names, and every provenance
    label must be the fact's own. With
    raw=True a note with neither block is accepted as a bare model reply;
    otherwise their absence is itself a problem, so deleting both cannot pass a
    tampered note off as a raw one.
    """
    facts = {f["id"]: f for f in table["facts"]}
    problems = []
    link_base = None
    head = _block(text, _HEADER_START, _HEADER_END, "header", problems)
    appx = _block(text, _APPENDIX_START, _APPENDIX_END, "appendix", problems)
    if not head and not appx and not raw:
        problems.append(Problem(0, 0, "header and appendix",
                                "not a rendered note: header and appendix are missing. "
                                "Use --raw to check a bare model reply"))
    if head and not appx:
        problems.append(Problem(0, 0, APPENDIX_TITLE,
                                "appendix is missing; a rendered note must carry it"))
    if appx and not head:
        problems.append(Problem(0, 0, "header",
                                "header is missing; a rendered note must carry it"))
    if head:
        if text[:head[0]].strip():
            problems.append(Problem(1, 1, text[:head[0]].strip()[:40],
                                    "text before the header"))
        block = text[head[0]:head[1]].splitlines()
        for want in _header(table, "", "")[5:8]:  # cell, file, raw_md5
            if want not in block:
                problems.append(Problem(*_pos(text, head[0]), want,
                                        "header does not match the facts table"))
        bases = [m for m in map(_LINK_BASE_RE.match, block) if m]
        if len(bases) != 1:
            problems.append(Problem(*_pos(text, head[0]), "| link base |",
                                    "header must name the link base exactly once"))
        else:
            link_base = bases[0].group(1)
        # The context rows: each label exactly once, exactly as the table
        # writes it under the link base the header names.
        for (label, _), want in zip(HEADER_FACTS, header_fact_rows(table, link_base),
                                    strict=True):
            rows = [(k, ln) for k, ln in enumerate(block) if ln.startswith(f"| {label} |")]
            line0 = _pos(text, head[0])[0]
            if len(rows) != 1:
                problems.append(Problem(line0, 1, f"| {label} |",
                                        f"header must have exactly one {label} row"))
            elif rows[0][1] != want:
                problems.append(Problem(line0 + rows[0][0], 1, rows[0][1][:80],
                                        f"header {label} row does not match the facts "
                                        f"table; expected {want!r}"))
    if appx:
        if text[appx[1]:].strip():
            problems.append(Problem(*_pos(text, appx[1]), text[appx[1]:].strip()[:40],
                                    "text after the appendix"))
        raw_lines = text[appx[0]:appx[1]].splitlines()
        got, want = raw_lines, appendix(table, link_base=link_base)
        first_line = _pos(text, appx[0])[0]
        for k in range(max(len(got), len(want))):
            if k >= len(got) or k >= len(want) or got[k] != want[k]:
                col, shown = 1, "(end of appendix)"
                if k < len(raw_lines):
                    shown = raw_lines[k][:80]
                    if k < len(want):
                        # Point at the first table cell that differs.
                        gc, wc = got[k].split(" | "), want[k].split(" | ")
                        rc = raw_lines[k].split(" | ")
                        j = next((j for j in range(min(len(gc), len(wc)))
                                  if gc[j] != wc[j]), 0)
                        if len(rc) == len(gc):
                            col = len(" | ".join(rc[:j])) + (3 if j else 0) + 1
                            shown = rc[j][:80]
                problems.append(Problem(first_line + k, col, shown,
                                        "appendix does not match the facts table"))
                break

    text = text[head[1] if head else 0:appx[0] if appx else len(text)].strip("\n")
    link_re = re.compile(r"\[([^\[\]\n]*)\]\(([^()\s]*)\)")
    out, last = [], 0
    for m in link_re.finditer(text):
        fid, target = m.group(1), m.group(2)
        f = facts.get(fid)
        if f is None:
            continue
        want = _link(f, link_base)
        if target != want:
            problems.append(Problem(0, 0, m.group(0), f"link must point at {want}"))
        end = m.end()
        label = f" ({f['provenance']})"
        if f["provenance"]:
            if text.startswith(label, end):
                end += len(label)
            else:
                problems.append(Problem(0, 0, m.group(0),
                                        f"missing provenance label{label}"))
        out.append(text[last:m.start()])
        out.append(f"[{fid}]")
        last = end
    out.append(text[last:])
    return "".join(out), problems


def validate_text(text, table, *, raw=False):
    """Validate a rendered note, or with raw=True a bare model reply.

    The digit rules and the word limit apply to the model's body only. The
    header and appendix are checked against the facts table instead.
    """
    note, problems = unrender(text, table, raw=raw)
    return problems + validate(note, table)
