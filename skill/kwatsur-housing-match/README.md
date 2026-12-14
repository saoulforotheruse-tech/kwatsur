# Kwatsur housing match

A skill for AI agents (Claude Code, Codex, Cursor...) that helps people find a home to rent
or buy, from the listings they come across. Built for Cameroon (Douala, Yaoundé) and the
United States, and it works anywhere a place can be found on OpenStreetMap.

- The user just chats, in French or English: « un appart 2 chambres vers Bastos, max 150k,
  avec de l'eau » or "a 2BR in Austin under $1,800, I have a dog". The agent turns the request
  and the pasted posts or ads into structured data itself.
- Locates places automatically: Bastos → Yaoundé, Cameroon; Mueller → Austin, United States.
  If a name exists in several places (Brooklyn), it asks instead of guessing.
- Remembers the criteria across messages (« finalement 200 000 max » keeps the rest).
- Handles local details: FCFA or dollars, water and electricity in Cameroon, bathrooms,
  pets and utilities in the United States.
- Filters and ranks with reproducible code, not model guesses.
- Explains each result: why it matches, what does not fit, what to verify, and potential
  warning signs (old post, price far below similar listings, few details, payment before a
  visit or by wire transfer or gift card).
- Never turns unknown information into "no", never converts currencies, never invents a
  listing or a price.
- Owners can publish their own rental, with photos, on a Kwatsur server just by chatting with
  their agent; an administrator reviews each listing before it becomes visible.

## What is included

| File | Role |
| --- | --- |
| `SKILL.md` | Instructions the agent follows. |
| `references/criteria_extraction.md` | Rules to turn a message into criteria. |
| `references/listing_format.md` | How the agent structures pasted listings. |
| `references/answer_rules.md` | Rules for an honest answer. |
| `references/publish_listing.md` | How the agent publishes an owner's rental on Kwatsur. |
| `scripts/kwatsur_match.py` | Merging, location lookup, filtering, ranking and risk signals. |

## What is not included

No listings and no database. The user shares the listings they found (WhatsApp or Facebook
posts, Craigslist or Zillow ads, agency messages, spreadsheets).

## Requirements and network

Python 3.9 or later, standard library only, no API key. The only network call goes to
OpenStreetMap Nominatim (`nominatim.openstreetmap.org`) to locate place names: one request
per second at most, answers cached in `.kwatsur/geocache.json`. With `--offline` the skill
makes no network call and leaves unknown places unknown. Location data © OpenStreetMap
contributors.

Publishing a listing also calls the Kwatsur server set in `KWATSUR_API_URL` (https). Without
it, publishing is simply unavailable; searching and ranking work as usual.
