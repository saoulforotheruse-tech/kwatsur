#!/usr/bin/env python3
"""Kwatsur housing match: merge rental criteria, filter and rank listings with explanations.

Standard library only. No network access, no file access outside the paths given.

Commands:
  merge  --criteria FILE --extraction FILE|- [--lang fr|en]
         merge one extraction into the saved criteria
  rank   --criteria FILE --listings FILE [--limit N] [--today YYYY-MM-DD] [--lang fr|en]

Every command prints one JSON object on stdout. Messages for the end user are in French
(default) or English. The language given to `merge` is saved with the criteria and reused
by `rank` unless `--lang` overrides it.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
NEIGHBORHOODS_FILE = SKILL_DIR / "references" / "neighborhoods.json"

LOCAL_COUNTRY = "CM"
LOCAL_CURRENCY = "XAF"
UNSPECIFIED_TYPE = "type non précisé"

CRITERIA_FIELDS = (
    "country", "city", "neighborhood", "property_type", "min_rent", "max_rent", "currency",
    "transaction", "bedrooms", "water_available", "electricity_available", "furnished",
    "preferences",
)
LANGUAGES = ("fr", "en")
DEFAULT_LANGUAGE = "fr"
FIELD_LABELS = {
    "fr": {
        "country": "pays", "currency": "monnaie du budget", "transaction": "location ou achat",
        "city": "ville", "neighborhood": "quartier", "property_type": "type de logement",
        "min_rent": "loyer minimum", "max_rent": "budget maximum", "bedrooms": "nombre de chambres",
        "water_available": "accès à l'eau", "electricity_available": "accès à l'électricité",
        "furnished": "meublé", "preferences": "préférences",
    },
    "en": {
        "country": "country", "currency": "budget currency", "transaction": "rent or buy",
        "city": "city", "neighborhood": "neighborhood", "property_type": "property type",
        "min_rent": "minimum rent", "max_rent": "maximum budget", "bedrooms": "number of bedrooms",
        "water_available": "water access", "electricity_available": "electricity access",
        "furnished": "furnished", "preferences": "preferences",
    },
}
PROPERTY_TYPES = {"studio", "chambre", "appartement", "maison", "villa", "duplex"}
PROPERTY_TYPE_SYNONYMS = {
    "appart": "appartement", "apartment": "appartement", "flat": "appartement",
    "studio moderne": "studio", "chambre moderne": "chambre", "room": "chambre", "house": "maison",
    "studio apartment": "studio", "single room": "chambre", "home": "maison",
}
# Les types restent stockés en français ; seul l'affichage anglais les traduit.
PROPERTY_TYPE_LABELS_EN = {
    "studio": "studio", "chambre": "room", "appartement": "apartment", "maison": "house",
    "villa": "villa", "duplex": "duplex",
}
MESSAGES: dict[str, dict[str, str]] = {
    "fr": {
        "per_month": "{amount} par mois",
        "sale_price": "{amount} (prix de vente)",
        "rent_or_sale_unknown": "{amount} (location ou vente non précisée)",
        "notice_neighborhood": "{name} est un quartier de {city} : recherche à {city}.",
        "notice_rejected": "Valeur non retenue car invalide : {fields}.",
        "relax_budget": "augmenter le budget maximum (actuellement {budget})",
        "relax_bedrooms": "réduire le nombre de chambres (actuellement {bedrooms})",
        "relax_type": "accepter un autre type que « {property_type} »",
        "relax_furnished": "ne plus exiger un logement meublé ou non meublé",
        "relax_min_rent": "retirer le loyer minimum",
        "relax_neighborhood": "chercher dans d'autres quartiers que {neighborhood}",
        "relax_city": "chercher dans une autre ville que {city}",
        "default_title": "Annonce {position}",
        "located_in": "Situé à {city}.",
        "verify_city": "Ville non précisée par l'annonce : vérifiez qu'elle est à {city}.",
        "verify_type": "Type de logement non précisé par l'annonce : vérifiez qu'il s'agit bien d'un(e) {property_type}.",
        "type_is": "Type de logement : {property_type}.",
        "verify_currency": "Prix de {price} : comparez-le vous-même à votre budget ({budget}), aucune conversion n'est faite.",
        "rent_in_budget": "Loyer de {price}, dans votre budget (maximum {budget}).",
        "price_in_budget": "Prix de {price}, dans votre budget (maximum {budget}).",
        "below_budget": "Prix {percent} % sous votre budget maximum.",
        "verify_neighborhood": "Quartier non renseigné par l'annonce.",
        "in_neighborhood": "Dans le quartier souhaité ({neighborhood}).",
        "other_neighborhood": "Situé à {neighborhood}, pas à {wanted}.",
        "verify_bedrooms": "Nombre de chambres non renseigné par l'annonce.",
        "exact_bedrooms": "{bedrooms} chambre(s), comme demandé.",
        "more_bedrooms": "{bedrooms} chambres (vous en demandiez au moins {wanted}).",
        "water_confirmed": "Accès à l'eau indiqué par l'annonce.",
        "electricity_confirmed": "Accès à l'électricité indiqué par l'annonce.",
        "verify_water": "Accès à l'eau non précisé par l'annonce.",
        "verify_electricity": "Accès à l'électricité non précisé par l'annonce.",
        "furnished_true": "meublé",
        "furnished_false": "non meublé",
        "verify_furnished": "L'annonce ne précise pas si le logement est {wanted}.",
        "furnished_match": "Logement {wanted}, comme souhaité.",
        "preference_mentioned": "« {preference} » est mentionné dans l'annonce.",
        "verify_preference": "« {preference} » : non mentionné dans l'annonce.",
        "recent": "Annonce publiée ou vue récemment.",
        "missing_neighborhood": "Quartier",
        "missing_bedrooms": "Nombre de chambres",
        "missing_bathrooms": "Nombre de salles de bain",
        "missing_furnished": "Logement meublé ou non",
        "missing_water_available": "Accès à l'eau",
        "missing_electricity_available": "Accès à l'électricité",
        "missing_last_seen": "Date de publication",
        "risk_unknown_date": "Date de publication inconnue : disponibilité à confirmer.",
        "risk_old": "Annonce vue il y a {age} jours : elle est peut-être déjà louée.",
        "risk_no_source": "Source de l'annonce inconnue.",
        "risk_few_details": "Annonce peu détaillée : plusieurs informations clés manquent.",
        "risk_low_price": "Prix nettement inférieur aux annonces comparables : signal potentiel, à vérifier avant tout paiement.",
    },
    "en": {
        "per_month": "{amount} per month",
        "sale_price": "{amount} (sale price)",
        "rent_or_sale_unknown": "{amount} (rent or sale not specified)",
        "notice_neighborhood": "{name} is a neighborhood of {city}: searching in {city}.",
        "notice_rejected": "Value not kept because it is invalid: {fields}.",
        "relax_budget": "raise the maximum budget (currently {budget})",
        "relax_bedrooms": "lower the number of bedrooms (currently {bedrooms})",
        "relax_type": "accept another type than \"{property_type}\"",
        "relax_furnished": "stop requiring a furnished or unfurnished home",
        "relax_min_rent": "remove the minimum rent",
        "relax_neighborhood": "search in other neighborhoods than {neighborhood}",
        "relax_city": "search in another city than {city}",
        "default_title": "Listing {position}",
        "located_in": "Located in {city}.",
        "verify_city": "City not stated in the listing: check that it is in {city}.",
        "verify_type": "Property type not stated in the listing: check that it is a {property_type}.",
        "type_is": "Property type: {property_type}.",
        "verify_currency": "Price of {price}: compare it with your budget ({budget}) yourself, no conversion is made.",
        "rent_in_budget": "Rent of {price}, within your budget (maximum {budget}).",
        "price_in_budget": "Price of {price}, within your budget (maximum {budget}).",
        "below_budget": "Price {percent}% below your maximum budget.",
        "verify_neighborhood": "Neighborhood not stated in the listing.",
        "in_neighborhood": "In the neighborhood you want ({neighborhood}).",
        "other_neighborhood": "Located in {neighborhood}, not in {wanted}.",
        "verify_bedrooms": "Number of bedrooms not stated in the listing.",
        "exact_bedrooms": "{bedrooms} bedroom(s), as requested.",
        "more_bedrooms": "{bedrooms} bedrooms (you asked for at least {wanted}).",
        "water_confirmed": "Water access stated in the listing.",
        "electricity_confirmed": "Electricity access stated in the listing.",
        "verify_water": "Water access not stated in the listing.",
        "verify_electricity": "Electricity access not stated in the listing.",
        "furnished_true": "furnished",
        "furnished_false": "unfurnished",
        "verify_furnished": "The listing does not say whether the home is {wanted}.",
        "furnished_match": "Home is {wanted}, as you wished.",
        "preference_mentioned": "\"{preference}\" is mentioned in the listing.",
        "verify_preference": "\"{preference}\": not mentioned in the listing.",
        "recent": "Listing posted or seen recently.",
        "missing_neighborhood": "Neighborhood",
        "missing_bedrooms": "Number of bedrooms",
        "missing_bathrooms": "Number of bathrooms",
        "missing_furnished": "Furnished or not",
        "missing_water_available": "Water access",
        "missing_electricity_available": "Electricity access",
        "missing_last_seen": "Publication date",
        "risk_unknown_date": "Publication date unknown: availability to be confirmed.",
        "risk_old": "Listing seen {age} days ago: it may already be rented.",
        "risk_no_source": "Listing source unknown.",
        "risk_few_details": "Listing with few details: several key facts are missing.",
        "risk_low_price": "Price well below comparable listings: potential signal, to verify before any payment.",
    },
}
CURRENCY_ALIASES = {
    "FCFA": "XAF", "CFA": "XAF", "F": "XAF", "€": "EUR", "EURO": "EUR", "EUROS": "EUR",
    "$": "USD", "DOLLAR": "USD", "DOLLARS": "USD", "£": "GBP",
}
CAMEROON_CITIES = (
    "Douala", "Yaoundé", "Bafoussam", "Bamenda", "Garoua", "Maroua",
    "Ngaoundéré", "Bertoua", "Ebolowa", "Kribi", "Limbe", "Buea",
)
# Mots trop vagues pour prouver qu'une préférence est mentionnée dans une annonce.
GENERIC_WORDS = {
    "avec", "pour", "dans", "proche", "pres", "bien", "bonne", "bon", "tres",
    "plus", "sans", "avoir", "etre", "quartier", "logement", "maison", "zone",
}
MAX_PREFERENCES = 8


@dataclass(frozen=True)
class RankingWeights:
    """Points d'adéquation : ils ordonnent une recherche, ce n'est pas une note de qualité."""

    neighborhood_match: int = 30
    exact_bedrooms: int = 15
    extra_bedrooms: int = 5
    confirmed_amenity: int = 10
    furnished_match: int = 5
    budget_headroom_max: int = 10
    preference_mentioned: int = 5
    recent_listing: int = 3
    known_detail: int = 1
    recent_days: int = 30
    stale_after_days: int = 60
    low_price_ratio: float = 0.5
    min_comparables: int = 4


class InputError(ValueError):
    """Entrée invalide : le message est renvoyé tel quel à l'agent."""


# --- Texte et lieux -----------------------------------------------------------------------

def normalize_text(value: str) -> str:
    """Minuscules sans accents, pour comparer « Yaoundé » et « yaounde »."""
    decomposed = unicodedata.normalize("NFKD", value.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


CANONICAL_CITIES = {normalize_text(name): name for name in CAMEROON_CITIES}


def canonical_city(name: str) -> str:
    return CANONICAL_CITIES.get(normalize_text(name), name.strip())


def load_neighborhoods(path: Path = NEIGHBORHOODS_FILE) -> dict[str, tuple[str, str]]:
    """Clé normalisée (sans accents ni tirets) → (orthographe de référence, ville)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        normalize_text(name).replace("-", " "): (name, city)
        for city, names in data["unambiguous_neighborhoods"].items()
        for name in names
    }


KNOWN_NEIGHBORHOODS = load_neighborhoods()


def known_neighborhood(name: str) -> tuple[str, str] | None:
    return KNOWN_NEIGHBORHOODS.get(normalize_text(name).replace("-", " "))


def validate_language(lang: Any) -> str:
    if lang is None:
        return DEFAULT_LANGUAGE
    code = str(lang).strip().lower()[:2]
    if code not in LANGUAGES:
        raise InputError("lang doit valoir fr ou en")
    return code


def message(lang: str, key: str, **params: Any) -> str:
    """Texte destiné à l'utilisateur, en français ou en anglais."""
    return MESSAGES[lang][key].format(**params)


def property_type_label(property_type: str, lang: str) -> str:
    return PROPERTY_TYPE_LABELS_EN.get(property_type, property_type) if lang == "en" else property_type


def format_money(amount: int, currency: str) -> str:
    label = "FCFA" if currency in ("XAF", "XOF") else currency
    return f"{amount:,}".replace(",", " ") + f" {label}"


# --- Validation des critères --------------------------------------------------------------

def empty_criteria() -> dict[str, Any]:
    criteria: dict[str, Any] = {name: None for name in CRITERIA_FIELDS}
    criteria["preferences"] = []
    return criteria


def _optional_text(value: Any, name: str, max_length: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InputError(f"{name} doit être un texte")
    text = value.strip()
    if len(text) > max_length:
        raise InputError(f"{name} est trop long")
    return text or None


def _optional_int(value: Any, name: str, maximum: int | None = None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise InputError(f"{name} doit être un entier")
    number = int(value)
    if number < 0 or (maximum is not None and number > maximum):
        raise InputError(f"{name} hors limites")
    return number


def _optional_bool(value: Any, name: str) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    raise InputError(f"{name} doit valoir true, false ou null")


def validate_field(name: str, value: Any) -> Any:
    """Valeur normalisée d'un champ de critère, ou InputError."""
    if name == "country":
        text = _optional_text(value, name, 2)
        if text is not None and not re.fullmatch(r"[A-Z]{2}", text.upper()):
            raise InputError("country doit être un code ISO à 2 lettres")
        return text.upper() if text else None
    if name == "currency":
        text = _optional_text(value, name, 10)
        if text is None:
            return None
        code = CURRENCY_ALIASES.get(text.upper(), text.upper())
        if not re.fullmatch(r"[A-Z]{3}", code):
            raise InputError("currency doit être un code ISO à 3 lettres")
        return code
    if name == "city":
        text = _optional_text(value, name, 80)
        return canonical_city(text) if text else None
    if name == "neighborhood":
        return _optional_text(value, name, 120)
    if name == "property_type":
        text = _optional_text(value, name, 40)
        if text is None:
            return None
        lowered = text.casefold()
        return PROPERTY_TYPE_SYNONYMS.get(lowered, lowered)
    if name in ("min_rent", "max_rent"):
        return _optional_int(value, name)
    if name == "bedrooms":
        return _optional_int(value, name, 20)
    if name == "transaction":
        if value not in (None, "rent", "sale"):
            raise InputError("transaction doit valoir rent, sale ou null")
        return value
    if name in ("water_available", "electricity_available", "furnished"):
        return _optional_bool(value, name)
    if name == "preferences":
        if value is None:
            return []
        if not isinstance(value, list):
            raise InputError("preferences doit être une liste")
        cleaned: list[str] = []
        for item in value:
            text = str(item).strip()[:80]
            if text and text.casefold() not in (seen.casefold() for seen in cleaned):
                cleaned.append(text)
        return cleaned[:MAX_PREFERENCES]
    raise InputError(f"champ inconnu : {name}")


def validate_criteria(raw: dict[str, Any]) -> dict[str, Any]:
    criteria = {name: validate_field(name, raw.get(name)) for name in CRITERIA_FIELDS}
    if (
        criteria["min_rent"] is not None
        and criteria["max_rent"] is not None
        and criteria["min_rent"] > criteria["max_rent"]
    ):
        raise InputError("Le loyer minimum ne peut pas dépasser le loyer maximum.")
    return criteria


def budget_currency(criteria: dict[str, Any]) -> str:
    return criteria.get("currency") or LOCAL_CURRENCY


# --- Fusion -------------------------------------------------------------------------------

def merge_criteria(
    current: dict[str, Any], extraction: dict[str, Any], lang: str = DEFAULT_LANGUAGE
) -> tuple[dict[str, Any], list[str]]:
    """Fusionne une extraction dans les critères connus ; une valeur invalide est ignorée et signalée."""
    merged = validate_criteria(current)
    for name in extraction.get("remove_fields") or []:
        if name in CRITERIA_FIELDS:
            merged[name] = [] if name == "preferences" else None

    raw_updates = extraction.get("updates") or {}
    if not isinstance(raw_updates, dict):
        raise InputError("updates doit être un objet JSON")
    # Les chaînes vides valent null : le modèle les envoie souvent à la place.
    updates = {
        name: value for name, value in raw_updates.items()
        if name in CRITERIA_FIELDS and value is not None
        and not (isinstance(value, str) and not value.strip())
    }
    _keep_place_consistent(merged, updates)
    if "preferences" in updates and isinstance(updates["preferences"], list):
        updates["preferences"] = merged["preferences"] + updates["preferences"]

    # Si l'utilisateur change une borne du budget, l'autre borne contradictoire est retirée.
    new_max, new_min = updates.get("max_rent"), updates.get("min_rent")
    if isinstance(new_max, int) and new_min is None and (merged["min_rent"] or 0) > new_max:
        merged["min_rent"] = None
    if isinstance(new_min, int) and new_max is None and merged["max_rent"] is not None:
        if merged["max_rent"] < new_min:
            merged["max_rent"] = None

    notices: list[str] = []
    rejected: list[str] = []
    for name, value in updates.items():
        candidate = {**merged, name: value}
        try:
            merged = validate_criteria(candidate)
        except InputError:
            rejected.append(FIELD_LABELS[lang][name])
    if rejected:
        notices.append(message(lang, "notice_rejected", fields=", ".join(rejected)))

    merged, notice = locate_neighborhood(merged, lang)
    if notice:
        notices.append(notice)
    return merged, notices


def _keep_place_consistent(merged: dict[str, Any], updates: dict[str, Any]) -> None:
    """Ville et pays vont ensemble : changer l'un ne garde pas un autre pays ou une autre ville."""
    city = updates.get("city")
    if isinstance(city, str) and "country" not in updates:
        if normalize_text(city) in CANONICAL_CITIES:
            updates["country"] = LOCAL_COUNTRY
        elif normalize_text(city) != normalize_text(merged.get("city") or ""):
            merged["country"] = None
    country = str(updates.get("country", "")).strip().upper()
    if country and country != (merged.get("country") or "") and "city" not in updates:
        merged["city"] = None
        merged["neighborhood"] = None


def locate_neighborhood(
    criteria: dict[str, Any], lang: str = DEFAULT_LANGUAGE
) -> tuple[dict[str, Any], str | None]:
    """Complète la ville d'un quartier connu et corrige un quartier donné comme ville."""
    if criteria["city"] is not None:
        found = known_neighborhood(criteria["city"])
        if found is None:
            return criteria, None
        name, city = found
        updated = {**criteria, "city": city, "country": LOCAL_COUNTRY,
                   "neighborhood": criteria["neighborhood"] or name}
        return updated, message(lang, "notice_neighborhood", name=name, city=city)
    if criteria["neighborhood"] is not None:
        found = known_neighborhood(criteria["neighborhood"])
        if found is not None:
            name, city = found
            updated = {**criteria, "city": city, "country": LOCAL_COUNTRY}
            return updated, message(lang, "notice_neighborhood", name=name, city=city)
    return criteria, None


def missing_essentials(criteria: dict[str, Any]) -> list[str]:
    """Informations à demander, dans l'ordre : d'abord la ville, puis le budget."""
    missing = []
    local = criteria["country"] in (None, LOCAL_COUNTRY)
    if criteria["city"] is None and (local or criteria["country"] is None):
        missing.append("city")
    if criteria["max_rent"] is None:
        missing.append("max_rent")
    return missing


def relaxation_suggestions(criteria: dict[str, Any], lang: str = DEFAULT_LANGUAGE) -> list[str]:
    suggestions: list[str] = []
    if criteria["max_rent"] is not None:
        budget = format_money(criteria["max_rent"], budget_currency(criteria))
        suggestions.append(message(lang, "relax_budget", budget=budget))
    if criteria["bedrooms"]:
        suggestions.append(message(lang, "relax_bedrooms", bedrooms=criteria["bedrooms"]))
    if criteria["property_type"]:
        label = property_type_label(criteria["property_type"], lang)
        suggestions.append(message(lang, "relax_type", property_type=label))
    if criteria["furnished"] is not None:
        suggestions.append(message(lang, "relax_furnished"))
    if criteria["min_rent"] is not None:
        suggestions.append(message(lang, "relax_min_rent"))
    if criteria["neighborhood"]:
        suggestions.append(message(lang, "relax_neighborhood", neighborhood=criteria["neighborhood"]))
    if criteria["city"]:
        suggestions.append(message(lang, "relax_city", city=criteria["city"]))
    return suggestions


# --- Annonces -----------------------------------------------------------------------------

def validate_listing(raw: Any, position: int, lang: str = DEFAULT_LANGUAGE) -> dict[str, Any]:
    """Annonce normalisée. Une donnée absente reste None, jamais convertie en False."""
    if not isinstance(raw, dict):
        raise InputError(f"annonce n°{position} : objet JSON attendu")
    try:
        price = _optional_int(raw.get("price"), "price")
        if price is None:
            raise InputError("price est obligatoire")
        city = _optional_text(raw.get("city"), "city", 80)
        listing = {
            "id": str(raw.get("id") or position),
            "title": _optional_text(raw.get("title"), "title", 200)
            or message(lang, "default_title", position=position),
            "description": _optional_text(raw.get("description"), "description", 4000),
            "city": canonical_city(city) if city else None,
            "neighborhood": _optional_text(raw.get("neighborhood"), "neighborhood", 120),
            "property_type": validate_field("property_type", raw.get("property_type"))
            or UNSPECIFIED_TYPE,
            "price": price,
            "currency": validate_field("currency", raw.get("currency")) or LOCAL_CURRENCY,
            "transaction": validate_field("transaction", raw.get("transaction", "rent")),
            "bedrooms": _optional_int(raw.get("bedrooms"), "bedrooms", 50),
            "bathrooms": _optional_int(raw.get("bathrooms"), "bathrooms", 50),
            "furnished": _optional_bool(raw.get("furnished"), "furnished"),
            "water_available": _optional_bool(raw.get("water_available"), "water_available"),
            "electricity_available": _optional_bool(
                raw.get("electricity_available"), "electricity_available"
            ),
            "location_description": _optional_text(
                raw.get("location_description"), "location_description", 500
            ),
            "source": _optional_text(raw.get("source"), "source", 500),
            "contact": _optional_text(raw.get("contact"), "contact", 200),
            "last_seen": _parse_date(raw.get("last_seen")),
            "withdrawn": raw.get("withdrawn") is True,
        }
    except InputError as error:
        raise InputError(f"annonce n°{position} : {error}") from error
    if listing["city"] and listing["neighborhood"] is None:
        found = known_neighborhood(listing["city"])
        if found:
            listing["neighborhood"], listing["city"] = found
    elif listing["city"] is None and listing["neighborhood"]:
        found = known_neighborhood(listing["neighborhood"])
        if found:
            listing["city"] = found[1]
    return listing


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as error:
        raise InputError("last_seen doit être une date AAAA-MM-JJ") from error


def format_price(listing: dict[str, Any], lang: str = DEFAULT_LANGUAGE) -> str:
    amount = format_money(listing["price"], listing["currency"])
    if listing["transaction"] == "rent":
        return message(lang, "per_month", amount=amount)
    if listing["transaction"] == "sale":
        return message(lang, "sale_price", amount=amount)
    return message(lang, "rent_or_sale_unknown", amount=amount)


def comparable_price(listing: dict[str, Any], currency: str) -> int | None:
    """Prix dans la monnaie du budget, ou None : aucune conversion n'est faite."""
    return listing["price"] if listing["currency"] == currency else None


def satisfies_mandatory_criteria(listing: dict[str, Any], criteria: dict[str, Any]) -> bool:
    """Une donnée inconnue ne fait pas échouer un critère : seule une valeur contraire exclut."""
    if listing["withdrawn"]:
        return False
    if criteria["city"] and listing["city"]:
        if normalize_text(listing["city"]) != normalize_text(criteria["city"]):
            return False
    if (
        criteria["property_type"]
        and listing["property_type"] != UNSPECIFIED_TYPE
        and normalize_text(listing["property_type"]) != criteria["property_type"]
    ):
        return False
    if criteria["transaction"] and listing["transaction"] not in (None, criteria["transaction"]):
        return False
    price = comparable_price(listing, budget_currency(criteria))
    if price is not None and criteria["min_rent"] is not None and price < criteria["min_rent"]:
        return False
    if price is not None and criteria["max_rent"] is not None and price > criteria["max_rent"]:
        return False
    if (
        criteria["bedrooms"] is not None
        and listing["bedrooms"] is not None
        and listing["bedrooms"] < criteria["bedrooms"]
    ):
        return False
    if criteria["water_available"] and listing["water_available"] is False:
        return False
    if criteria["electricity_available"] and listing["electricity_available"] is False:
        return False
    if criteria["furnished"] is not None and listing["furnished"] not in (None, criteria["furnished"]):
        return False
    return True


# --- Classement ---------------------------------------------------------------------------

@dataclass
class Ranked:
    listing: dict[str, Any]
    match_points: int = 0
    reasons: list[str] = field(default_factory=list)
    tradeoffs: list[str] = field(default_factory=list)
    to_verify: list[str] = field(default_factory=list)


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", normalize_text(text))
    return [word for word in words if len(word) >= 4 and word not in GENERIC_WORDS]


def is_mentioned(preference: str, listing: dict[str, Any]) -> bool:
    """Vrai si un mot significatif de la préférence apparaît dans le texte de l'annonce."""
    text = " ".join(filter(None, (listing["description"], listing["location_description"])))
    stems = {word[:6] for word in _keywords(text)}
    return any(word[:6] in stems for word in _keywords(preference))


def evaluate(
    listing: dict[str, Any], criteria: dict[str, Any], today: date, weights: RankingWeights,
    lang: str = DEFAULT_LANGUAGE,
) -> Ranked:
    result = Ranked(listing=listing)
    currency = budget_currency(criteria)

    if criteria["city"]:
        if listing["city"]:
            result.reasons.append(message(lang, "located_in", city=listing["city"]))
        else:
            result.to_verify.append(message(lang, "verify_city", city=criteria["city"]))
    if criteria["property_type"]:
        if listing["property_type"] == UNSPECIFIED_TYPE:
            wanted_type = property_type_label(criteria["property_type"], lang)
            result.to_verify.append(message(lang, "verify_type", property_type=wanted_type))
        else:
            listing_type = property_type_label(listing["property_type"], lang)
            result.reasons.append(message(lang, "type_is", property_type=listing_type))
    if criteria["max_rent"] is not None:
        budget = format_money(criteria["max_rent"], currency)
        price = comparable_price(listing, currency)
        price_label = format_price(listing, lang)
        if price is None:
            result.to_verify.append(message(lang, "verify_currency", price=price_label, budget=budget))
        else:
            key = "price_in_budget" if listing["transaction"] == "sale" else "rent_in_budget"
            result.reasons.append(message(lang, key, price=price_label, budget=budget))
            headroom = (criteria["max_rent"] - price) / criteria["max_rent"] if criteria["max_rent"] else 0
            result.match_points += round(weights.budget_headroom_max * max(headroom, 0))
            if headroom >= 0.10:
                result.reasons.append(message(lang, "below_budget", percent=round(headroom * 100)))

    if criteria["neighborhood"]:
        if not listing["neighborhood"]:
            result.to_verify.append(message(lang, "verify_neighborhood"))
        elif normalize_text(criteria["neighborhood"]) in normalize_text(listing["neighborhood"]):
            result.match_points += weights.neighborhood_match
            result.reasons.append(message(lang, "in_neighborhood", neighborhood=listing["neighborhood"]))
        else:
            result.tradeoffs.append(
                message(lang, "other_neighborhood", neighborhood=listing["neighborhood"],
                        wanted=criteria["neighborhood"])
            )

    if criteria["bedrooms"] is not None:
        bedrooms = listing["bedrooms"]
        if bedrooms is None:
            result.to_verify.append(message(lang, "verify_bedrooms"))
        elif bedrooms == criteria["bedrooms"]:
            result.match_points += weights.exact_bedrooms
            result.reasons.append(message(lang, "exact_bedrooms", bedrooms=bedrooms))
        else:
            result.match_points += weights.extra_bedrooms
            result.reasons.append(
                message(lang, "more_bedrooms", bedrooms=bedrooms, wanted=criteria["bedrooms"])
            )

    for required, value, amenity in (
        (criteria["water_available"], listing["water_available"], "water"),
        (criteria["electricity_available"], listing["electricity_available"], "electricity"),
    ):
        if not required:
            continue
        if value is True:
            result.match_points += weights.confirmed_amenity
            result.reasons.append(message(lang, f"{amenity}_confirmed"))
        else:
            result.to_verify.append(message(lang, f"verify_{amenity}"))

    if criteria["furnished"] is not None:
        wanted = message(lang, "furnished_true" if criteria["furnished"] else "furnished_false")
        if listing["furnished"] is None:
            result.to_verify.append(message(lang, "verify_furnished", wanted=wanted))
        elif listing["furnished"] == criteria["furnished"]:
            result.match_points += weights.furnished_match
            result.reasons.append(message(lang, "furnished_match", wanted=wanted))

    for preference in criteria["preferences"]:
        if is_mentioned(preference, listing):
            result.match_points += weights.preference_mentioned
            result.reasons.append(message(lang, "preference_mentioned", preference=preference))
        else:
            result.to_verify.append(message(lang, "verify_preference", preference=preference))

    if listing["last_seen"] is not None and (today - listing["last_seen"]).days <= weights.recent_days:
        result.match_points += weights.recent_listing
        result.reasons.append(message(lang, "recent"))
    known = sum(
        listing[name] is not None
        for name in ("bedrooms", "bathrooms", "furnished", "water_available", "electricity_available")
    )
    result.match_points += known * weights.known_detail
    return result


INFORMATION_FIELDS = (
    "neighborhood", "bedrooms", "bathrooms", "furnished", "water_available",
    "electricity_available", "last_seen",
)


def missing_information(listing: dict[str, Any], lang: str = DEFAULT_LANGUAGE) -> list[str]:
    return [message(lang, f"missing_{name}") for name in INFORMATION_FIELDS if listing[name] is None]


def risk_signals(
    listing: dict[str, Any], batch: list[dict[str, Any]], today: date, weights: RankingWeights,
    lang: str = DEFAULT_LANGUAGE,
) -> list[str]:
    """Signaux potentiels à vérifier, jamais une preuve d'arnaque."""
    signals: list[str] = []
    if listing["last_seen"] is None:
        signals.append(message(lang, "risk_unknown_date"))
    elif (today - listing["last_seen"]).days > weights.stale_after_days:
        signals.append(message(lang, "risk_old", age=(today - listing["last_seen"]).days))
    if not listing["source"]:
        signals.append(message(lang, "risk_no_source"))
    if len(missing_information(listing, lang)) >= 4:
        signals.append(message(lang, "risk_few_details"))
    comparables = [
        other["price"] for other in batch
        if other["id"] != listing["id"]
        and other["city"] == listing["city"]
        and other["property_type"] == listing["property_type"]
        and other["bedrooms"] == listing["bedrooms"]
        and other["currency"] == listing["currency"]
        and other["transaction"] == listing["transaction"]
    ]
    if len(comparables) >= weights.min_comparables:
        if listing["price"] < statistics.median(comparables) * weights.low_price_ratio:
            signals.append(message(lang, "risk_low_price"))
    return signals


def rank_listings(
    criteria: dict[str, Any], raw_listings: list[Any], today: date, limit: int = 10,
    weights: RankingWeights | None = None, lang: str = DEFAULT_LANGUAGE,
) -> dict[str, Any]:
    weights = weights or RankingWeights()
    listings = [
        validate_listing(raw, position, lang) for position, raw in enumerate(raw_listings, start=1)
    ]
    matching = [item for item in listings if satisfies_mandatory_criteria(item, criteria)]
    ranked = [evaluate(item, criteria, today, weights, lang) for item in matching]
    # Départage reproductible : points, puis prix le plus bas, puis identifiant.
    ranked.sort(key=lambda item: (-item.match_points, item.listing["price"], item.listing["id"]))
    results = [
        {
            "rank": position,
            "id": item.listing["id"],
            "title": item.listing["title"],
            "price_label": format_price(item.listing, lang),
            "match_points": item.match_points,
            "reasons": item.reasons,
            "tradeoffs": item.tradeoffs,
            "to_verify": item.to_verify,
            "missing_information": missing_information(item.listing, lang),
            "risk_signals": risk_signals(item.listing, matching, today, weights, lang),
            "source": item.listing["source"],
            "contact": item.listing["contact"],
        }
        for position, item in enumerate(ranked[:limit], start=1)
    ]
    return {
        "language": lang,
        "total_listings": len(listings),
        "total_matching": len(matching),
        "excluded": len(listings) - len(matching),
        "results": results,
        "relaxation_suggestions": relaxation_suggestions(criteria, lang) if not matching else [],
    }


# --- Ligne de commande --------------------------------------------------------------------

def _read_json(path_or_dash: str) -> Any:
    if path_or_dash == "-":
        text = sys.stdin.buffer.read().decode("utf-8-sig")
    else:
        text = Path(path_or_dash).read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(f"JSON invalide ({path_or_dash}) : {error}") from error


def _load_state(path: Path) -> tuple[dict[str, Any], str | None]:
    """Critères enregistrés et langue de la conversation (None si jamais enregistrée)."""
    if not path.exists():
        return empty_criteria(), None
    data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    language = data.get("language") if "criteria" in data else None
    saved = validate_language(language) if language else None
    return validate_criteria(data.get("criteria", data)), saved


def command_merge(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.criteria)
    current, saved_language = _load_state(path)
    extraction = _read_json(args.extraction)
    if not isinstance(extraction, dict):
        raise InputError("l'extraction doit être un objet JSON")
    lang = validate_language(args.lang or extraction.get("language") or saved_language)
    merged, notices = merge_criteria(current, extraction, lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"language": lang, "criteria": merged}
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "intent": extraction.get("intent", "search"),
        "language": lang,
        "criteria": merged,
        "notices": notices,
        "missing_essentials": missing_essentials(merged),
        "clarification_question": extraction.get("clarification_question"),
    }


def command_rank(args: argparse.Namespace) -> dict[str, Any]:
    criteria, saved_language = _load_state(Path(args.criteria))
    lang = validate_language(args.lang or saved_language)
    listings = _read_json(args.listings)
    if isinstance(listings, dict):
        listings = listings.get("listings", [])
    if not isinstance(listings, list):
        raise InputError("le fichier d'annonces doit contenir une liste")
    today = date.fromisoformat(args.today) if args.today else date.today()
    output = rank_listings(criteria, listings, today, args.limit, lang=lang)
    output["criteria"] = criteria
    return output


def main(argv: list[str] | None = None) -> int:
    # Sortie UTF-8 même sous Windows, où la console utilise souvent cp1252.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    merge = commands.add_parser("merge", help="fusionner une extraction dans les critères")
    merge.add_argument("--criteria", required=True, help="fichier JSON des critères (créé s'il manque)")
    merge.add_argument("--extraction", required=True, help="fichier JSON de l'extraction, ou - pour stdin")
    merge.add_argument("--lang", choices=LANGUAGES, help="langue des messages (défaut : celle enregistrée, sinon fr)")
    rank = commands.add_parser("rank", help="filtrer et classer des annonces")
    rank.add_argument("--lang", choices=LANGUAGES, help="langue des messages (défaut : celle enregistrée, sinon fr)")
    rank.add_argument("--criteria", required=True)
    rank.add_argument("--listings", required=True, help="fichier JSON des annonces, ou - pour stdin")
    rank.add_argument("--limit", type=int, default=10)
    rank.add_argument("--today", help="date de référence AAAA-MM-JJ (défaut : aujourd'hui)")
    args = parser.parse_args(argv)
    try:
        output = command_merge(args) if args.command == "merge" else command_rank(args)
    except (InputError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
