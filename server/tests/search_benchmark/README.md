# Does search open at the right moment?

Finding the recording is not enough. If a three-hour conversation starts with “the” and ends with “the amber compass”, playback should start at the compass.

`server/scripts/test` includes the spelling, extra-word and long-phrase regressions and checks the scoring and frozen split. Run the larger comparison on search changes and before a release. Use **only invented speech**. Never use exports, recordings, names of people, queries from logs or a live database.

## Run it

From the checkout, with uv and Docker:

```sh
cd server
uv run python -m tests.search_benchmark --compare words > development.json
uv run python -m tests.search_benchmark.score development.json
```

This runs `combined` and then `words` on the same data. Omit `--compare` for the baseline alone. To compare another search mode, give its API name instead of `words`. The mode must already exist and the loader must build any additional indexes it needs. This version builds main's word and line-vector indexes only.

Use development topics for tuning. Freeze the method **before** running the comparison. Do not tune on the comparison or move difficult cases out of it.

```sh
uv run python -m tests.search_benchmark --workers 4 --split comparison --compare words > comparison.json
uv run python -m tests.search_benchmark.score comparison.json > scores.json
```

Keep the JSON outside git. The first command records the response order, the opening millisecond of each recording and timings. The second needs neither a database nor a model. It checks the library and label fingerprints before scoring. Keep both reports with the commit and CPU used. A new benchmark version needs a new baseline on the same sample, not just a new target.

The runner starts the server tests' own Postgres on a random loopback port, applies all migrations and removes the container on exit. Allow several GiB of memory for the temporary database. The server downloads its pinned embedding model on first use. Each indexing process uses up to four CPU threads and loads its own model. The default is one process. `--workers 4` partitions the recordings across four processes, not four simultaneous searches. Expect minutes rather than seconds.

## What counts

- `speech.txt` holds original English conversations, competing passages and repeats, by recording and zero-based line. `corpus.py` fills the rest from a fixed seed without reading any questions. Three sessions a day over 1,095 days give 3,285 recordings and 788,400 five-second lines. Three sessions run for 200 minutes, balanced by shorter ones. Words are evenly spaced within each line. There is no audio or speech recognition.
- `development.txt` and `comparison.txt` contain judgments written separately from the speech and before running search. Each row gives a topic, acceptable `recording:seconds` pairs, then `kind query` fields. Related queries stay together. The 96 development and 192 comparison queries share neither target recordings nor topics. The comparison includes 168 positives and 24 absent topics. Do not pool the two sets.
- What counts is what the apps list: the results or, when there are none, the partial results.
- A recording counts at rank one or within the first five **distinct recordings**. A moment also requires the first returned match in that recording to start within a labeled interval `[seconds, seconds + 15)`. A later occurrence cannot rescue a bad opening. Intervals start at all offsets modulo 15 seconds, including across three-line boundaries. Repeated correct moments may have multiple labels.
- A common word accepts any recording containing the word. It counts as a moment if the word starts in the first 15 seconds of playback. The scorer reads the original words independently of Postgres and the response snippets. An absent query counts as a false alarm if it returns anything, however far down.
- `extra` adds one word the target recording lacks. `missing` omits a key word but retains context. Other cases cover literal phrases, inflections, typos, homophones, paraphrases and life events. A variant of a fictional place or product name can refer to either use; a collision query adds context to disambiguate it. Explicit dates identify the recording day. Ambiguous day references are spoken words. Spanish, French and German searches target English speech, not multilingual transcription.

## Read the comparison

`by_category` reports counts, not percentages. `all.count` excludes absent topics. `changes` lists every gained and lost query by measure. Removing a false alarm is a gain. Review each loss even if totals improve. Keep the current default on a failed check.

For a candidate, `checks` requires at least 90% correct moments in five, at most 30% false alarms, no first-place or category drop, no individual common-word, literal or timed control losses, and a warm 95th percentile under 500 ms. With these labels that means at least 152 moments and at most seven false alarms. These checks do not authorize rollout. Also verify equivalent responses under indexing load on x86 and ARM, storage and memory budgets, owner isolation, index recovery and rollback before switching clients.

Timings cover sequential, authenticated `/v1/search` calls through FastAPI's in-process test client, including serialization, with `limit=100` and one excluded warm-up per mode. They exclude network and phone time. Each mode runs in a fresh process. Peak resident bytes include the Python client and API, not Postgres, the file cache or indexing. The index peak is the largest single worker, not their sum.

The loader uses the worker's actual line and neighboring-text vector calculation, bulk inserts and checks one current vector per line. The index time includes inference, insertion and database statistics, not model download or queue scheduling. Database byte deltas include table and index storage, not WAL. The word index is part of the text delta. The model files are separate. The temporary database lives in memory, so these are storage sizes, not disk throughput measurements.

## Reference run

On the frozen comparison, both modes searched the same 788,400 lines. These are counts of searches, not distinct conversations across the whole set. Several questions can have the same target.

| Mode | Recording first | Recording in five | Moment first | Moment in five | False alarms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Combined | 144/168 | 149/168 | 144/168 | 149/168 | 24/24 |
| Words | 48/168 | 64/168 | 46/168 | 62/168 | 0/24 |

Combined found all eight common words and all eight timed phrases first. Its top five found only seven of 16 paraphrases, three of eight life events and four of eight cross-language searches. Words found all eight timed recordings but missed two openings. Neither mode clears the release checks.

On a Ryzen 9 7900X with PostgreSQL 18.7, pgvector 1.0.0, 128 MiB of shared buffers and JIT off, combined took 106 ms at the median and 729 ms at the 95th percentile. Peak API memory was 654 MiB. Four processes built the line vectors in 838 seconds. They added 780 MB including indexes, plus 164 MB of model files. These costs vary by machine and concurrent work. Compare both modes on the same run rather than gating on a past timing.

An earlier exploratory set gave combined 111 of 128 correct moments in five and 18 false alarms on 24 absent searches. Those are not expected counts for these new topics. The older intervals followed three-line groups. This set also adds shortened queries, ambiguous days, cross-language queries and timed controls. The background still uses repeating templates, not a sample of anyone's search habits.
