"""Affichage des montants : FCFA pour les annonces locales, code ISO sinon."""

from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import PropertyRead
from app.services.messages import translate


CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}
# Libellés anglais des types enregistrés en français dans la base.
PROPERTY_TYPE_LABELS_EN = {"appartement": "apartment", "chambre": "room", "maison": "house"}


def format_money(amount: int, currency: str = "XAF", language: Language = DEFAULT_LANGUAGE) -> str:
    """« 150 000 FCFA » en français ; en anglais « 150,000 FCFA » et « $1,650 »."""
    if language == "en":
        if currency in CURRENCY_SYMBOLS:
            return f"{CURRENCY_SYMBOLS[currency]}{amount:,}"
        label = "FCFA" if currency in ("XAF", "XOF") else currency
        return f"{amount:,} {label}"
    label = "FCFA" if currency in ("XAF", "XOF") else currency
    return f"{amount:,}".replace(",", " ") + f" {label}"


def property_type_label(property_type: str, language: Language = DEFAULT_LANGUAGE) -> str:
    return PROPERTY_TYPE_LABELS_EN.get(property_type, property_type) if language == "en" else property_type


def format_price(listing: PropertyRead, language: Language = DEFAULT_LANGUAGE) -> str:
    """« 150 000 FCFA par mois » pour une location, « 360 000 USD (prix de vente) » pour une vente."""
    amount = format_money(listing.monthly_rent, listing.currency, language)
    if listing.transaction_type == "rent":
        return translate("price.rent", language, amount=amount)
    if listing.transaction_type == "sale":
        return translate("price.sale", language, amount=amount)
    return translate("price.unknown", language, amount=amount)


def price_in(listing: PropertyRead, currency: str) -> int | None:
    """Prix de l'annonce dans la monnaie du budget, ou None si on ne peut pas comparer sans conversion."""
    if listing.currency == currency:
        return listing.monthly_rent
    if currency == "USD" and listing.price_usd is not None:
        return listing.price_usd
    return None
