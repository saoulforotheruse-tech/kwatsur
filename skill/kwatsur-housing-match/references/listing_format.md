# Listing format

The user shares listings the way they found them: pasted WhatsApp or Facebook posts,
Craigslist, Zillow or Leboncoin ad text, agency messages, a CSV or a spreadsheet, in French or
English. **You** turn each listing into one JSON object and save them all as a JSON list in
`.kwatsur/listings.json`. The user never writes this JSON. This skill ships no listings.

## Fields

| Field | Type | Rule |
| --- | --- | --- |
| `id` | string | Any stable identifier ("1", "wa-03"...). |
| `title` | string | Short title, taken from the post or written from its first line. |
| `description` | string or null | The post text, kept close to the original. Do not add details. |
| `country` | ISO 2-letter code or null | Only if the post or its source makes it certain ("CM", "US"). |
| `city` | string or null | As written. The script checks it with the location service. |
| `neighborhood` | string or null | As written. |
| `property_type` | string or null | studio, room, apartment, house, villa, duplex, condo, townhouse, or null. French words are accepted (chambre, appartement, maison). |
| `price` | integer, **required** | Monthly rent for a rental, sale price for a sale. « 150k » → 150000, "$1,650/mo" → 1650. |
| `currency` | ISO 4217 or null | "XAF" for FCFA, "USD" for $. null if the post shows no currency. |
| `transaction` | "rent", "sale" or null | null if the post does not say. Default "rent" when the field is missing. |
| `bedrooms` | integer or null | Bedrooms only. "2BR", "2 bd" → 2. "Studio" → 0. « T3 » alone → null. |
| `bathrooms` | number or null | "1BA" → 1, "1.5 bath" → 1.5. |
| `furnished` | true, false or null | |
| `water_available` | true, false or null | `false` only if the post says there is no water. |
| `electricity_available` | true, false or null | `false` only if the post says there is none. |
| `utilities_included` | true, false or null | "utilities included" → true; "tenant pays utilities" → false. |
| `pets_allowed` | true, false or null | "pets OK", "cats/dogs allowed" → true; "no pets" → false. |
| `location_description` | string or null | Landmarks: « derrière la pharmacie », "2 blocks from the metro". |
| `source` | string or null | Where the post comes from (group name, site, link, agency). |
| `contact` | string or null | Phone or e-mail copied exactly as written. |
| `last_seen` | "YYYY-MM-DD" or null | Date the post was published or seen. |
| `withdrawn` | boolean | true if the post says it is already rented or sold. |

Extra details that match no field (laundry, parking, deposit, lease length, square feet) stay
in `description`: the script finds the user's preferences there.

## Rules

1. Unknown stays `null`. Never turn an unknown into `false`, never guess a price, a
   neighborhood, a date or a contact.
2. A post without any price cannot be ranked: tell the user and leave it out.
3. Copy amounts and contacts exactly; do not convert currencies.
4. One post describing several units becomes several listings with the same `source`.

## Examples

Post: « Bel appart 2 chambres à Bastos, eau et courant, 140 000 F/mois, derrière l'ambassade. Appelez le 6XX XX XX XX »

```json
{"id": "1", "title": "Bel appart 2 chambres à Bastos",
 "description": "Bel appart 2 chambres à Bastos, eau et courant, derrière l'ambassade.",
 "country": null, "city": null, "neighborhood": "Bastos", "property_type": "apartment",
 "price": 140000, "currency": "XAF", "transaction": "rent", "bedrooms": 2, "bathrooms": null,
 "furnished": null, "water_available": true, "electricity_available": true,
 "utilities_included": null, "pets_allowed": null,
 "location_description": "derrière l'ambassade", "source": null, "contact": "6XX XX XX XX",
 "last_seen": null}
```

`city` is null because the post does not name it. If the user searches in Yaoundé, the script
asks the location service whether Bastos is in Yaoundé and, if so, counts the listing there.
Otherwise the city stays unknown and the ranking reports it as a point to verify.

Ad: "$1,650 / 2br - 900ft2 - Bright 2BR/1BA in Mueller, W/D in unit, cats & dogs OK, tenant pays electric (Austin)"

```json
{"id": "cl-1", "title": "Bright 2BR/1BA in Mueller",
 "description": "900 ft2, W/D in unit, cats & dogs OK, tenant pays electric.",
 "country": "US", "city": "Austin", "neighborhood": "Mueller", "property_type": "apartment",
 "price": 1650, "currency": "USD", "transaction": "rent", "bedrooms": 2, "bathrooms": 1,
 "furnished": null, "water_available": null, "electricity_available": null,
 "utilities_included": false, "pets_allowed": true, "location_description": null,
 "source": "Craigslist", "contact": null, "last_seen": null}
```
