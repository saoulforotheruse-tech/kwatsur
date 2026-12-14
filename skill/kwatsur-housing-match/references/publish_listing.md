# Publishing a listing on Kwatsur

Someone who has a room, studio, apartment or house **for rent** can publish it on Kwatsur by
chatting with you: « j'ai un studio à louer à Bonamoussadi », "I'm renting out my 2BR in
Austin". They describe it in their own words and can give photos. **You** build the listing
JSON and run the script. A Kwatsur administrator reviews every listing before anyone can see
it; then it shows up, with its photos, in Kwatsur searches.

## Availability

Publishing needs a Kwatsur server. The script reads its address from `--api-url` or the
`KWATSUR_API_URL` environment variable (https only). If neither is set, the script answers
« Publication indisponible »: tell the user that publishing is not available from this setup
yet. Never pretend a listing was sent.

## What to collect, in plain conversation

Ask one question at a time, only for what is missing. Never ask for JSON.

| Needed | Field | Notes |
| --- | --- | --- |
| City and neighborhood | `city`, `neighborhood` | Run `locate` to get the country and to check the spelling. |
| Country and currency | `country`, `currency` | From `locate`, and from how the price is written (FCFA → XAF, $ → USD). Ask if unsure. |
| Type | `property_type` | studio, room, apartment, house, villa, duplex... |
| Monthly rent | `price` | Integer. Kwatsur publishes rentals only, not sales. |
| Bedrooms | `bedrooms` | 0 for a studio. |
| Contact | `contact` | Phone or e-mail, copied exactly. Tell the user it is shown to searchers only after the review. |

Optional: `title`, `description` (their words, no additions), `bathrooms` (whole number),
`furnished`, `water_available`, `electricity_available`, `location_description` (landmarks).
Unknown stays `null`, as in `references/listing_format.md`.

Photos: JPEG, PNG or WebP, 5 MB at most each, real photos of the home only. Give each one a
room: `facade`, `salon` (living room), `chambre` (bedroom), `cuisine` (kitchen),
`salle_de_bain` (bathroom) or `autre`.

## Steps

1. Collect the fields above, then show the user a short summary and ask for confirmation.
   Only publish after a clear yes, and only for a home they have the right to rent out.
2. Save the listing as `.kwatsur/to_publish.json` and run:

```sh
python scripts/kwatsur_match.py publish --listing .kwatsur/to_publish.json --photo /path/living.jpg:salon --photo /path/room.jpg:chambre
```

3. The output gives `submission_id`, `status` (`pending`), `photos_uploaded` and
   `photos_failed`. Tell the user the listing is waiting for review and nothing is public
   yet. Report any photo that failed, with the reason.
4. Later, `python scripts/kwatsur_match.py status` shows `pending`, `approved` or `rejected`
   (with the reviewer's note) for the listings published from this folder. The proof of
   ownership is kept in `.kwatsur/published.json`: do not delete it.

## Rules

- Never publish a listing the user found elsewhere and does not manage; to compare such
  listings, use the search workflow instead.
- Never invent a field to make a listing complete: ask.
- Never say a listing is online before `status` says `approved`.
