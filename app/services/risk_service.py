"""Données manquantes et signaux potentiels à vérifier.

Un signal n'est jamais une preuve d'arnaque : il invite l'utilisateur à vérifier un point
auprès de la source avant de s'engager.
"""

from collections.abc import Callable
from datetime import datetime, timezone
from statistics import median

from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import PropertyId, PropertyRead
from app.services.messages import translate

MIN_COMPARABLES = 4


MISSING_FIELDS = (
    "neighborhood", "bedrooms", "bathrooms", "furnished",
    "water_available", "electricity_available", "last_seen_at",
)


def missing_information(listing: PropertyRead, language: Language = DEFAULT_LANGUAGE) -> list[str]:
    """Libellés des informations que l'annonce ne renseigne pas (jamais supposées)."""
    return [
        translate(f"missing.{name}", language)
        for name in MISSING_FIELDS
        if getattr(listing, name) is None
    ]


class RiskService:
    def __init__(
        self,
        stale_after_days: int = 60,
        low_rent_ratio: float = 0.5,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.stale_after_days = stale_after_days
        self.low_rent_ratio = low_rent_ratio
        self.now = now

    def assess(
        self, listings: list[PropertyRead], language: Language = DEFAULT_LANGUAGE
    ) -> dict[PropertyId, list[str]]:
        """Signaux par identifiant d'annonce, comparés aux annonces du même lot."""
        return {listing.id: self._signals(listing, listings, language) for listing in listings}

    def _signals(self, listing: PropertyRead, batch: list[PropertyRead], language: Language) -> list[str]:
        signals: list[str] = []

        if listing.last_seen_at is None:
            signals.append(translate("risk.last_seen_unknown", language))
        else:
            seen_at = listing.last_seen_at
            if seen_at.tzinfo is None:
                seen_at = seen_at.replace(tzinfo=timezone.utc)
            age_in_days = (self.now() - seen_at).days
            if age_in_days > self.stale_after_days:
                signals.append(translate("risk.stale", language, days=age_in_days))

        if not listing.source_is_demo and not listing.source_url:
            signals.append(translate("risk.no_source_link", language))

        if len(missing_information(listing)) >= 4:
            signals.append(translate("risk.sparse", language))

        comparables = [
            other.monthly_rent
            for other in batch
            if other.id != listing.id
            and other.city == listing.city
            and other.property_type == listing.property_type
            and other.bedrooms == listing.bedrooms
            and other.currency == listing.currency
            and other.transaction_type == listing.transaction_type
        ]
        if len(comparables) >= MIN_COMPARABLES:
            reference = median(comparables)
            if listing.monthly_rent < reference * self.low_rent_ratio:
                signals.append(translate("risk.low_price", language))

        return signals
