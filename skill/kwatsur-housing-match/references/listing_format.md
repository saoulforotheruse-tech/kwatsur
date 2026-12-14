# Listing format

The user brings the listings: pasted WhatsApp or Facebook posts, agency messages, a CSV or a
JSON file, written in French or English. Turn each listing into one JSON object, then save them all as a JSON list
(for example `.kwatsur/listings.json`). This skill ships no listings.

## Fields

| Field | Type | Rule |
| --- | --- | --- |
| `id` | string | Any stable identifier ("1", "wa-03"...). |
| `title` | string | Short title, taken from the post or written from its first line. |
| `description` | string or null | The post text, kept close to the original. Do not add details. |
| `city` | string or null | As written. A known neighborhood written as a city is fixed by the script. |
| `neighborhood` | string or null | As written. |
| `property_type` | string or null | studio, chambre, appartement, maison, villa, duplex, or null (English words are accepted: room, apartment, flat, house). |
| `price` | integer, **required** | Monthly rent for a rental, sale price for a sale. « 150k » → 150000. |
| `currency` | string or null | ISO 4217. null means FCFA (XAF). |
| `transaction` | "rent", "sale" or null | null if the post does not say. Default "rent" when the field is missing. |
| `bedrooms` | integer or null | Bedrooms only. « T3 » alone → null. |
| `bathrooms` | integer or null | |
| `furnished` | true, false or null | |
| `water_available` | true, false or null | `false` only if the post says there is no water. |
| `electricity_available` | true, false or null | `false` only if the post says there is none. |
| `location_description` | string or null | Landmarks: « derrière la pharmacie », « à 5 min du carrefour ». |
| `source` | string or null | Where the post comes from (group name, link, agency). |
| `contact` | string or null | Phone or e-mail copied exactly as written. |
| `last_seen` | "YYYY-MM-DD" or null | Date the post was published or seen. |
| `withdrawn` | boolean | true if the post says it is already rented or sold. |

## Rules

1. Unknown stays `null`. Never turn an unknown into `false`, never guess a price, a
   neighborhood, a date or a contact.
2. A post without any price cannot be ranked: tell the user and leave it out.
3. Copy amounts and contacts exactly; do not convert currencies.
4. One post describing several units becomes several listings with the same `source`.

## Example

Post: « Bel appart 2 chambres à Bastos, eau et courant, 140 000 F/mois, derrière l'ambassade. Appelez le 6XX XX XX XX »

```json
{"id": "1", "title": "Bel appart 2 chambres à Bastos",
 "description": "Bel appart 2 chambres à Bastos, eau et courant, derrière l'ambassade.",
 "city": null, "neighborhood": "Bastos", "property_type": "appartement", "price": 140000,
 "currency": null, "transaction": "rent", "bedrooms": 2, "bathrooms": null, "furnished": null,
 "water_available": true, "electricity_available": true,
 "location_description": "derrière l'ambassade", "source": null, "contact": "6XX XX XX XX",
 "last_seen": null}
```

`city` is null because the post does not name it. The script fills it in ("Yaoundé") because
Bastos is listed in `references/neighborhoods.json`. For a neighborhood not on that list, the
city stays unknown and the ranking reports it as a point to verify.
