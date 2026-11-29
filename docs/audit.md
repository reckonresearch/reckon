# berth audit

`berth audit` writes a one-page note on one measured cell in `data/measured`.
A model writes the prose. The tool decides which figures the prose may
contain, and rejects any note that holds a figure no run produced or that
leaves out what the run did not check. The tool, not the model, appends a
table of every configuration.

It reads published records only. It does not run, place, route or proxy
inference, and it does not read the estimator, its calibration, or anything
fitted. The note describes measured records and nothing else.

```
berth audit <cell>                               write a note (needs the audit extra and a key)
berth audit <cell> --out PATH                    write the note to PATH
berth audit <cell> --link-base URL               prefix every source link with URL
berth audit <cell> --save-rejected PATH          on a final rejection, keep the last reply
berth audit <cell> --facts-only                  print the facts table
berth audit --validate NOTE --facts FACTS        check a rendered note
berth audit --validate NOTE --facts FACTS --raw  check a bare model reply
```

`<cell>` is a cell name from `data/measured/manifest.json`, such as
`a100-80g_llama3-8b`, or a path to a cell file with its `manifest.json`
beside it. `--facts-only` and `--validate` need no extra and no network.

## The three parts

### 1. Extractor (`berth/audit.py`, standard library only)

Reads the cell file and its manifest entry and builds a facts table. Every
fact has:

| field | meaning |
| --- | --- |
| `id` | a short stable identifier, such as `ttft_median_b8_p2049_o128` |
| `kind` | `record`, `derived`, `label` or `absent` |
| `display` | the exact string the note must use |
| `unit` | `ms`, `s`, `%`, `tokens`, `records` or empty |
| `file`, `lines` | the source file and the 1-based line numbers the fact comes from |
| `provenance` | `measured` for figures from the records, the record's `silicon_provenance` for the silicon identity, `manifest` for manifest metadata, empty for absent facts |
| `what` | a plain description, for the model and the reader |

Summary facts also carry `config`, the id of the configuration fact they
come from, and `selects`, the id of the median they select. The
records-per-configuration and spread facts carry `config` too.

The facts:

- **Record facts.** The record count, the schema number, the distinct batch
  sizes, the distinct prompt and output token counts, and one `config_*`
  fact per configuration so a note can name a configuration.
- **Derived facts.** For each configuration (batch, prompt tokens, output
  tokens): the median, minimum and maximum of `measured_ttft_ms` and of
  `measured_tpot_ms`, with every input line listed. The extractor computes
  them. The model does no arithmetic.
- **Summary facts.** The lowest and the highest median TTFT across
  configurations, and the lowest and the highest median TPOT:
  `summary_ttft_median_low`, `summary_ttft_median_high`,
  `summary_tpot_median_low` and `summary_tpot_median_high`. Each has the
  display string and source lines of the median it selects. The extractor
  chooses them on the exact medians, not the rounded displays, and a tie goes
  to the first configuration in batch, prompt, output order. The model does
  no comparison.
- **Repeat facts.** How many records stand behind each median, and how far
  repeated records disagree. `records_per_config_min` and
  `records_per_config_max` are the fewest and the most records at any one
  configuration in the cell. `spread_ttft_widest` and `spread_tpot_widest`
  are the widest relative spread between repeated records, (maximum -
  minimum) / median at one configuration, over every configuration with more
  than one record, shown as a percentage with three significant figures. Each
  names its configuration in `config` and in its description. A tie goes to
  the first configuration. A cell where no configuration has more than one
  record gets the absent fact `absent_repeats` and no spread facts.
- **Label facts.** `source`, `silicon`, `model_name` and `silicon_provenance`
  from the records; `precision` and `raw_md5` from the manifest. The extractor
  refuses a cell whose records and manifest disagree on source, silicon,
  model, silicon provenance, schema or record count.
- **Absent facts.** What the records cannot show: power draw when `power_w`
  is null on every line, output quality (no field records it), per-request
  timing (each record holds aggregate timings), device identity when
  `silicon_provenance` is not `captured`, precision when the manifest marks
  it as assumed, and repeats (`absent_repeats`) when no configuration was
  measured more than once.

**Display format.** Timings have three significant figures, and trailing
zeros are kept so all three are always visible: `12.0 ms`, `185 ms`. A value
of 1000 ms or more is shown in seconds: `1.72 s`, `11.0 s`. The rule is
applied after rounding, so 999.6 ms is shown as `1.00 s`, not as a
four-figure `1000 ms`.

**Required facts.** `required` lists every absent fact, the four summary
facts, `spread_ttft_widest` and `spread_tpot_widest` when the cell has them,
`records_per_config_min` (and `records_per_config_max` when the count
differs between configurations), `record_count`, `label_silicon`,
`label_model`, `label_silicon_provenance` and `label_raw_md5`. Two runs on
one cell print byte-identical tables.

**Configuration-bound facts.** A fact that belongs to one configuration
carries a `config` field: the summary facts, the spread facts, and the
records-per-configuration facts when the count is not the same everywhere.
A uniform count belongs to every configuration, so it carries none.

**The expected citation set.** The required ids plus the configuration fact
named by each required fact that has one. `audit.expected_citations(table)`
returns it. The validator accepts no citation outside this set (rule 10), and
rules 3 and 9 make it cite all of it, so two accepted notes on one cell cite
the same facts however they are worded. The other facts stay in the table as
context, and the tool states them itself: the per-configuration figures in
the appendix, and `schema`, `label_source`, `label_precision`,
`batch_sizes`, `prompt_tokens` and `output_tokens` as rows of the header
(see "The rendered note"). The model may read them but not cite them.

### 2. Writer (`berth/audit_writer.py`, behind the `audit` extra)

```
pip install 'berth-placement[audit]'
export ANTHROPIC_API_KEY=...
berth audit a100-80g_llama3-8b --out note.md
```

The model is `claude-opus-5-5` unless `BERTH_AUDIT_MODEL` names another.
The request carries the instructions as the system prompt and the facts table
as the only user message. Nothing else from the repository is sent.

The instructions describe the note as a short reading of the cell for a
person deciding whether to trust the run. It should state what was measured
and on what, give the range using the summary facts, say plainly what the
records do not show, and say where the note stops. It must not list
configurations, because the tool appends every one.

The instructions tell the model to cite every required id, to cite the
configuration fact of every configuration-bound fact in the same sentence,
and to cite nothing beyond those: no other configuration fact and no
per-configuration figure (ids beginning `ttft_` or `tpot_`), even to
illustrate a point. The instructions say the validator enforces all three
(rules 3, 9 and 10 below). They also say the header already states the
schema, source, precision, batch sizes, prompt tokens and output tokens, so
the note should not restate them. That last point is advice: a restatement
in words passes, and one with a digit in it is rejected by rule 1 like any
other figure the note does not cite.

The instructions also set three rules about repeated records:

- The sentence that first uses the word "median" must say how many records
  each configuration holds, citing `records_per_config_min`, and
  `records_per_config_max` too when the two displays differ. The validator
  enforces this (rule 8 below).
- A statement about agreement between repeated records, such as how close,
  consistent, stable or repeatable they are, must cite `spread_ttft_widest`
  or `spread_tpot_widest`. A spread at one configuration the model picked
  shows nothing about the others.
- A statement about all configurations may not rest on one example. It needs
  a summary fact, a spread fact or the records-per-configuration facts.

The last two are instructions only. The validator does not detect a claim of
agreement or a claim about all configurations, because doing that reliably
would mean reading meaning from prose. See "What this does not establish".

Before any other instruction about content, the instructions state the rule
that a spelled-out count breaks: never spell a number as a word, and never
count items in prose. They list every rejected word (the same list the
validator uses, see rule 2 below) and give an example: write "The records do
not show the following." and not "The records do not show three things."

The note has at most 300 words in three sections titled exactly **What the
run shows**, **What the run does not show** and **Where this stops**. Every
figure must be written as its display string, followed at once by its fact
id in square brackets. No arithmetic, no figure that is not in the table,
and every required id cited. Anything the model believes but cannot support
goes under a fourth heading, **Unverified**, with no digits.

No sampling parameter is sent. The current model rejects `temperature`,
`top_p` and `top_k`, and so does every model under the API version the SDK
sends. The prose can therefore differ between runs. The figures cannot,
because the validator accepts only figures from the table.

The client library is imported inside the function that makes the call. Without
the extra, `berth audit <cell>` prints one line naming the install command and
exits 3. Without a key it exits 4 before making any request.

### 3. Validator (`berth/audit.py`, standard library only)

These rules apply to the model's body only. A body is rejected unless all of
them hold:

1. Every run of digits sits inside a cited value or inside a bracketed fact
   id. A cited value is the fact's display string, then at most one space,
   then `[id]`. The id must exist and the text must equal the display
   exactly. A digit directly before the display (so `1185 ms` cannot pass as
   `185 ms`) breaks the match. Unicode digits, fractions and superscripts
   count as digits.
2. No number is written as a word. This goes beyond the digit rule, because
   "twice as fast" is a figure the table did not supply. The rejected words
   are: zero, two to twenty, thirty to ninety by tens, hundred(s),
   thousand(s), million(s), billion, dozen(s), half, halves, twice, double,
   doubled, triple, tripled, quadruple, percent and percentage. "One" is
   allowed, because "one configuration" and "no one" are ordinary prose.
3. Every id in `required` is cited at least once.
4. Every absent fact is cited inside **What the run does not show**.
5. **Unverified**, if present, is last and contains no digits at all,
   bracketed ids included.
6. The three required headings are present, once each and in order. No other
   heading and no text before the first one.
7. The body is at most 300 words. Words are whitespace-separated tokens that
   contain a letter or digit, headings included. Bracketed ids are
   references, not prose, and do not count.
8. The sentence holding the first "median" or "medians" (any case) cites
   `records_per_config_min` or `records_per_config_max`, and both when their
   displays differ. The word inside a bracketed id, such as
   `[summary_ttft_median_low]`, does not count. A sentence ends at `.`, `!`
   or `?` followed by whitespace, at a blank line, or at a line break before
   a heading or a list item. A note that never writes the word is not held to
   this rule.
9. Every citation of a configuration-bound fact has that fact's
   configuration cited in the same sentence, with sentences delimited as in
   rule 8. Each citation is checked, not only the first. The message names
   the missing id, for example `'spread_ttft_widest': spread_ttft_widest
   belongs to one configuration: cite config_b1_p2049_o128 in the same
   sentence`.
10. Every citation of a fact in the table is in the expected citation set.
    Anything else, such as a per-configuration median, another configuration
    or a label outside the required set, is rejected at its position with a
    message naming the id: `'ttft_median_b8_p2049_o128':
    ttft_median_b8_p2049_o128 is not in the expected citation set (the
    required facts and the configurations they name); the appendix covers
    every per-configuration figure`. An id that is not in the table at all
    gets rule 1's "not a fact id in the table" instead.

On rejection the command prints each offending token with its line and
column, and exits 1. It never repairs a note. When writing, one retry is
allowed with the validator's errors appended to the instructions. If the
second note also fails, no note is written and the command exits 1.

### Keeping a rejected reply

`--save-rejected PATH` keeps the evidence of a final failure without letting
it pass as a note. When the last attempt is rejected, the tool writes to PATH:

```
REJECTED, not a valid note
cell: a100-80g_llama3-8b
model: <model identifier the API reported>
attempts: 2

validator problems on the last attempt (line:column in the reply below):
  9:11: 'three': number written as a word; use a cited display string

last model reply (attempt 2), unedited:

## What the run shows
...
```

The reply is the model's last reply exactly as received, not repaired. The
first line means the file fails `--validate` with or without `--raw`. Nothing
is written to PATH when a note is written (even when the first attempt was
rejected and the retry passed), or when no model was called because the extra
or the key is missing. PATH must differ from `--out`, and the option is a
usage error with `--facts-only` or `--validate`.

## The rendered note

On success the tool writes Markdown in three parts:

- **Header**, between `<!-- berth-audit:header -->` markers: the cell, the
  file, the manifest `raw_md5`, the model identifier the API reported, the
  generation date, the link base, and six context rows: schema, source,
  precision, batch sizes, prompt tokens and output tokens. Each context row
  is its fact's display string linked to the fact's first source line, with
  the fact id as the link title, as in the appendix. Precision links to the
  manifest, the others to the cell file. For `a100-80g_llama3-8b`:

  ```
  | schema | [schema 5](data/measured/a100-80g_llama3-8b.jsonl#L1 "schema") |
  | source | [measured](data/measured/a100-80g_llama3-8b.jsonl#L1 "label_source") |
  | precision | [bf16](data/measured/manifest.json#L10 "label_precision") |
  | batch sizes | [1, 4, 8, 16, 32](data/measured/a100-80g_llama3-8b.jsonl#L1 "batch_sizes") |
  | prompt tokens | [513, 2049, 7681 tokens](data/measured/a100-80g_llama3-8b.jsonl#L1 "prompt_tokens") |
  | output tokens | [128, 256 tokens](data/measured/a100-80g_llama3-8b.jsonl#L1 "output_tokens") |
  ```
- **Body**, the model's note. Each fact id links to its source file and first
  line, and is followed by the fact's provenance label.
- **Appendix**, between `<!-- berth-audit:appendix -->` markers, titled
  "Every configuration". One row per configuration with batch, prompt tokens,
  output tokens, median TTFT and median TPOT. Each figure links to its first
  source line, with the fact id as the link title. The header and appendix
  are written by the tool, so the word limit and the digit rules don't apply
  to them.

**Links.** Every source link is the repository-relative path of the fact's
file and its first line, such as `data/measured/a100-80g_llama3-8b.jsonl#L4`,
wherever the note is written. A note written outside the repository does not
link back through the local folder layout. `--link-base URL` prefixes every
link with URL, for example
`https://github.com/<owner>/<repo>/blob/<commit>`, so the links open the
records at that commit. The header records the choice as `| link base |
repository root |` or `` | link base | `URL` | ``. A trailing slash on URL is
dropped. URL must not be empty and must not contain whitespace or any of
``( ) < > " ` | [ ]``. The option is a usage error with `--facts-only` or
`--validate`.

By default `--validate` expects a rendered note. It reads the link base from
the header, regenerates the appendix from the facts table under that base
and requires an exact match. A changed figure, a deleted, added or reordered row, a moved link or a
changed id is rejected, and so is text after the appendix. A note with the
appendix removed is rejected. A note with both the header and the appendix
removed is also rejected, so stripping them can't pass a tampered note off as
a raw one. The header must name this cell, file and `raw_md5`, and name the
link base exactly once. It must hold each context row exactly once, equal to
the row the facts table produces under that link base: a changed display, a
moved or local link, a changed id, a missing or a duplicated row is rejected
with the row's label and line. Every link in the body must be exactly its fact's
file and first line under that base, so a path relative to some output
folder is rejected. Every provenance label must be the fact's own.

`--raw` checks a bare model reply, with no header and no appendix, against
the body rules. Line and column positions for body problems refer to the
body with the links taken out again.

## Exit codes

| code | meaning |
| --- | --- |
| 0 | note written, table printed, or note accepted |
| 1 | note rejected |
| 2 | usage error, or a cell that cannot be resolved |
| 3 | the `audit` extra is not installed |
| 4 | `ANTHROPIC_API_KEY` is not set |
| 5 | the API call failed, was declined, or was cut off |

## A rejected note, worked through

This example starts from a model reply that passes for
`a100-80g_llama3-8b`. Four plants were made:

- Line 5, `11.0 s [summary_ttft_median_high]` changed to `11.1 s
  [summary_ttft_median_high]`.
- Line 9, a new sentence: `The worst request took about 3500 ms.`
- The citation `Power draw was not recorded [absent_power].` deleted.
- Line 21, under Unverified: `Time to first token seems to grow roughly 17x
  with prompt length here.`

```
$ berth audit a100-80g_llama3-8b --facts-only > facts.json
$ berth audit --validate rejected-example.md --facts facts.json --raw
5:218: '11.1 s [summary_ttft_median_high]': figure does not match summary_ttft_median_high, whose display is '11.0 s'
5:218: '11.1': figure not supplied by a cited fact
9:30: '3500': figure not supplied by a cited fact
21:43: '17': Unverified must contain no digits
21:43: '17': figure not supplied by a cited fact
note: 'absent_power': absent fact must be cited under What the run does not show
note: 'absent_power': required fact is not cited
rejected: 7 problem(s) in rejected-example.md
$ echo $?
1
```

The changed digit fails twice: the cited text no longer equals the display,
so the digits it holds are no longer covered by a citation. `3500` has no
citation at all. `17x` breaks two rules at once. The deleted power citation
fails the required list and the absent-fact rule. A note that fixes only
some of these is still rejected.

A rendered note whose appendix was edited, here with the median TTFT for
batch 8, 2049 prompt tokens, 128 output tokens changed from `1.10 s` to
`1.01 s`:

```
$ berth audit --validate tampered-appendix.md --facts facts.json
63:224: '[1.01 s](data/measured/a100-80g_llama3-8b.jsonl#L4 "ttft_median_b8_p2049_o128")': appendix does not match the facts table
rejected: 1 problem(s) in tampered-appendix.md
```

## What this does not establish

The validator proves that each figure in an accepted note is a value the
extractor computed from the lines it names. It does not prove that the prose
around a figure describes it correctly. A sentence can attach a real median
to the wrong claim. The links let a reader check each one against its source
line, and that check is the reader's to make.

In particular, the rules on agreement between repeated records and on claims
about all configurations are given to the model but not enforced. A note
that says the repeats agree closely while citing one configuration's minimum
and maximum, as long as it cites the required spread facts somewhere else,
passes the validator. The spread facts make the honest statement available
and required. They do not make the dishonest one impossible. Equal cited sets
across runs are enforced. Equal prose is not, and neither is the order or
the number of times each fact is cited.

## Tests

`tests/test_audit.py` runs with no network and without the extra; the model
is a stub. For all seven cells it recomputes every median, the four summary
facts, the records per configuration and the widest spreads from the raw
lines. It also passes a compliant note for each cell and checks that the
appendix holds every configuration. It rejects 20 of 20 planted false figures
across five kinds of plant, and eleven kinds of tampering with a rendered
note. On all seven cells, with and without a link base, it checks that the
header's context rows equal the facts' display strings and source lines,
and it rejects six kinds of tampering with each row. For the exit criterion it plants one false figure (`7.77 ms`) in 20
positions across every section of a compliant note and checks that each
plant is rejected at its own line and column, as a bare reply and as a
rendered note. It checks that links stay repository-relative when the note
is written outside the repository, that `--link-base` prefixes every link,
and that a link that disagrees with the header's link base is rejected. It
checks the median rule on all seven cells, and on synthetic cells where the
records per configuration differ and where no configuration repeats. It
checks that the spread facts are required when they exist, that every
configuration-bound fact without its configuration in the same sentence is
rejected by name (including when the configuration is moved to another
sentence, and on a second citation), and that two differently worded
compliant notes on each cell cite equal id sets, equal to the expected
citation set. It reproduces the live repeat failure: a note that leaves out
the configurations of the two widest spreads is rejected. On all seven
cells it adds one extra per-configuration citation to a compliant note and
checks that exactly that citation is rejected, by name, as a bare reply and
as a rendered note. It checks that every fact outside the expected set is
rejected when cited and every fact inside it may be cited again. It checks that
the instructions state the
number-word rule before the note rules and list every rejected word, that
the forbidden example is rejected and the given one passes, and that
`--save-rejected` writes the last reply and its problems only on a final
rejection.
