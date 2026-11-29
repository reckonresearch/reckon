"""The prose half of `berth audit`: one model call, checked before it is kept.

The model receives the facts table and the instructions below, and nothing
else from the repository. Its reply is passed to the validator in
berth.audit. A rejected reply is never repaired. It is retried once with the
validator's errors appended to the instructions, and if the second reply is
also rejected the command fails.

The client library is the `audit` extra and is imported inside the function
that calls the model, so importing this module needs nothing beyond the
standard library.

Sampling. The task specified temperature 0. The current model rejects
`temperature`, `top_p` and `top_k` with a 400, and so does every model under
the API version the SDK sends (2026-10-21), so no sampling parameter is sent.
Determinism of the prose is not what makes the note trustworthy; the
validator is, and it accepts only figures the extractor computed.
"""

import json
import os

from berth.audit import (
    EXIT_MODEL,
    EXIT_NO_EXTRA,
    EXIT_NO_KEY,
    EXIT_REJECTED,
    HEADINGS,
    MAX_WORDS,
    NUMBER_WORDS,
    UNVERIFIED,
    validate,
)

# Confirmed against the provider's models overview on 2026-11-28, which names
# Claude Opus 5.5 (`claude-opus-5-5`) as the starting model for most
# workloads. BERTH_AUDIT_MODEL overrides it.
DEFAULT_MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000
INSTALL_HINT = "berth audit needs the audit extra: pip install 'berth-placement[audit]'"

INSTRUCTIONS = f"""\
You write a short audit note on one measured cell of an inference benchmark \
corpus. The reader is a person deciding whether to trust the run. The user \
message is the facts table for that cell, as JSON. It is the only source you \
have. Each fact has an id, a kind (record, derived, label or absent), a \
display string, a unit, and a description in "what".

Before you write anything, know this rule, which the validator enforces \
without exception: never spell a number as a word, and never count items in \
prose. Every figure in \
the note must come from the table as a cited display string, and a count you \
make yourself is a figure the table did not supply. These words are rejected \
wherever they appear, in any case: {", ".join(NUMBER_WORDS)}. Write "The \
records do not show the following." and not "The records do not show three \
things." The word "one" is allowed.

The note is a reading of the cell, not a listing of it. State what was \
measured and on what: the record count, the silicon, the model, and how the \
silicon identity was established. Give the range of the cell using the four \
summary facts (summary_ttft_median_low, summary_ttft_median_high, \
summary_tpot_median_low, summary_tpot_median_high); their "what" text says \
which configuration each comes from, and each names its config fact. Say \
plainly what the records do not show. Say where the note stops, citing the \
source hash. Do not list configurations: the tool appends a table of every \
configuration after your note. If the table holds absent_repeats, no \
configuration was measured twice, and the note must not claim the repeats \
agree.

Write at most {MAX_WORDS} words in three sections, each introduced by a \
Markdown heading of the form "## <title>", with these titles exactly and in \
this order: {HEADINGS[0]}, {HEADINGS[1]}, {HEADINGS[2]}.

Rules:
- Every figure must be written exactly as its display string and followed at \
once by its fact id in square brackets, for example: <display> [<id>]. No \
formatting, unit or punctuation between the display string and the bracket.
- Do no arithmetic. State no figure that is not in the table. Do not write \
numbers as words. Do not compute a ratio or a percentage yourself.
- Where you first write the word "median", state in that same sentence how \
many records each configuration holds, citing records_per_config_min, and \
records_per_config_max as well when it is in "required". The validator \
rejects a note whose first "median" sentence lacks it.
- Any statement about agreement between repeated records (how close, \
consistent, stable, noisy or repeatable they are) must cite spread_ttft_widest \
or spread_tpot_widest, whichever metric it is about. These are the widest \
relative spreads in the cell, and each names its configuration. A spread at \
one configuration you picked does not show agreement anywhere else.
- A statement about all configurations may not rest on one example. Support \
it with a summary fact, a spread fact or records_per_config_min and \
records_per_config_max, never with a single configuration's figure.
- Any digit anywhere in the note must be part of a cited display string or of \
a bracketed fact id. This includes names: write the silicon and model names \
only as cited display strings. The digits in a fact's "what" text are not \
citable; to name a configuration, cite its config fact.
- Cite every id in "required" at least once. The required ids include \
spread_ttft_widest and spread_tpot_widest whenever the table has them.
- Some facts carry a "config" field: the summary facts, the spread facts, and \
records_per_config_min and records_per_config_max when the count differs \
between configurations. Wherever you cite such a fact, cite the configuration \
fact it names in the same sentence. The validator rejects a citation without \
it and names the missing id.
- Cite nothing beyond the required ids and the configuration facts they name. \
In particular, cite no other configuration fact and no per-configuration \
figure (ids beginning ttft_ or tpot_), even to illustrate a point, so that \
every note on a cell cites the same facts. The appended table covers the rest. \
The validator enforces this: it rejects any citation outside that set and \
names the id. The other facts in the table are context, not citations.
- The tool writes a header above your note that already states the schema, \
the source, the precision, the batch sizes, the prompt tokens and the output \
tokens, each linked to its source line. Do not restate them.
- Cite every fact of kind "absent" inside {HEADINGS[1]}.
- Anything you believe but cannot support from the table goes under a fourth \
heading, "## {UNVERIFIED}", placed last, as sentences with no digits at all.
- No other headings, no preamble before the first heading, no closing remarks.
"""


class MissingExtra(Exception):
    pass


class ModelError(Exception):
    pass


class MissingKey(ModelError):
    pass


class Rejected(Exception):
    """Every attempt failed. Carries the last raw reply, unedited, for diagnosis."""

    def __init__(self, problems, attempts, text="", model_id=""):
        super().__init__(f"note rejected after {attempts} attempts")
        self.problems = problems
        self.attempts = attempts
        self.text = text
        self.model_id = model_id


def request_for(table, errors=None):
    """The system text and the user text. The user text is the table, only."""
    system = INSTRUCTIONS
    if errors:
        system += ("\nYour previous note was rejected by the validator for these "
                   "reasons. Write a new note that avoids every one of them:\n"
                   + "\n".join(f"- {e}" for e in errors) + "\n")
    # Compact: the same table as --facts-only prints, without the indentation,
    # which roughly halves what the call costs.
    user = json.dumps(table, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return system, user


def anthropic_call(model):
    """A callable (system, user) -> (text, model_id) backed by the API.

    Raises MissingExtra when the extra is not installed and MissingKey when
    no key is set. Both are checked before any request is made.
    """
    try:
        import anthropic
    except ImportError:
        raise MissingExtra(INSTALL_HINT) from None
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise MissingKey("berth audit needs ANTHROPIC_API_KEY set to call the model")
    client = anthropic.Anthropic(api_key=key)

    def call(system, user):
        try:
            resp = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIConnectionError as e:
            raise ModelError(f"could not reach the API: {e}") from None
        except anthropic.APIStatusError as e:
            raise ModelError(f"API error {e.status_code}: {e.message}") from None
        if resp.stop_reason == "refusal":
            raise ModelError("the model declined to write the note")
        if resp.stop_reason == "max_tokens":
            raise ModelError("the reply was cut off at max_tokens")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return text, resp.model

    return call


def write(table, call, *, retries=1):
    """Ask for a note and return (note, model_id) once one passes validation.

    `call` takes (system, user) and returns (text, model_id). Tests pass a
    stub; the command passes anthropic_call(model).
    """
    errors = None
    problems, text, model_id = [], "", ""
    attempts = retries + 1
    for _ in range(attempts):
        system, user = request_for(table, errors)
        text, model_id = call(system, user)
        problems = validate(text, table)
        if not problems:
            return text, model_id
        errors = [str(p) for p in problems]
    raise Rejected(problems, attempts, text, model_id)


REJECTED_MARK = "REJECTED, not a valid note"


def rejected_report(exc, table):
    """The text --save-rejected writes: a marked, unrepaired record of a failure.

    The first line marks it as rejected, so nobody mistakes it for a note, and
    it fails --validate whether or not --raw is passed.
    """
    lines = [REJECTED_MARK,
             f"cell: {table['cell']}",
             f"model: {exc.model_id}",
             f"attempts: {exc.attempts}",
             "",
             "validator problems on the last attempt (line:column in the reply below):",
             *[f"  {p}" for p in exc.problems],
             "",
             f"last model reply (attempt {exc.attempts}), unedited:",
             "",
             exc.text]
    return "\n".join(lines).rstrip("\n") + "\n"


def resolve_model():
    return os.environ.get("BERTH_AUDIT_MODEL") or DEFAULT_MODEL


def exit_code_for(exc):
    if isinstance(exc, MissingExtra):
        return EXIT_NO_EXTRA
    if isinstance(exc, MissingKey):
        return EXIT_NO_KEY
    if isinstance(exc, Rejected):
        return EXIT_REJECTED
    return EXIT_MODEL
