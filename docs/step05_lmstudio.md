# Step 5 on a laptop with LM Studio

This machine could not open `http://127.0.0.1:1234/v1`. The selector does not call a paid API and does not replace the model with keyword rules.

The input is `data/raw/wildchat_persian_labelled.jsonl` from Step 1, revision `f12f35c`. That file is gitignored because it contains conversation text. `results/step05_pool_counts.json` records its sha256.

1. Copy `data/raw/wildchat_persian_labelled.jsonl` into the repo if it is not already there.
2. Open LM Studio, load one chat model, and start the local server at `http://127.0.0.1:1234`.
3. Check the server: `curl http://127.0.0.1:1234/v1/models`
4. Optional: set `LAL_LMSTUDIO_MODEL` to one id from that list. Otherwise the script uses the first id.
5. From the repository root:

```
.venv/bin/python scripts/05_select_seed_conversations.py
```

The script prints the count after each pool filter, then sends user turns to LM Studio with temperature 0 and seed 1234. It draws 30 seeds and 10 reserves for writing help, study help, coding, and everyday advice, and marks 5 pilot seeds in each topic. `other` is not sampled.

If a topic has fewer than 40 conversations, the script prints the topic counts and stops without drawing a smaller sample.

It writes:

- `data/interim/study2_seed_review.xlsx` — hash, topic, pilot flag, user turns, and blank `TOPIC_OK`, `CORRECT_TOPIC`, `USABLE`, `NOTES`. This file contains conversation text and is gitignored.
- `results/step05_seeds.json` — hashes, topics, and counts only. This is the file to commit.
