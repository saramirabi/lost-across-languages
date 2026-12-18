# Lost Across Languages: Instruction Persistence in Bilingual Human-LLM Conversations

This project studies whether an instruction given to a language model in one language still holds after the conversation switches language. The source corpus is the public WildChat-1M collection of human–LLM chats. Step 1 streams the train split once and keeps two sets of conversations: those whose dataset language label is Persian, and those with any other language label whose user turns contain the Persian-specific letters پ، چ، ژ، or گ. Each user turn is labelled fa, en, mixed, or none from the share of Arabic-script characters among Arabic-script characters and Latin letters (fa at or above 0.8, en at or below 0.2). A conversation is marked as switching when, after turns labelled none or mixed are set aside, two consecutive remaining user turns are fa and en in either order. Raw conversation text is written only under data/raw/ and is never committed.

## Steps

### Step 1 — Extract Persian candidates

Run `.venv/bin/python scripts/01_extract_persian.py`. It writes `data/raw/wildchat_persian_labelled.jsonl` and `data/raw/wildchat_other_with_persian_turns.jsonl`, and writes counts to `results/step01_counts.json`.

### Step 5 — Select seed conversations

Run `.venv/bin/python scripts/05_select_seed_conversations.py` on a machine where LM Studio is serving `http://127.0.0.1:1234` and the Step 1 Persian file is present. The exact steps are in `docs/step05_lmstudio.md`. The script does not call a paid API. The review workbook stays in `data/interim/` and is not committed.
