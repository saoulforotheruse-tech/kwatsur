---
name: kwatsur-housing-match
description: Turns a French or English rental request (Douala, Yaoundé and the rest of Cameroon) into structured criteria, remembers them across messages, then filters and ranks the user's own listings with an explanation for each one (why it matches, what does not fit, what to verify). Use when someone looks for a room, studio, apartment or house to rent in Cameroon, or pastes rental listings and asks which ones fit their needs.
---

# Kwatsur housing match

Kwatsur understands requests in French or English, like « un appart 2 chambres vers Bastos,
max 150k, avec de l'eau » or "a 2-bedroom flat near Bastos, max 150k, with water", keeps the
criteria during the conversation, and explains which listings fit and why, in the user's
language.

**Division of work.** You (the model) extract criteria and listing fields, and you write the
answer. The script `scripts/kwatsur_match.py` does the merging, filtering, ranking and risk
signals, so results are reproducible. Never filter or rank listings yourself.

**This skill ships no listings.** The user provides them (pasted posts, CSV, JSON).

## Requirements

Python 3.9 or later, standard library only. The script makes no network call. Paths to the
script below are relative to this skill's folder. Working files go in `.kwatsur/` in the
user's current directory (create it if needed).

## Language

Reply in the language the user writes in: French (`fr`, the default) or English (`en`).
Put `"language"` in each extraction (step 1); `merge` saves it with the criteria and `rank`
reuses it, so the script's reasons, warnings and price labels come in that language. If the
user switches language, send the new one in the next extraction, or pass `--lang fr|en` to
either command. For any other language, use `en` and translate the script's texts faithfully.

## Workflow

### 1. Extract criteria from each housing message

Read `references/criteria_extraction.md` and write the extraction JSON for the new message
only. Then merge it into the saved criteria:

```sh
python scripts/kwatsur_match.py merge --criteria .kwatsur/criteria.json --extraction -
```

Pass the extraction JSON on stdin (or write it to a file and pass its path). The command
saves the merged criteria and prints `language`, `criteria`, `notices`, `missing_essentials`
and `clarification_question`.

- If `clarification_question` is set, or `missing_essentials` contains `city`, ask that one
  question and stop there. A missing budget does not block the search.
- If `intent` is `question`, answer from the listings already ranked; do not merge again.
- If `intent` is `other`, answer normally without this skill.
- To start a new search from scratch, delete `.kwatsur/criteria.json`.

### 2. Structure the listings

If the user has given listings, read `references/listing_format.md` and save them as a JSON
list in `.kwatsur/listings.json`. Keep unknown values `null`. If the user has given no
listings yet, ask them to paste some (posts from WhatsApp groups, Facebook, agencies) or to
give a file. Do not make listings up.

### 3. Filter and rank

```sh
python scripts/kwatsur_match.py rank --criteria .kwatsur/criteria.json --listings .kwatsur/listings.json
```

The output lists the matching listings in order, each with `price_label`, `reasons`,
`tradeoffs`, `to_verify`, `missing_information` and `risk_signals`, plus
`relaxation_suggestions` when nothing matches. A listing is excluded only when a known value
contradicts a mandatory criterion; unknown values never exclude, they show up in `to_verify`.
On error the script prints `{"error": "..."}`: fix the JSON and run it again.

### 4. Answer

Follow `references/answer_rules.md`: at most 3 listings, the script's facts only, prices
copied as is, risk signals phrased as points to verify, in the user's language.

## Criteria the script uses

| Criterion | Effect |
| --- | --- |
| city, property type, budget, minimum bedrooms, required water/electricity, furnished | Mandatory: a contrary known value excludes the listing. |
| neighborhood, preferences (« calme », « parking »...), budget headroom, recent post | Ranking points and explanations. |

About 50 unambiguous neighborhoods of Douala and Yaoundé are in
`references/neighborhoods.json` (Bastos → Yaoundé, Akwa → Douala). The script uses them to
fill in the city.

## Example

User: « Je cherche un appart 2 chambres vers Bastos, max 150k, avec de l'eau »
After merging: city Yaoundé, neighborhood Bastos, appartement, 2 bedrooms, max 150 000 FCFA,
water required. With three made-up example posts (a 2-bedroom in Bastos, a 3-bedroom in
Essos, a studio in Bastos), `rank` excludes the studio and returns, shortened:

```json
[{"rank": 1, "title": "Bel appart 2 chambres à Bastos", "price_label": "140 000 FCFA par mois",
  "reasons": ["Situé à Yaoundé.", "Dans le quartier souhaité (Bastos).",
              "2 chambre(s), comme demandé.", "Accès à l'eau indiqué par l'annonce."],
  "tradeoffs": [], "missing_information": ["Nombre de salles de bain", "Logement meublé ou non"]},
 {"rank": 2, "title": "Appartement Essos", "price_label": "120 000 FCFA par mois",
  "reasons": ["Prix 20 % sous votre budget maximum.", "3 chambres (vous en demandiez au moins 2)."],
  "tradeoffs": ["Situé à Essos, pas à Bastos."]}]
```

Answer, for instance: « Le meilleur choix est le 2 chambres à Bastos, 140 000 FCFA par mois,
avec l'eau indiquée ; le nombre de salles de bain et le mobilier ne sont pas précisés par
l'annonce. Plus loin, un 3 chambres à Essos à 120 000 FCFA, hors du quartier souhaité. »

The same request in English ("I'm looking for a 2-bedroom flat near Bastos, max 150k, with
water") gives the same ranking with English texts: `"price_label": "140 000 FCFA per month"`,
`"reasons": ["Located in Yaoundé.", "In the neighborhood you want (Bastos).", ...]`.
