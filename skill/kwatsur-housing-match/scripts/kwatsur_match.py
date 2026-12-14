#!/usr/bin/env python3
"""Kwatsur housing match: merge rental criteria, filter and rank listings with explanations.

Works in any country; built and tested for Cameroon (Douala, Yaoundé) and the United States.
Standard library only. Places are resolved automatically with OpenStreetMap Nominatim
(results cached in .kwatsur/geocache.json, at most one request per second). With --offline,
or KWATSUR_OFFLINE=1, no network call is made and unknown places simply stay unknown.

Commands:
  merge   --criteria FILE --extraction FILE|- [--lang fr|en] [--offline]
          merge one extraction into the saved criteria
  rank    --criteria FILE --listings FILE|- [--limit N] [--today YYYY-MM-DD] [--lang fr|en] [--offline]
          filter and rank listings
  locate  --query TEXT [--lang fr|en] [--offline]
          show where a place name points (to help ask the user a clarifying question)
  publish --listing FILE|- [--photo PATH[:ROOM]]... [--api-url URL]
          send one rental listing (and its photos) to Kwatsur, where an administrator reviews it
  status  [--id N] [--api-url URL]
          review status of the listings published from this folder

Every command prints one JSON object on stdout. Messages for the end user are in French
(default) or English. The language given to `merge` is saved with the criteria and reused
by `rank` unless --lang overrides it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import unicodedata
import uuid
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.1"
LANGUAGES = ("fr", "en")
DEFAULT_LANGUAGE = "fr"
UNSPECIFIED_TYPE = "unspecified"
MAX_PREFERENCES = 8
MAX_LISTING_LOOKUPS = 20

CRITERIA_FIELDS = (
    "country", "city", "neighborhood", "property_type", "min_rent", "max_rent", "currency",
    "transaction", "bedrooms", "bathrooms", "furnished", "water_available",
    "electricity_available", "utilities_included", "pets_allowed", "preferences",
)
# Équipements exigibles : une valeur contraire connue exclut l'annonce.
AMENITIES = ("water_available", "electricity_available", "utilities_included", "pets_allowed")

PROPERTY_TYPES = ("studio", "room", "apartment", "house", "villa", "duplex", "condo", "townhouse")
PROPERTY_TYPE_SYNONYMS = {
    "chambre": "room", "chambre moderne": "room", "single room": "room", "private room": "room",
    "appartement": "apartment", "appart": "apartment", "flat": "apartment", "apt": "apartment",
    "maison": "house", "home": "house", "single family home": "house", "single-family home": "house",
    "studio moderne": "studio", "studio apartment": "studio", "efficiency": "studio",
    "condominium": "condo", "town house": "townhouse", "maison de ville": "townhouse",
}
PROPERTY_TYPE_LABELS = {
    "fr": {"studio": "studio", "room": "chambre", "apartment": "appartement", "house": "maison",
           "villa": "villa", "duplex": "duplex", "condo": "condo", "townhouse": "maison de ville"},
    "en": {name: name for name in PROPERTY_TYPES},
}
CURRENCY_ALIASES = {
    "FCFA": "XAF", "CFA": "XAF", "F CFA": "XAF", "$": "USD", "US$": "USD", "DOLLAR": "USD",
    "DOLLARS": "USD", "€": "EUR", "EURO": "EUR", "EUROS": "EUR", "£": "GBP",
}
# Formulations qui accompagnent souvent les arnaques : un signal à vérifier, jamais une preuve.
PAYMENT_WARNING_TERMS = (
    "western union", "moneygram", "gift card", "carte cadeau", "wire transfer", "bitcoin", "crypto",
    "pay before viewing", "deposit before viewing", "payer avant la visite", "paiement d'avance",
    "avance pour reserver", "hors du pays", "out of the country",
)
# Mots trop vagues pour prouver qu'une préférence est mentionnée dans une annonce.
GENERIC_WORDS = {
    "avec", "pour", "dans", "proche", "pres", "bien", "bonne", "tres", "plus", "sans", "avoir",
    "etre", "quartier", "logement", "maison", "zone", "with", "near", "close", "good", "very",
    "have", "area", "home", "place", "nice",
}

FIELD_LABELS = {
    "fr": {
        "country": "pays", "currency": "monnaie du budget", "transaction": "location ou achat",
        "city": "ville", "neighborhood": "quartier", "property_type": "type de logement",
        "min_rent": "loyer minimum", "max_rent": "budget maximum", "bedrooms": "nombre de chambres",
        "bathrooms": "nombre de salles de bain", "furnished": "meublé",
        "water_available": "accès à l'eau", "electricity_available": "accès à l'électricité",
        "utilities_included": "charges comprises", "pets_allowed": "animaux acceptés",
        "preferences": "préférences",
    },
    "en": {
        "country": "country", "currency": "budget currency", "transaction": "rent or buy",
        "city": "city", "neighborhood": "neighborhood", "property_type": "property type",
        "min_rent": "minimum rent", "max_rent": "maximum budget", "bedrooms": "number of bedrooms",
        "bathrooms": "number of bathrooms", "furnished": "furnished",
        "water_available": "water access", "electricity_available": "electricity access",
        "utilities_included": "utilities included", "pets_allowed": "pets allowed",
        "preferences": "preferences",
    },
}

MESSAGES: dict[str, dict[str, str]] = {
    "fr": {
        "per_month": "{amount} par mois",
        "sale_price": "{amount} (prix de vente)",
        "rent_or_sale_unknown": "{amount} (location ou vente non précisée)",
        "notice_located": "{name} se trouve à {place} : recherche à {city}.",
        "notice_country": "{name} : recherche dans le pays {country}.",
        "notice_ambiguous": "« {name} » existe à plusieurs endroits ({options}) : précisez la ville.",
        "notice_not_found": "« {name} » n'a pas été trouvé par le service de localisation : vérifiez l'orthographe.",
        "notice_unavailable": "La localisation n'a pas pu être vérifiée automatiquement (service indisponible).",
        "notice_rejected": "Valeur non retenue car invalide : {fields}.",
        "relax_budget": "augmenter le budget maximum (actuellement {budget})",
        "relax_bedrooms": "réduire le nombre de chambres (actuellement {bedrooms})",
        "relax_bathrooms": "réduire le nombre de salles de bain (actuellement {bathrooms})",
        "relax_type": "accepter un autre type que « {property_type} »",
        "relax_furnished": "ne plus exiger un logement meublé ou non meublé",
        "relax_amenities": "ne plus exiger : {amenities}",
        "relax_min_rent": "retirer le loyer minimum",
        "relax_neighborhood": "chercher dans d'autres quartiers que {neighborhood}",
        "relax_city": "chercher dans une autre ville que {city}",
        "default_title": "Annonce {position}",
        "located_in": "Situé à {city}.",
        "city_from_lookup": "Quartier {neighborhood} retrouvé à {city} par le service de localisation.",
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
        "exact_bedrooms": "{count} chambre(s), comme demandé.",
        "more_bedrooms": "{count} chambres (vous en demandiez au moins {wanted}).",
        "verify_bathrooms": "Nombre de salles de bain non renseigné par l'annonce.",
        "exact_bathrooms": "{count} salle(s) de bain, comme demandé.",
        "more_bathrooms": "{count} salles de bain (vous en demandiez au moins {wanted}).",
        "water_available_confirmed": "Accès à l'eau indiqué par l'annonce.",
        "electricity_available_confirmed": "Accès à l'électricité indiqué par l'annonce.",
        "utilities_included_confirmed": "Charges comprises selon l'annonce.",
        "pets_allowed_confirmed": "Animaux acceptés selon l'annonce.",
        "verify_water_available": "Accès à l'eau non précisé par l'annonce.",
        "verify_electricity_available": "Accès à l'électricité non précisé par l'annonce.",
        "verify_utilities_included": "L'annonce ne dit pas si les charges sont comprises.",
        "verify_pets_allowed": "L'annonce ne dit pas si les animaux sont acceptés.",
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
        "missing_utilities_included": "Charges comprises ou non",
        "missing_pets_allowed": "Animaux acceptés ou non",
        "missing_last_seen": "Date de publication",
        "risk_unknown_date": "Date de publication inconnue : disponibilité à confirmer.",
        "risk_old": "Annonce vue il y a {age} jours : elle est peut-être déjà louée.",
        "risk_no_source": "Source de l'annonce inconnue.",
        "risk_few_details": "Annonce peu détaillée : plusieurs informations clés manquent.",
        "risk_low_price": "Prix nettement inférieur aux annonces comparables : signal potentiel, à vérifier avant tout paiement.",
        "risk_payment_request": "L'annonce évoque un paiement inhabituel ou avant la visite (« {term} ») : signal potentiel, ne payez rien avant d'avoir visité.",
    },
    "en": {
        "per_month": "{amount} per month",
        "sale_price": "{amount} (sale price)",
        "rent_or_sale_unknown": "{amount} (rent or sale not specified)",
        "notice_located": "{name} is in {place}: searching in {city}.",
        "notice_country": "{name}: searching in {country}.",
        "notice_ambiguous": "\"{name}\" exists in several places ({options}): please say which city.",
        "notice_not_found": "\"{name}\" was not found by the location service: check the spelling.",
        "notice_unavailable": "The location could not be checked automatically (service unavailable).",
        "notice_rejected": "Value not kept because it is invalid: {fields}.",
        "relax_budget": "raise the maximum budget (currently {budget})",
        "relax_bedrooms": "lower the number of bedrooms (currently {bedrooms})",
        "relax_bathrooms": "lower the number of bathrooms (currently {bathrooms})",
        "relax_type": "accept another type than \"{property_type}\"",
        "relax_furnished": "stop requiring a furnished or unfurnished home",
        "relax_amenities": "stop requiring: {amenities}",
        "relax_min_rent": "remove the minimum rent",
        "relax_neighborhood": "search in other neighborhoods than {neighborhood}",
        "relax_city": "search in another city than {city}",
        "default_title": "Listing {position}",
        "located_in": "Located in {city}.",
        "city_from_lookup": "Neighborhood {neighborhood} found in {city} by the location service.",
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
        "exact_bedrooms": "{count} bedroom(s), as requested.",
        "more_bedrooms": "{count} bedrooms (you asked for at least {wanted}).",
        "verify_bathrooms": "Number of bathrooms not stated in the listing.",
        "exact_bathrooms": "{count} bathroom(s), as requested.",
        "more_bathrooms": "{count} bathrooms (you asked for at least {wanted}).",
        "water_available_confirmed": "Water access stated in the listing.",
        "electricity_available_confirmed": "Electricity access stated in the listing.",
        "utilities_included_confirmed": "Utilities included according to the listing.",
        "pets_allowed_confirmed": "Pets allowed according to the listing.",
        "verify_water_available": "Water access not stated in the listing.",
        "verify_electricity_available": "Electricity access not stated in the listing.",
        "verify_utilities_included": "The listing does not say whether utilities are included.",
        "verify_pets_allowed": "The listing does not say whether pets are allowed.",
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
        "missing_utilities_included": "Utilities included or not",
        "missing_pets_allowed": "Pets allowed or not",
        "missing_last_seen": "Publication date",
        "risk_unknown_date": "Publication date unknown: availability to be confirmed.",
        "risk_old": "Listing seen {age} days ago: it may already be rented.",
        "risk_no_source": "Listing source unknown.",
        "risk_few_details": "Listing with few details: several key facts are missing.",
        "risk_low_price": "Price well below comparable listings: potential signal, to verify before any payment.",
        "risk_payment_request": "The listing mentions an unusual payment or paying before a visit (\"{term}\"): potential signal, pay nothing before visiting.",
    },
}


@dataclass(frozen=True)
class RankingWeights:
    """Points d'adéquation : ils ordonnent une recherche, ce n'est pas une note de qualité."""

    neighborhood_match: int = 30
    exact_rooms: int = 15
    extra_rooms: int = 5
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


# --- Texte, langue, montants --------------------------------------------------------------

def normalize_text(value: str) -> str:
    """Minuscules sans accents ni tirets, pour comparer « Yaoundé » et « yaounde »."""
    decomposed = unicodedata.normalize("NFKD", value.strip().casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[\s\-_'’.,]+", " ", plain).strip()


def same_place(first: str | None, second: str | None) -> bool:
    """Deux noms de lieu désignent-ils la même ville ? « New York » = « City of New York »."""
    if not first or not second:
        return False
    a, b = normalize_text(first), normalize_text(second)
    for prefix in ("city of ", "ville de "):
        a, b = a.removeprefix(prefix), b.removeprefix(prefix)
    a, b = a.removesuffix(" city"), b.removesuffix(" city")
    return a == b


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
    return PROPERTY_TYPE_LABELS[lang].get(property_type, property_type)


def format_count(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def format_money(amount: int, currency: str | None, lang: str = DEFAULT_LANGUAGE) -> str:
    """Montant lisible, sans aucune conversion de monnaie."""
    number = f"{amount:,}" if lang == "en" else f"{amount:,}".replace(",", " ")
    if currency in ("XAF", "XOF"):
        return f"{number} FCFA"
    symbols = {"USD": ("$", "$US"), "EUR": ("€", "€"), "GBP": ("£", "£")}
    if currency in symbols:
        english, french = symbols[currency]
        return f"{english}{number}" if lang == "en" else f"{number} {french}"
    return f"{number} {currency}" if currency else number


# --- Localisation automatique ---------------------------------------------------------------

@dataclass(frozen=True)
class Place:
    neighborhood: str | None
    city: str | None
    state: str | None
    country: str | None
    country_code: str | None
    display_name: str
    importance: float = 0.0


class Geocoder:
    """Sans service : aucune localisation automatique (mode hors ligne)."""

    attribution: str | None = None

    def search(self, query: str, lang: str) -> list[Place] | None:
        """Lieux correspondant à la requête ; None si le service n'est pas disponible."""
        return None


NEIGHBORHOOD_KEYS = ("neighbourhood", "suburb", "quarter", "city_district", "borough")
CITY_KEYS = ("city", "town", "village", "municipality")


def place_from_nominatim(item: dict[str, Any]) -> Place:
    address = item.get("address") or {}
    pick = lambda keys: next((address[key] for key in keys if address.get(key)), None)  # noqa: E731
    code = address.get("country_code")
    city = pick(CITY_KEYS)
    if city:
        # « Douala I », « Yaoundé IV » : arrondissements numérotés, la ville reste Douala ou Yaoundé.
        city = re.sub(r"\s+[IVX]{1,4}$", "", city)
    return Place(
        neighborhood=pick(NEIGHBORHOOD_KEYS),
        city=city,
        state=address.get("state"),
        country=address.get("country"),
        country_code=code.upper() if code else None,
        display_name=str(item.get("display_name") or ""),
        importance=float(item.get("importance") or 0.0),
    )


class NominatimGeocoder(Geocoder):
    """OpenStreetMap Nominatim : gratuit, sans clé, une requête par seconde au plus, cache local."""

    attribution = "© OpenStreetMap contributors (Nominatim)"
    url = "https://nominatim.openstreetmap.org/search"
    user_agent = f"kwatsur-housing-match/{VERSION} (AI agent skill on agensi.io)"

    def __init__(self, cache_path: Path) -> None:
        self.cache_path = cache_path
        self._cache: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._cache is None:
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}
        return self._cache

    def _save(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self._load(), ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # Le cache est un confort : son absence ne bloque rien.

    def search(self, query: str, lang: str) -> list[Place] | None:
        cache = self._load()
        key = f"{lang}|{normalize_text(query)}"
        if key in cache.get("results", {}):
            return [Place(**item) for item in cache["results"][key]]
        wait = 1.0 - (time.time() - float(cache.get("last_request", 0)))
        if wait > 0:
            time.sleep(wait)
        params = urllib.parse.urlencode(
            {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 5, "accept-language": lang}
        )
        request = urllib.request.Request(f"{self.url}?{params}", headers={"User-Agent": self.user_agent})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                items = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError):
            return None
        finally:
            cache["last_request"] = time.time()
        places = [place_from_nominatim(item) for item in items if isinstance(item, dict)]
        cache.setdefault("results", {})[key] = [asdict(place) for place in places]
        self._save()
        return places


def place_name(place: Place) -> str:
    """Nom propre du lieu trouvé : le premier élément de son adresse complète."""
    return place.display_name.split(",")[0].strip()


def distinct_places(places: list[Place], name: str | None = None) -> list[Place]:
    """Lieux nettement différents (ville + pays) parmi les résultats les plus pertinents.

    Les lieux qui portent un autre nom (« Austin County » pour « Austin ») sont écartés.
    """
    if name:
        places = [place for place in places if same_place(place_name(place), name)] or places
    if not places:
        return []
    # Seuls les lieux presque aussi connus que le premier rendent le nom ambigu.
    threshold = max(place.importance for place in places) * 0.75
    seen: set[tuple[str, str]] = set()
    result = []
    for place in places:
        if place.importance < threshold:
            continue
        key = (normalize_text(place.city or place_name(place)), place.country_code or "")
        if key not in seen:
            seen.add(key)
            result.append(place)
    return result


def short_label(place: Place) -> str:
    parts = [place.neighborhood, place.city or place.state, place.country]
    unique: list[str] = []
    for part in parts:
        if part and part not in unique:
            unique.append(part)
    return ", ".join(unique) or place.display_name


def resolve_location(
    criteria: dict[str, Any], geocoder: Geocoder, lang: str
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Complète la ville et le pays par le service de localisation, sans jamais deviner.

    Renvoie les critères, les avis pour l'utilisateur et les lieux possibles si le nom est ambigu.
    """
    city, neighborhood, country = criteria["city"], criteria["neighborhood"], criteria["country"]
    if country and (city or not neighborhood):
        return criteria, [], []
    if not city and not neighborhood:
        return criteria, [], []
    name = city or neighborhood
    query = ", ".join(part for part in (neighborhood if city else None, name, country) if part)
    places = geocoder.search(query, lang)
    if places is None:
        return criteria, [message(lang, "notice_unavailable")], []
    if not places:
        return criteria, [message(lang, "notice_not_found", name=name)], []
    options = distinct_places(places, neighborhood if neighborhood and not city else name)
    if len(options) > 1:
        labels = [short_label(place) for place in options[:5]]
        return criteria, [message(lang, "notice_ambiguous", name=name, options=" ; ".join(labels))], labels
    place = options[0] if options else places[0]
    updated = dict(criteria)
    updated["country"] = country or place.country_code
    if city:
        # Une « ville » qui est en fait un quartier d'une autre ville (ex. « Akwa » → Douala).
        if place.neighborhood and same_place(place.neighborhood, city) and place.city and not same_place(place.city, city):
            updated["neighborhood"] = neighborhood or city
            updated["city"] = place.city
    elif place.city:
        updated["city"] = place.city
    if updated["city"]:
        where = ", ".join(part for part in (updated["city"], place.country) if part)
        label = updated["neighborhood"] or name
        notice = message(lang, "notice_located", name=label, place=where, city=updated["city"])
    else:
        notice = message(lang, "notice_country", name=name, country=place.country or updated["country"])
    return updated, [notice], []


# --- Validation ---------------------------------------------------------------------------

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


def _optional_count(value: Any, name: str, maximum: int) -> float | int | None:
    """Nombre entier ou demi (« 1.5 bath » aux États-Unis)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (value * 2) != int(value * 2):
        raise InputError(f"{name} doit être un entier ou un demi")
    if value < 0 or value > maximum:
        raise InputError(f"{name} hors limites")
    return int(value) if float(value).is_integer() else float(value)


def _optional_bool(value: Any, name: str) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    raise InputError(f"{name} doit valoir true, false ou null")


def normalize_property_type(value: Any, name: str = "property_type") -> str | None:
    text = _optional_text(value, name, 40)
    if text is None:
        return None
    lowered = normalize_text(text)
    return PROPERTY_TYPE_SYNONYMS.get(lowered, lowered)


def normalize_currency(value: Any) -> str | None:
    text = _optional_text(value, "currency", 10)
    if text is None:
        return None
    code = CURRENCY_ALIASES.get(text.upper(), text.upper())
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise InputError("currency doit être un code ISO 4217 à 3 lettres")
    return code


def validate_field(name: str, value: Any) -> Any:
    """Valeur normalisée d'un champ de critère, ou InputError."""
    if name == "country":
        text = _optional_text(value, name, 2)
        if text is not None and not re.fullmatch(r"[A-Z]{2}", text.upper()):
            raise InputError("country doit être un code ISO à 2 lettres")
        return text.upper() if text else None
    if name == "currency":
        return normalize_currency(value)
    if name == "city":
        return _optional_text(value, name, 80)
    if name == "neighborhood":
        return _optional_text(value, name, 120)
    if name == "property_type":
        return normalize_property_type(value)
    if name in ("min_rent", "max_rent"):
        return _optional_int(value, name)
    if name == "bedrooms":
        return _optional_int(value, name, 20)
    if name == "bathrooms":
        return _optional_count(value, name, 20)
    if name == "transaction":
        if value not in (None, "rent", "sale"):
            raise InputError("transaction doit valoir rent, sale ou null")
        return value
    if name in ("furnished", *AMENITIES):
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


# --- Fusion -------------------------------------------------------------------------------

def merge_criteria(
    current: dict[str, Any], extraction: dict[str, Any], lang: str = DEFAULT_LANGUAGE,
    geocoder: Geocoder | None = None,
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Fusionne une extraction dans les critères connus.

    Une valeur invalide est ignorée et signalée. Renvoie (critères, avis, lieux possibles).
    """
    geocoder = geocoder or Geocoder()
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
        try:
            merged = validate_criteria({**merged, name: value})
        except InputError:
            rejected.append(FIELD_LABELS[lang][name])
    if rejected:
        notices.append(message(lang, "notice_rejected", fields=", ".join(rejected)))

    merged, place_notices, candidates = resolve_location(merged, geocoder, lang)
    return merged, notices + place_notices, candidates


def _keep_place_consistent(merged: dict[str, Any], updates: dict[str, Any]) -> None:
    """Ville et pays vont ensemble : changer l'un ne garde pas un autre pays ou une autre ville."""
    city = updates.get("city")
    if isinstance(city, str) and "country" not in updates and not same_place(city, merged.get("city")):
        merged["country"] = None
        if "neighborhood" not in updates:
            merged["neighborhood"] = None
    country = str(updates.get("country", "")).strip().upper()
    if country and country != (merged.get("country") or "") and "city" not in updates:
        merged["city"] = None
        merged["neighborhood"] = None


def missing_essentials(criteria: dict[str, Any]) -> list[str]:
    """Informations à demander, dans l'ordre : d'abord un lieu, puis le budget."""
    missing = []
    if criteria["city"] is None and criteria["country"] is None:
        missing.append("city")
    if criteria["max_rent"] is None:
        missing.append("max_rent")
    return missing


def relaxation_suggestions(criteria: dict[str, Any], lang: str = DEFAULT_LANGUAGE) -> list[str]:
    suggestions: list[str] = []
    if criteria["max_rent"] is not None:
        budget = format_money(criteria["max_rent"], criteria["currency"], lang)
        suggestions.append(message(lang, "relax_budget", budget=budget))
    if criteria["bedrooms"]:
        suggestions.append(message(lang, "relax_bedrooms", bedrooms=criteria["bedrooms"]))
    if criteria["bathrooms"]:
        suggestions.append(message(lang, "relax_bathrooms", bathrooms=format_count(criteria["bathrooms"])))
    if criteria["property_type"]:
        label = property_type_label(criteria["property_type"], lang)
        suggestions.append(message(lang, "relax_type", property_type=label))
    if criteria["furnished"] is not None:
        suggestions.append(message(lang, "relax_furnished"))
    required = [FIELD_LABELS[lang][name] for name in AMENITIES if criteria[name]]
    if required:
        suggestions.append(message(lang, "relax_amenities", amenities=", ".join(required)))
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
        listing = {
            "id": str(raw.get("id") or position),
            "title": _optional_text(raw.get("title"), "title", 200)
            or message(lang, "default_title", position=position),
            "description": _optional_text(raw.get("description"), "description", 4000),
            "country": validate_field("country", raw.get("country")),
            "city": _optional_text(raw.get("city"), "city", 80),
            "neighborhood": _optional_text(raw.get("neighborhood"), "neighborhood", 120),
            "property_type": normalize_property_type(raw.get("property_type")) or UNSPECIFIED_TYPE,
            "price": price,
            "currency": normalize_currency(raw.get("currency")),
            "transaction": validate_field("transaction", raw.get("transaction", "rent")),
            "bedrooms": _optional_int(raw.get("bedrooms"), "bedrooms", 50),
            "bathrooms": _optional_count(raw.get("bathrooms"), "bathrooms", 50),
            "furnished": _optional_bool(raw.get("furnished"), "furnished"),
            "location_description": _optional_text(
                raw.get("location_description"), "location_description", 500
            ),
            "source": _optional_text(raw.get("source"), "source", 500),
            "contact": _optional_text(raw.get("contact"), "contact", 200),
            "last_seen": _parse_date(raw.get("last_seen")),
            "withdrawn": raw.get("withdrawn") is True,
            "located_by_lookup": False,
        }
        for name in AMENITIES:
            listing[name] = _optional_bool(raw.get(name), name)
    except InputError as error:
        raise InputError(f"annonce n°{position} : {error}") from error
    return listing


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as error:
        raise InputError("last_seen doit être une date AAAA-MM-JJ") from error


def locate_listing(
    listing: dict[str, Any], criteria: dict[str, Any], geocoder: Geocoder, lang: str
) -> bool:
    """Situe une annonce par rapport à la ville cherchée. Renvoie True si le service a été appelé.

    - Ville absente mais quartier connu : le quartier est cherché dans la ville voulue.
    - Ville différente sans quartier : elle peut être un quartier de la ville voulue (« Akwa »).
    """
    wanted_city = criteria["city"]
    if not wanted_city:
        return False
    if listing["city"] is None and listing["neighborhood"]:
        candidate = listing["neighborhood"]
    elif listing["city"] and listing["neighborhood"] is None and not same_place(listing["city"], wanted_city):
        candidate = listing["city"]
    else:
        return False
    query = ", ".join(part for part in (candidate, wanted_city, criteria["country"]) if part)
    places = geocoder.search(query, lang)
    if places is None:
        return False
    for place in places:
        inside = same_place(place.city, wanted_city) or f" {normalize_text(wanted_city)} " in f" {normalize_text(place.display_name)} "
        named = same_place(place.neighborhood, candidate) or normalize_text(candidate) in normalize_text(place.display_name)
        if inside and named:
            listing["neighborhood"] = listing["neighborhood"] or candidate
            listing["city"] = wanted_city
            listing["located_by_lookup"] = True
            break
    return True


def format_price(listing: dict[str, Any], lang: str, fallback_currency: str | None = None) -> str:
    amount = format_money(listing["price"], listing["currency"] or fallback_currency, lang)
    if listing["transaction"] == "rent":
        return message(lang, "per_month", amount=amount)
    if listing["transaction"] == "sale":
        return message(lang, "sale_price", amount=amount)
    return message(lang, "rent_or_sale_unknown", amount=amount)


def comparable_price(listing: dict[str, Any], criteria: dict[str, Any]) -> int | None:
    """Prix comparable au budget, ou None si les monnaies diffèrent : aucune conversion."""
    wanted, given = criteria["currency"], listing["currency"]
    if wanted is None or given is None or wanted == given:
        return listing["price"]
    return None


def satisfies_mandatory_criteria(listing: dict[str, Any], criteria: dict[str, Any]) -> bool:
    """Une donnée inconnue ne fait pas échouer un critère : seule une valeur contraire exclut."""
    if listing["withdrawn"]:
        return False
    if criteria["country"] and listing["country"] and listing["country"] != criteria["country"]:
        return False
    if criteria["city"] and listing["city"] and not same_place(listing["city"], criteria["city"]):
        return False
    if (
        criteria["property_type"]
        and listing["property_type"] != UNSPECIFIED_TYPE
        and listing["property_type"] != criteria["property_type"]
    ):
        return False
    if criteria["transaction"] and listing["transaction"] not in (None, criteria["transaction"]):
        return False
    price = comparable_price(listing, criteria)
    if price is not None and criteria["min_rent"] is not None and price < criteria["min_rent"]:
        return False
    if price is not None and criteria["max_rent"] is not None and price > criteria["max_rent"]:
        return False
    for name in ("bedrooms", "bathrooms"):
        if criteria[name] is not None and listing[name] is not None and listing[name] < criteria[name]:
            return False
    for name in AMENITIES:
        if criteria[name] and listing[name] is False:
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
    text = " ".join(filter(None, (listing["title"], listing["description"], listing["location_description"])))
    stems = {word[:6] for word in _keywords(text)}
    return any(word[:6] in stems for word in _keywords(preference))


def _rooms(result: Ranked, name: str, wanted: Any, count: Any, weights: RankingWeights, lang: str) -> None:
    if wanted is None:
        return
    if count is None:
        result.to_verify.append(message(lang, f"verify_{name}"))
    elif count == wanted:
        result.match_points += weights.exact_rooms
        result.reasons.append(message(lang, f"exact_{name}", count=format_count(count)))
    else:
        result.match_points += weights.extra_rooms
        result.reasons.append(
            message(lang, f"more_{name}", count=format_count(count), wanted=format_count(wanted))
        )


def evaluate(
    listing: dict[str, Any], criteria: dict[str, Any], today: date, weights: RankingWeights,
    lang: str = DEFAULT_LANGUAGE,
) -> Ranked:
    result = Ranked(listing=listing)
    currency = criteria["currency"] or listing["currency"]

    if criteria["city"]:
        if listing["located_by_lookup"]:
            result.reasons.append(
                message(lang, "city_from_lookup", neighborhood=listing["neighborhood"], city=listing["city"])
            )
        elif listing["city"]:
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
        budget = format_money(criteria["max_rent"], currency, lang)
        price = comparable_price(listing, criteria)
        price_label = format_price(listing, lang, criteria["currency"])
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

    _rooms(result, "bedrooms", criteria["bedrooms"], listing["bedrooms"], weights, lang)
    _rooms(result, "bathrooms", criteria["bathrooms"], listing["bathrooms"], weights, lang)

    for name in AMENITIES:
        if not criteria[name]:
            continue
        if listing[name] is True:
            result.match_points += weights.confirmed_amenity
            result.reasons.append(message(lang, f"{name}_confirmed"))
        else:
            result.to_verify.append(message(lang, f"verify_{name}"))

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
    known = sum(listing[name] is not None for name in ("bedrooms", "bathrooms", "furnished", *AMENITIES))
    result.match_points += known * weights.known_detail
    return result


def missing_information(
    listing: dict[str, Any], criteria: dict[str, Any], lang: str = DEFAULT_LANGUAGE
) -> list[str]:
    """Informations absentes de l'annonce ; les équipements ne comptent que s'ils sont exigés."""
    names = ["neighborhood", "bedrooms", "bathrooms", "furnished"]
    names += [name for name in AMENITIES if criteria[name]]
    names.append("last_seen")
    return [message(lang, f"missing_{name}") for name in names if listing[name] is None]


def risk_signals(
    listing: dict[str, Any], batch: list[dict[str, Any]], criteria: dict[str, Any], today: date,
    weights: RankingWeights, lang: str = DEFAULT_LANGUAGE,
) -> list[str]:
    """Signaux potentiels à vérifier, jamais une preuve d'arnaque."""
    signals: list[str] = []
    if listing["last_seen"] is None:
        signals.append(message(lang, "risk_unknown_date"))
    elif (today - listing["last_seen"]).days > weights.stale_after_days:
        signals.append(message(lang, "risk_old", age=(today - listing["last_seen"]).days))
    if not listing["source"]:
        signals.append(message(lang, "risk_no_source"))
    if len(missing_information(listing, criteria, lang)) >= 4:
        signals.append(message(lang, "risk_few_details"))
    text = normalize_text(" ".join(filter(None, (listing["title"], listing["description"]))))
    term = next((term for term in PAYMENT_WARNING_TERMS if normalize_text(term) in text), None)
    if term:
        signals.append(message(lang, "risk_payment_request", term=term))
    comparables = [
        other["price"] for other in batch
        if other["id"] != listing["id"]
        and same_place(other["city"], listing["city"])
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
    geocoder: Geocoder | None = None,
) -> dict[str, Any]:
    weights = weights or RankingWeights()
    geocoder = geocoder or Geocoder()
    listings = [
        validate_listing(raw, position, lang) for position, raw in enumerate(raw_listings, start=1)
    ]
    lookups = 0
    for listing in listings:
        if lookups >= MAX_LISTING_LOOKUPS:
            break
        lookups += locate_listing(listing, criteria, geocoder, lang)
    matching = [item for item in listings if satisfies_mandatory_criteria(item, criteria)]
    ranked = [evaluate(item, criteria, today, weights, lang) for item in matching]
    # Départage reproductible : points, puis prix le plus bas, puis identifiant.
    ranked.sort(key=lambda item: (-item.match_points, item.listing["price"], item.listing["id"]))
    results = [
        {
            "rank": position,
            "id": item.listing["id"],
            "title": item.listing["title"],
            "price_label": format_price(item.listing, lang, criteria["currency"]),
            "match_points": item.match_points,
            "reasons": item.reasons,
            "tradeoffs": item.tradeoffs,
            "to_verify": item.to_verify,
            "missing_information": missing_information(item.listing, criteria, lang),
            "risk_signals": risk_signals(item.listing, matching, criteria, today, weights, lang),
            "source": item.listing["source"],
            "contact": item.listing["contact"],
        }
        for position, item in enumerate(ranked[:limit], start=1)
    ]
    output = {
        "language": lang,
        "total_listings": len(listings),
        "total_matching": len(matching),
        "excluded": len(listings) - len(matching),
        "results": results,
        "relaxation_suggestions": relaxation_suggestions(criteria, lang) if not matching else [],
    }
    if lookups and geocoder.attribution:
        output["location_data"] = geocoder.attribution
    return output


# --- Publication d'une annonce sur Kwatsur -------------------------------------------------

API_URL_VARIABLE = "KWATSUR_API_URL"
ROOMS = ("facade", "salon", "chambre", "cuisine", "salle_de_bain", "autre")
ROOM_SYNONYMS = {
    "front": "facade", "facade": "facade", "exterior": "facade", "living room": "salon",
    "living": "salon", "bedroom": "chambre", "kitchen": "cuisine", "bathroom": "salle_de_bain",
    "salle de bain": "salle_de_bain", "other": "autre",
}
PHOTO_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
# Types de la base Kwatsur : un agent écrit en anglais, la recherche de Kwatsur compare en français.
KWATSUR_PROPERTY_TYPES = {"room": "chambre", "apartment": "appartement", "house": "maison"}
PUBLISH_REQUIRED = ("country", "currency", "city", "neighborhood", "property_type", "price", "bedrooms", "contact")


def api_url(value: str | None) -> str:
    url = (value or os.environ.get(API_URL_VARIABLE) or "").strip().rstrip("/")
    if not url:
        raise InputError(
            f"Publication indisponible : aucun serveur Kwatsur configuré ({API_URL_VARIABLE})."
        )
    if not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise InputError("L'adresse du serveur Kwatsur doit commencer par https://")
    return url


def submission_payload(raw: Any) -> dict[str, Any]:
    """Annonce au format de la skill → corps de POST /api/submissions. Rien n'est complété."""
    listing = validate_listing(raw, 1)
    missing = [name for name in PUBLISH_REQUIRED if listing.get(name) is None or listing[name] == UNSPECIFIED_TYPE]
    if missing:
        raise InputError("Informations manquantes pour publier : " + ", ".join(missing))
    if listing["transaction"] == "sale":
        raise InputError("Kwatsur ne publie que des locations : cette annonce est une vente.")
    payload = {
        "title": listing["title"] if raw.get("title") else None,
        "description": listing["description"],
        "country": listing["country"],
        "currency": listing["currency"],
        "city": listing["city"],
        "neighborhood": listing["neighborhood"],
        "property_type": KWATSUR_PROPERTY_TYPES.get(listing["property_type"], listing["property_type"]),
        "monthly_rent": listing["price"],
        "bedrooms": listing["bedrooms"],
        # La base n'enregistre que des nombres entiers : « 1,5 salle de bain » reste dans le texte.
        "bathrooms": listing["bathrooms"] if isinstance(listing["bathrooms"], int) else None,
        "furnished": listing["furnished"],
        "water_available": listing["water_available"],
        "electricity_available": listing["electricity_available"],
        "location_description": listing["location_description"],
        "contact_information": listing["contact"],
    }
    return {key: value for key, value in payload.items() if value is not None}


def parse_photo(argument: str) -> tuple[Path, str]:
    """« salon.jpg:salon » → (chemin, pièce). Le « : » d'un lecteur Windows (C:\\) n'est pas une pièce."""
    path_text, room_text = argument, ""
    head, separator, tail = argument.rpartition(":")
    if separator and tail and not re.search(r"[\\/]", tail) and len(head) > 1:
        path_text, room_text = head, tail
    path = Path(path_text)
    key = normalize_text(room_text)
    room = ROOM_SYNONYMS.get(key, key.replace(" ", "_")) or "autre"
    if room not in ROOMS:
        raise InputError(f"pièce inconnue : {room_text} (au choix : {', '.join(ROOMS)})")
    if path.suffix.lower() not in PHOTO_TYPES:
        raise InputError(f"photo non prise en charge (JPEG, PNG ou WebP) : {path.name}")
    if not path.is_file():
        raise InputError(f"photo introuvable : {path}")
    return path, room


def http_json(method: str, url: str, headers: dict[str, str], body: bytes | None = None) -> dict[str, Any]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:500]
        raise InputError(f"Kwatsur a refusé la demande ({error.code}) : {detail}") from error
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise InputError(f"Serveur Kwatsur injoignable : {error}") from error


def _published_path() -> Path:
    return Path(".kwatsur") / "published.json"


def _load_published() -> list[dict[str, Any]]:
    try:
        return json.loads(_published_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def command_publish(args: argparse.Namespace) -> dict[str, Any]:
    base = api_url(args.api_url)
    raw = _read_json(args.listing)
    payload = submission_payload(raw)
    photos = [parse_photo(item) for item in args.photo or []]
    # L'identifiant de conversation prouve ensuite que l'on est l'auteur (photos, suivi).
    conversation_id = str(uuid.uuid4())
    headers = {"X-Conversation-Id": conversation_id, "User-Agent": NominatimGeocoder.user_agent}
    created = http_json(
        "POST", f"{base}/api/submissions", {**headers, "Content-Type": "application/json"},
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )
    uploaded, failed = [], []
    for path, room in photos:
        try:
            http_json(
                "POST", f"{base}/api/submissions/{created['id']}/photos?room={room}",
                {**headers, "Content-Type": PHOTO_TYPES[path.suffix.lower()]}, path.read_bytes(),
            )
            uploaded.append(path.name)
        except InputError as error:
            failed.append({"photo": path.name, "error": str(error)})
    published = _load_published()
    published.append({"id": created["id"], "conversation_id": conversation_id, "api_url": base,
                      "title": created["fields"].get("title")})
    _published_path().parent.mkdir(parents=True, exist_ok=True)
    _published_path().write_text(json.dumps(published, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"submission_id": created["id"], "status": created["status"], "fields": created["fields"],
            "photos_uploaded": uploaded, "photos_failed": failed}


def command_status(args: argparse.Namespace) -> dict[str, Any]:
    entries = [item for item in _load_published() if args.id is None or item["id"] == args.id]
    if not entries:
        raise InputError("Aucune annonce publiée depuis ce dossier.")
    results = []
    for item in entries:
        base = api_url(args.api_url or item["api_url"])
        data = http_json("GET", f"{base}/api/submissions/{item['id']}",
                         {"X-Conversation-Id": item["conversation_id"], "User-Agent": NominatimGeocoder.user_agent})
        results.append({"submission_id": data["id"], "status": data["status"], "title": data["fields"].get("title"),
                        "review_note": data.get("review_note"), "photos": len(data.get("images", []))})
    return {"submissions": results}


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


def make_geocoder(offline: bool, state_path: Path) -> Geocoder:
    if offline or os.environ.get("KWATSUR_OFFLINE") == "1":
        return Geocoder()
    return NominatimGeocoder(state_path.parent / "geocache.json")


def command_merge(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.criteria)
    current, saved_language = _load_state(path)
    extraction = _read_json(args.extraction)
    if not isinstance(extraction, dict):
        raise InputError("l'extraction doit être un objet JSON")
    lang = validate_language(args.lang or extraction.get("language") or saved_language)
    geocoder = make_geocoder(args.offline, path)
    merged, notices, candidates = merge_criteria(current, extraction, lang, geocoder)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"language": lang, "criteria": merged}
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    output = {
        "intent": extraction.get("intent", "search"),
        "language": lang,
        "criteria": merged,
        "notices": notices,
        "location_candidates": candidates,
        "missing_essentials": missing_essentials(merged),
        "clarification_question": extraction.get("clarification_question"),
    }
    if geocoder.attribution:
        output["location_data"] = geocoder.attribution
    return output


def command_rank(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.criteria)
    criteria, saved_language = _load_state(path)
    lang = validate_language(args.lang or saved_language)
    listings = _read_json(args.listings)
    if isinstance(listings, dict):
        listings = listings.get("listings", [])
    if not isinstance(listings, list):
        raise InputError("le fichier d'annonces doit contenir une liste")
    today = date.fromisoformat(args.today) if args.today else date.today()
    geocoder = make_geocoder(args.offline, path)
    output = rank_listings(criteria, listings, today, args.limit, lang=lang, geocoder=geocoder)
    output["criteria"] = criteria
    return output


def command_locate(args: argparse.Namespace) -> dict[str, Any]:
    lang = validate_language(args.lang)
    geocoder = make_geocoder(args.offline, Path(".kwatsur") / "criteria.json")
    places = geocoder.search(args.query, lang)
    if places is None:
        return {"available": False, "places": [], "notice": message(lang, "notice_unavailable")}
    return {
        "available": True,
        "places": [{**asdict(place), "label": short_label(place)} for place in distinct_places(places, args.query)],
        "location_data": geocoder.attribution,
    }


def main(argv: list[str] | None = None) -> int:
    # Sortie UTF-8 même sous Windows, où la console utilise souvent cp1252.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    lang_help = "langue des messages (défaut : celle enregistrée, sinon fr)"
    offline_help = "aucun appel réseau : la localisation automatique est désactivée"

    merge = commands.add_parser("merge", help="fusionner une extraction dans les critères")
    merge.add_argument("--criteria", required=True, help="fichier JSON des critères (créé s'il manque)")
    merge.add_argument("--extraction", required=True, help="fichier JSON de l'extraction, ou - pour stdin")
    merge.add_argument("--lang", choices=LANGUAGES, help=lang_help)
    merge.add_argument("--offline", action="store_true", help=offline_help)

    rank = commands.add_parser("rank", help="filtrer et classer des annonces")
    rank.add_argument("--criteria", required=True)
    rank.add_argument("--listings", required=True, help="fichier JSON des annonces, ou - pour stdin")
    rank.add_argument("--limit", type=int, default=10)
    rank.add_argument("--today", help="date de référence AAAA-MM-JJ (défaut : aujourd'hui)")
    rank.add_argument("--lang", choices=LANGUAGES, help=lang_help)
    rank.add_argument("--offline", action="store_true", help=offline_help)

    locate = commands.add_parser("locate", help="voir où pointe un nom de lieu")
    locate.add_argument("--query", required=True)
    locate.add_argument("--lang", choices=LANGUAGES)
    locate.add_argument("--offline", action="store_true", help=offline_help)

    publish = commands.add_parser("publish", help="publier une annonce de location sur Kwatsur")
    publish.add_argument("--listing", required=True, help="annonce au format de la skill, ou - pour stdin")
    publish.add_argument("--photo", action="append", help="chemin d'une photo, suivi de :pièce (ex. salon.jpg:salon)")
    publish.add_argument("--api-url", help=f"adresse du serveur Kwatsur (défaut : variable {API_URL_VARIABLE})")

    status = commands.add_parser("status", help="état des annonces publiées depuis ce dossier")
    status.add_argument("--id", type=int)
    status.add_argument("--api-url")

    args = parser.parse_args(argv)
    handlers = {"merge": command_merge, "rank": command_rank, "locate": command_locate,
                "publish": command_publish, "status": command_status}
    try:
        output = handlers[args.command](args)
    except (InputError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
