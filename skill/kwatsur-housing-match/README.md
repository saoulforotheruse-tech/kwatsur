# Kwatsur housing match

A skill for AI agents (Claude Code, Codex, Cursor...) that helps people find a rental in
Cameroon, especially Douala and Yaoundé.

- Understands French and English requests such as « un appart 2 chambres vers Bastos, max
  150k, avec de l'eau » or "a 2-bedroom flat near Bastos, max 150k, with water" and turns them
  into structured criteria.
- Answers in the user's language: every explanation from the script exists in French and
  English.
- Remembers the criteria across messages (« finalement 200 000 max » keeps the rest).
- Knows about 50 neighborhoods of Douala and Yaoundé (Bastos → Yaoundé, Akwa → Douala).
- Filters and ranks the listings the user provides, with reproducible code, not model guesses.
- Explains each result: why it matches, what does not fit, what to verify, and potential
  warning signs (old post, price far below similar listings, few details).
- Never turns unknown information into "no" and never invents a listing or a price.

## What is included

| File | Role |
| --- | --- |
| `SKILL.md` | Instructions the agent follows. |
| `references/criteria_extraction.md` | Rules to turn a message into criteria. |
| `references/listing_format.md` | Format to structure pasted listings. |
| `references/answer_rules.md` | Rules for an honest answer. |
| `references/neighborhoods.json` | Unambiguous neighborhoods of Douala and Yaoundé. |
| `scripts/kwatsur_match.py` | Merging, filtering, ranking and risk signals. |

## What is not included

No listings and no database. The user brings the listings (WhatsApp or Facebook posts,
agency messages, CSV, JSON).

## Requirements

Python 3.9 or later. Standard library only, no network access, no API key.
