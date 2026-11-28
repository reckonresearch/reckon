# berth audit

`berth audit` writes a one-page note on one measured cell in `data/measured`.
A model writes the prose. The tool decides which figures the prose may
contain, and rejects any note that holds a figure no run produced or that
leaves out what the run did not check.

It reads published records only. It does not run, place, route or proxy
inference, and it does not read the estimator, its calibration, or anything
fitted. The note describes measured records and nothing else.

```
berth audit <cell>                         write a note (needs the audit extra and a key)
berth audit <cell> --out PATH              write the note to PATH
berth audit <cell> --facts-only            print the facts table
berth audit --validate NOTE --facts FACTS  check a note against a facts table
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
| `unit` | `ms`, `tokens`, `records` or empty |
| `file`, `lines` | the source file and the 1-based line numbers the fact comes from |
| `provenance` | `measured` for figures from the records, the record's `silicon_provenance` for the silicon identity, `manifest` for manifest metadata, empty for absent facts |
| `what` | a plain description, for the model and the reader |

The facts:

- **Record facts.** The record count, the schema number, the distinct batch
  sizes, the distinct prompt and output token counts, and one `config_*`
  fact per configuration so a note can name a configuration.
- **Derived facts.** For each configuration (batch, prompt tokens, output
  tokens): the median, minimum and maximum of `measured_ttft_ms` and of
  `measured_tpot_ms`, rounded to three significant figures, with every input
  line listed. The extractor computes them. The model does no arithmetic.
- **Label facts.** `source`, `silicon`, `model_name` and `silicon_provenance`
  from the records; `precision` and `raw_md5` from the manifest. The extractor
  refuses a cell whose records and manifest disagree on source, silicon,
  model, silicon provenance, schema or record count.
- **Absent facts.** What the records cannot show: power draw when `power_w`
  is null on every line, output quality (no field records it), per-request
  timing (each record holds aggregate timings), device identity when
  `silicon_provenance` is not `captured`, and precision when the manifest
  marks it as assumed.

The table also carries `required`: every absent fact, and the median TTFT and
median TPOT for every configuration. Two runs on one cell print byte-identical
tables.

### 2. Writer (`berth/audit_writer.py`, behind the `audit` extra)

```
pip install 'berth-placement[audit]'
export ANTHROPIC_API_KEY=...
berth audit a100-80g_llama3-8b --out note.md
```

The model is `claude-opus-5-5` unless `BERTH_AUDIT_MODEL` names another.
The request carries the instructions as the system prompt and the facts table
as the only user message. Nothing else from the repository is sent.

The instructions ask for at most 300 words in three sections titled exactly
**What the run shows**, **What the run does not show** and **Where this
stops**. Every figure must be written as its display string, followed at
once by its fact id in square brackets. No arithmetic, no figure that is not
in the table, every required id cited. Anything the model believes but cannot
support goes under a fourth heading, **Unverified**, with no digits.

No sampling parameter is sent. The current model rejects `temperature`,
`top_p` and `top_k`, and so does every model under the API version the SDK
sends. The prose can therefore differ between runs. The figures cannot,
because the validator accepts only figures from the table.

The client library is imported inside the function that makes the call. Without
the extra, `berth audit <cell>` prints one line naming the install command and
exits 3. Without a key it exits 4 before making any request.

### 3. Validator (`berth/audit.py`, standard library only)

A note is rejected unless all of these hold:

1. Every run of digits sits inside a cited value or inside a bracketed fact
   id. A cited value is the fact's display string, then at most one space,
   then `[id]`. The id must exist and the text must equal the display
   exactly. A digit directly before the display (so `1185 ms` cannot pass as
   `185 ms`) breaks the match. Unicode digits, fractions and superscripts
   count as digits.
2. No number is written as a word (`sixty`, `twice`, `half`, `percent` and
   similar). This goes beyond the digit rule, because "twice as fast" is a
   figure the table did not supply.
3. Every id in `required` is cited at least once.
4. Every absent fact is cited inside **What the run does not show**.
5. **Unverified**, if present, is last and contains no digits at all,
   bracketed ids included.
6. The three required headings are present, once each and in order. No other
   heading and no text before the first one.
7. The body is at most 300 words. Words are whitespace-separated tokens that
   contain a letter or digit, headings included. Bracketed ids are
   references, not prose, and do not count.

On rejection the command prints each offending token with its line and
column, and exits 1. It never repairs a note. When writing, one retry is
allowed with the validator's errors appended to the instructions. If the
second note also fails, nothing is written and the command exits 1.

On success the tool writes Markdown. A header block, written by the tool and
not the model, gives the cell, the manifest `raw_md5`, the model identifier
the API reported, and the generation date. In the body each fact id links to
its source file and first line, followed by the fact's provenance label.

`--validate` accepts the model's raw note or the rendered Markdown. For a
rendered note it also checks that every link points at its fact's file and
first line, and that every provenance label is the fact's own.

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

This example starts from a note that passes for `a100-80g_llama3-8b`. Four
plants were made:

- Line 5, `185 ms [ttft_median_b1_p2049_o128]` changed to `186 ms
  [ttft_median_b1_p2049_o128]`.
- Line 9, a new sentence: `The worst request took about 3500 ms.`
- The citation `Power draw was not recorded [absent_power].` deleted.
- Line 21, under Unverified: `Time to first token seems to grow roughly 17x
  with prompt length here.`

```
$ berth audit a100-80g_llama3-8b --facts-only > facts.json
$ berth audit --validate rejected-example.md --facts facts.json
5:103: '186 ms [ttft_median_b1_p2049_o128]': figure does not match ttft_median_b1_p2049_o128, whose display is '185 ms'
5:103: '186': figure not supplied by a cited fact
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

## What this does not establish

The validator proves that each figure in an accepted note is a value the
extractor computed from the lines it names. It does not prove that the prose
around a figure describes it correctly. A sentence can attach a real median
to the wrong claim. The links let a reader check each one against its source
line, and that check is the reader's to make.

## Tests

`tests/test_audit.py` runs with no network and without the extra; the model
is a stub. It recomputes every median from the raw lines for all seven cells,
passes a compliant note for each cell, and rejects 20 of 20 planted false
figures across five kinds of plant.
