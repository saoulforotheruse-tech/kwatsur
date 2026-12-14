"""Comparaison textuelle de logements déjà classés. Une valeur inconnue reste « non renseignée »."""

from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import PropertySearchResult
from app.services.messages import translate
from app.services.money import format_money, format_price


def _yes_no(value: bool | None, language: Language) -> str:
    if value is None:
        return translate("compare.unknown", language)
    return translate("compare.yes" if value else "compare.no", language)


def build_comparison(results: list[PropertySearchResult], language: Language = DEFAULT_LANGUAGE) -> str:
    unknown = translate("compare.unknown", language)
    lines = [translate("compare.title", language)]
    for result in results:
        listing = result.property
        lines.append(translate(
            "compare.line", language,
            rank=result.rank,
            title=listing.title,
            price=format_price(listing, language),
            neighborhood=listing.neighborhood or unknown,
            bedrooms=listing.bedrooms if listing.bedrooms is not None else unknown,
            water=_yes_no(listing.water_available, language),
            electricity=_yes_no(listing.electricity_available, language),
            furnished=_yes_no(listing.furnished, language),
        ))
    currencies = {result.property.currency for result in results}
    kinds = {result.property.transaction_type for result in results}
    # Écart chiffré seulement entre prix comparables (même monnaie, tous loyers ou toutes ventes).
    if len(currencies) == 1 and len(kinds) == 1 and None not in kinds:
        rents = [result.property.monthly_rent for result in results]
        cheapest = min(results, key=lambda result: (result.property.monthly_rent, result.rank))
        key = "compare.gap_rent" if kinds == {"rent"} else "compare.gap_price"
        amount = format_money(max(rents) - min(rents), currencies.pop(), language)
        lines.append(translate(key, language, amount=amount, rank=cheapest.rank))
    else:
        lines.append(translate("compare.not_comparable", language))
    to_verify = sorted({item for result in results for item in result.to_verify})
    if to_verify:
        lines.append(translate("compare.to_verify", language, items=" ; ".join(to_verify[:3])))
    return "\n".join(lines)
