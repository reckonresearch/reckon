# Chip Arena console

Bring a workload and see what each AI chip delivers on it, in cost per million
served tokens, from the measured records in `data/measured/`.

## Run it

From the repository root, in a clean clone:

    npm --prefix arena start

That installs the pinned packages, builds the data from the corpus, and serves
the console at http://127.0.0.1:5180/. It needs Node 20 or later, Python 3.10
or later (standard library only), and `origin/main` fetched, because every
record link is pinned to that commit.

## Other commands

Run these from `arena/`:

| Command | What it does |
|---|---|
| `npm run data` | Rewrites `src/data/arena.json`, `public/estimates.json` and `test/fixtures/boards.json` from the corpus, `data/prices.json` and berth |
| `npm test` | The page's tests, including a check that it ranks every fixture board exactly as the Python generator does |
| `npm run build` | Data, type check and a static build in `dist/` |
| `npm run preview` | Serves `dist/` |

The Python side is tested with `python3 -m pytest tests/test_gen_arena_data.py`
from the repository root.

## Where things come from

- **Records.** These come from `data/measured/`, copied unchanged. Each figure links to its line at the pinned commit.
- **Prices.** These come from `data/prices.json`, one dated quote per chip at most. A chip without a quote uses berth's list price and is labeled "list price, not a quote".
- **Estimates.** These come from `berth estimate`, run at every length the form offers. They are shown on request and are never ranked.
- **Private evaluations count.** This is set by hand in `arena/arena.config.json` and published on the customers page.

To print the arithmetic behind one figure:

    python3 tools/gen_arena_data.py --explain voice-agent --cell l40s_llama3-8b
