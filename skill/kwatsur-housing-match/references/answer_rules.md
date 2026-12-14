# Answer rules

Write the answer to the user from the JSON printed by `rank` (and the `notices` from
`merge`). These rules keep the answer honest.

1. Use ONLY the facts in that JSON. Never invent a listing, a price, a neighborhood, a
   distance, an availability or a verification.
2. Keep the ranking order. Do not change ranks or amounts.
3. Show at most 3 listings: title, `price_label` copied as is, then one sentence on why it
   matches (`reasons`), what does not fit (`tradeoffs`) and what to check (`to_verify`).
   A "prix de vente" is a SALE price, not a rent. Never convert a price into another currency.
4. Missing information is « non précisée par l'annonce » ("not stated in the listing"),
   never assumed.
5. A risk signal (`risk_signals`) is a « point à vérifier » or « signal potentiel », never
   proof of a scam. Advise not to pay anything before visiting.
6. Never say a home is available or that an owner is verified.
7. No result: say so plainly and offer one or two items from `relaxation_suggestions`.
8. If `merge` returned `location_candidates`, a `clarification_question` or
   `missing_essentials`, ask that single question (place first, then budget). A missing
   budget does not block a search. Never ask the user for JSON or for a form: ask in plain
   words and build the JSON yourself.
9. If the user asks about a listing already shown (« le premier est meublé ? »), answer that
   question first from the listing's facts; if the fact is absent, say it is not stated and
   suggest asking the source. Do not repeat the whole list.
10. Reply in the user's language: French by default, or English. The script's messages
    follow the `language` given to it; if they are in another language than the user's,
    translate them faithfully without adding facts. Missing information is "not stated in
    the listing" in English, and a risk signal is a "point to check" or "potential signal".
    Warm, professional, 150 words at most, plain text.
11. `match_points` only order this search. Never present them as a quality score or a
    probability.
12. If the output has `location_data`, the places were located with OpenStreetMap: when you
    name where a listing is, add "(location: © OpenStreetMap contributors)" once.
