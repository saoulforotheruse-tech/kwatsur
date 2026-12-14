---
name: kwatsur-housing-match
description: Turns a French or English housing request into structured criteria, remembers them across messages, then filters and ranks the listings the user shares (pasted posts, ads, links' text, files) with an explanation for each one (why it matches, what does not fit, what to verify, potential warning signs). Places are located automatically, so it works in Cameroon (Douala, Yaoundé), the United States and elsewhere. Can also publish a home someone rents out, with photos, on Kwatsur for review. Use when someone looks for a room, studio, apartment or house to rent or buy, shares rental listings and asks which ones fit their needs, or wants to list their own rental.
---

# Kwatsur housing match

Kwatsur understands requests like « un appart 2 chambres vers Bastos, max 150k, avec de
l'eau » or "a 2BR in Austin under $1,800, pets OK", keeps the criteria during the
conversation, and explains which listings fit and why, in the user's language.

**The user only chats.** They describe what they want in their own words and paste listings
as they found them (WhatsApp or Facebook posts, Craigslist or Zillow ad text, agency
messages, a spreadsheet). **You** turn all of that into the JSON the script needs, run the
script, and answer in plain language. Never ask the user to write JSON or to fill a form.

**Division of work.** You extract criteria and listing fields, and you write the answer. The
script `scripts/kwatsur_match.py` merges criteria, locates places, filters, ranks and adds
risk signals, so results are reproducible. Never filter or rank listings yourself.

**This skill ships no listings.** The listings come from the user.

## Requirements

Python 3.9 or later, standard library only. Paths below are relative to this skill's folder.
Working files go in `.kwatsur/` in the user's current directory.

**Location service.** City and country are found automatically with OpenStreetMap Nominatim
(free, no key): « Bastos » → Yaoundé, Cameroon; "Mueller" → Austin, United States. The script
sends only the place name, at most one request per second, and caches answers in
`.kwatsur/geocache.json`. If the network is unavailable, or with `--offline`, places stay
unknown and nothing is guessed. When results used it, the output carries `location_data`:
mention "© OpenStreetMap contributors" once if you say where places are.

## Language

Reply in the language the user writes in: French (`fr`, the default) or English (`en`).
Put `"language"` in each extraction; `merge` saves it and `rank` reuses it, so the script's
reasons, warnings and price labels come in that language. For any other language, use `en`
and translate the script's texts faithfully.

## Workflow

### 1. Extract criteria from each housing message

Read `references/criteria_extraction.md`, write the extraction JSON for the new message only,
and pipe it to the script:

```sh
python scripts/kwatsur_match.py merge --criteria .kwatsur/criteria.json --extraction -
```

It saves the merged criteria and prints `criteria`, `notices`, `location_candidates`,
`missing_essentials` and `clarification_question`.

- `location_candidates` not empty: the place name exists in several places. Ask which one,
  quoting two or three candidates, then send the answer as the next extraction.
- `clarification_question` set, or `missing_essentials` contains `city`: ask that one
  question and stop there. A missing budget does not block the search.
- `intent` `question`: answer from the listings already ranked; do not merge again.
- `intent` `other`: answer normally without this skill.
- New search from scratch: delete `.kwatsur/criteria.json`.

### 2. Structure the listings

When the user shares listings, read `references/listing_format.md` and write them yourself
as a JSON list in `.kwatsur/listings.json`. Keep unknown values `null`. If no listings were
shared yet, ask the user to paste the posts or ads they found, as they are. Do not make
listings up, and do not browse for listings unless the user asks you to and you have a tool
for it.

### 3. Filter and rank

```sh
python scripts/kwatsur_match.py rank --criteria .kwatsur/criteria.json --listings .kwatsur/listings.json
```

The output lists the matching listings in order, each with `price_label`, `reasons`,
`tradeoffs`, `to_verify`, `missing_information` and `risk_signals`, plus
`relaxation_suggestions` when nothing matches. A listing is excluded only when a known value
contradicts a mandatory criterion; unknown values never exclude, they show up in `to_verify`.
On error the script prints `{"error": "..."}`: fix the JSON and run it again.

To check a place name before asking the user, run
`python scripts/kwatsur_match.py locate --query "Brooklyn"`.

### 4. Answer

Follow `references/answer_rules.md`: at most 3 listings, the script's facts only, prices
copied as is, risk signals phrased as points to verify, in the user's language.

### Someone has a home to rent out

If the user wants to publish their own rental (« j'ai un appart à louer », "I'm renting out
my studio"), follow `references/publish_listing.md`: collect the details and photos in
conversation, confirm, then run `publish`. A Kwatsur administrator reviews it before it
becomes visible. This needs a Kwatsur server (`KWATSUR_API_URL`); without one, say that
publishing is not available yet.

## Criteria the script uses

| Criterion | Effect |
| --- | --- |
| country, city, property type, rent or sale, budget, minimum bedrooms and bathrooms, required amenities (water, electricity, utilities included, pets allowed), furnished | Mandatory: a contrary known value excludes the listing. |
| neighborhood, preferences (« calme », "in-unit laundry", "parking"...), budget headroom, recent post | Ranking points and explanations. |

Prices are never converted: a listing in another currency than the budget is kept and flagged
for the user to compare.

## Examples

**Cameroon, in French.** « Je cherche un appart 2 chambres vers Bastos, max 150k, avec de
l'eau ». The location service finds Bastos in Yaoundé. With three posts the user pasted (a
2-bedroom in Bastos, a 3-bedroom in Essos, a studio in Bastos), `rank` excludes the studio
and returns, shortened:

```json
[{"rank": 1, "title": "Bel appart 2 chambres à Bastos", "price_label": "140 000 FCFA par mois",
  "reasons": ["Situé à Yaoundé.", "Dans le quartier souhaité (Bastos).",
              "2 chambre(s), comme demandé.", "Accès à l'eau indiqué par l'annonce."]},
 {"rank": 2, "title": "Appartement Essos", "price_label": "120 000 FCFA par mois",
  "tradeoffs": ["Situé à Essos, pas à Bastos."]}]
```

**United States, in English.** "Looking for a 2 bed 1 bath in Austin, max $1,800, I have a
dog". Criteria: city Austin, country US, 2 bedrooms, 1 bathroom, pets allowed, max 1800 USD.
The user pastes four Craigslist ads; one says "no pets" and is excluded, one gives only the
neighborhood "Mueller", which the location service places in Austin:

```json
[{"rank": 1, "title": "2BR/1BA apartment", "price_label": "$1,650 per month",
  "reasons": ["Located in Austin.", "Rent of $1,650 per month, within your budget (maximum $1,800).",
              "Pets allowed according to the listing."],
  "missing_information": ["Publication date"]}]
```

Answer, for instance: "The best fit is the 2BR/1BA at $1,650 per month; the ad says pets are
allowed. The publication date isn't stated, so confirm it is still available, and don't pay
anything before visiting."
