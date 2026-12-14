"""Classement explicable des résultats.

Chaque annonce reçoit des points d'adéquation, calculés uniquement à partir de données
connues. Les points servent à ordonner les résultats d'une même recherche : ce n'est ni
une note de qualité ni une probabilité.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.schemas.criteria import SearchCriteria, normalize_text
from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import UNSPECIFIED_PROPERTY_TYPE, PropertyRead
from app.services.messages import translate
from app.services.money import format_money, format_price, price_in, property_type_label

# Mots trop vagues pour prouver qu'une préférence est mentionnée dans une annonce.
GENERIC_WORDS = {
    "avec", "pour", "dans", "proche", "pres", "bien", "bonne", "bon", "tres",
    "plus", "sans", "avoir", "etre", "quartier", "logement", "maison", "zone",
}


@dataclass(frozen=True)
class RankingWeights:
    """Poids configurables de chaque facteur (Strategy : remplaçable sans toucher au code)."""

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


@dataclass
class RankedProperty:
    property: PropertyRead
    match_points: int = 0
    reasons: list[str] = field(default_factory=list)
    tradeoffs: list[str] = field(default_factory=list)
    to_verify: list[str] = field(default_factory=list)


def format_fcfa(amount: int) -> str:
    return format_money(amount, "XAF")


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", normalize_text(text))
    return [word for word in words if len(word) >= 4 and word not in GENERIC_WORDS]


def is_mentioned(preference: str, property_record: PropertyRead) -> bool:
    """Vrai si un mot significatif de la préférence apparaît dans le texte de l'annonce."""
    listing_text = " ".join(
        filter(None, (property_record.description, property_record.location_description))
    )
    # Comparaison sur les 6 premières lettres pour tolérer pluriels et accords.
    listing_stems = {word[:6] for word in _keywords(listing_text)}
    return any(word[:6] in listing_stems for word in _keywords(preference))


class RankingService:
    def __init__(
        self,
        weights: RankingWeights | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.weights = weights or RankingWeights()
        self.now = now

    def rank(
        self,
        properties: list[PropertyRead],
        criteria: SearchCriteria,
        language: Language = DEFAULT_LANGUAGE,
    ) -> list[RankedProperty]:
        ranked = [self.evaluate(item, criteria, language) for item in properties]
        # Départage reproductible : points, puis loyer le plus bas, puis identifiant.
        ranked.sort(key=lambda item: (-item.match_points, item.property.monthly_rent, str(item.property.id)))
        return ranked

    def evaluate(
        self,
        property_record: PropertyRead,
        criteria: SearchCriteria,
        language: Language = DEFAULT_LANGUAGE,
    ) -> RankedProperty:
        """Points et explications d'une annonce ; les textes sont rédigés dans `language`."""
        result = RankedProperty(property=property_record)
        self._explain_mandatory_criteria(result, criteria, language)
        self._score_city_in_address(result, criteria)
        self._score_neighborhood(result, criteria, language)
        self._score_bedrooms(result, criteria, language)
        self._score_amenities(result, criteria, language)
        self._score_budget(result, criteria, language)
        self._score_preferences(result, criteria, language)
        self._score_freshness_and_detail(result, language)
        return result

    def _explain_mandatory_criteria(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        listing = result.property
        if criteria.city and isinstance(listing.id, str):
            # Annonce internationale : seule l'adresse est connue ; la ville est vérifiée dedans.
            address = normalize_text(listing.location_description or "")
            if address and normalize_text(criteria.city) not in address:
                result.tradeoffs.append(translate(
                    "rank.address_mismatch", language,
                    address=listing.location_description, city=criteria.city,
                ))
            else:
                address = listing.location_description or listing.city
                result.reasons.append(translate("rank.address", language, address=address))
        elif criteria.city:
            result.reasons.append(translate("rank.located", language, city=listing.city))
        if criteria.property_type:
            if listing.property_type == UNSPECIFIED_PROPERTY_TYPE:
                result.to_verify.append(
                    translate("rank.type_unknown", language,
                              property_type=property_type_label(criteria.property_type, language))
                )
            else:
                result.reasons.append(translate(
                    "rank.type", language, property_type=property_type_label(listing.property_type, language)
                ))
        if criteria.max_rent is not None:
            budget = format_money(criteria.max_rent, criteria.budget_currency, language)
            if price_in(listing, criteria.budget_currency) is None:
                result.to_verify.append(translate(
                    "rank.price_not_comparable", language,
                    price=format_price(listing, language), budget=budget,
                ))
            else:
                key = "rank.rent_in_budget" if listing.transaction_type == "rent" else "rank.price_in_budget"
                result.reasons.append(
                    translate(key, language, price=format_price(listing, language), budget=budget)
                )

    def _score_city_in_address(self, result: RankedProperty, criteria: SearchCriteria) -> None:
        """Annonce internationale dont l'adresse cite la ville demandée : classée avant les autres."""
        listing = result.property
        if criteria.city and isinstance(listing.id, str):
            if normalize_text(criteria.city) in normalize_text(listing.location_description or ""):
                result.match_points += self.weights.neighborhood_match

    def _score_neighborhood(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        if not criteria.neighborhood:
            return
        listing = result.property
        if not listing.neighborhood:
            result.to_verify.append(translate("rank.neighborhood_unknown", language))
        elif normalize_text(criteria.neighborhood) in normalize_text(listing.neighborhood):
            result.match_points += self.weights.neighborhood_match
            result.reasons.append(
                translate("rank.neighborhood_match", language, neighborhood=listing.neighborhood)
            )
        else:
            result.tradeoffs.append(translate(
                "rank.neighborhood_other", language,
                actual=listing.neighborhood, wanted=criteria.neighborhood,
            ))

    def _score_bedrooms(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        bedrooms = result.property.bedrooms
        if criteria.bedrooms is None:
            return
        if bedrooms is None:
            result.to_verify.append(translate("rank.bedrooms_unknown", language))
        elif bedrooms == criteria.bedrooms:
            result.match_points += self.weights.exact_bedrooms
            result.reasons.append(translate("rank.bedrooms_exact", language, count=bedrooms))
        else:
            result.match_points += self.weights.extra_bedrooms
            result.reasons.append(
                translate("rank.bedrooms_more", language, count=bedrooms, wanted=criteria.bedrooms)
            )

    def _score_amenities(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        listing = result.property
        for required, value, amenity in (
            (criteria.water_available, listing.water_available, "water"),
            (criteria.electricity_available, listing.electricity_available, "electricity"),
        ):
            if not required:
                continue
            if value is True:
                result.match_points += self.weights.confirmed_amenity
                result.reasons.append(translate(f"rank.{amenity}_confirmed", language))
            else:
                result.to_verify.append(translate(f"rank.{amenity}_unknown", language))

        if criteria.furnished is not None:
            wanted = translate("rank.furnished" if criteria.furnished else "rank.unfurnished", language)
            if listing.furnished is None:
                result.to_verify.append(translate("rank.furnished_unknown", language, wanted=wanted))
            elif listing.furnished == criteria.furnished:
                result.match_points += self.weights.furnished_match
                result.reasons.append(translate("rank.furnished_match", language, wanted=wanted))

    def _score_budget(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        if not criteria.max_rent:
            return
        price = price_in(result.property, criteria.budget_currency)
        if price is None:
            return
        headroom = (criteria.max_rent - price) / criteria.max_rent
        result.match_points += round(self.weights.budget_headroom_max * max(headroom, 0))
        if headroom >= 0.10:
            result.reasons.append(translate("rank.under_budget", language, percent=round(headroom * 100)))

    def _score_preferences(self, result: RankedProperty, criteria: SearchCriteria, language: Language) -> None:
        for preference in criteria.preferences:
            if is_mentioned(preference, result.property):
                result.match_points += self.weights.preference_mentioned
                result.reasons.append(translate("rank.preference_found", language, preference=preference))
            else:
                result.to_verify.append(translate("rank.preference_missing", language, preference=preference))

    def _score_freshness_and_detail(self, result: RankedProperty, language: Language) -> None:
        listing = result.property
        if listing.last_seen_at is not None:
            seen_at = listing.last_seen_at
            if seen_at.tzinfo is None:
                seen_at = seen_at.replace(tzinfo=timezone.utc)
            if (self.now() - seen_at).days <= self.weights.recent_days:
                result.match_points += self.weights.recent_listing
                result.reasons.append(translate("rank.recent", language))

        known_details = sum(
            value is not None
            for value in (
                listing.bedrooms,
                listing.bathrooms,
                listing.furnished,
                listing.water_available,
                listing.electricity_available,
            )
        )
        result.match_points += known_details * self.weights.known_detail
