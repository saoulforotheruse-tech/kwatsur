"""Fusion des critères extraits par l'IA avec ceux déjà connus, validée par le backend."""

from typing import Any

from pydantic import ValidationError

from app.schemas.criteria import (
    CANONICAL_CITIES,
    LOCAL_DEFAULT_COUNTRY,
    CriteriaExtraction,
    SearchCriteria,
    known_neighborhood,
    normalize_text,
)
from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.services.messages import MESSAGES, translate
from app.services.money import format_money



def _drop_blank_strings(updates: dict[str, Any]) -> dict[str, Any]:
    """Ignore les chaînes vides : le modèle les envoie souvent à la place de null."""
    return {
        field_name: value
        for field_name, value in updates.items()
        if not (isinstance(value, str) and not value.strip())
    }


def merge_criteria(
    current: SearchCriteria, extraction: CriteriaExtraction, language: Language = DEFAULT_LANGUAGE
) -> tuple[SearchCriteria, list[str]]:
    """Fusionne, puis déduit la ville d'un quartier connu (« Bastos » → Yaoundé)."""
    criteria, notices = _apply_updates(current, extraction, language)
    located, notice = locate_neighborhood(criteria, language)
    return located, notices + ([notice] if notice else [])


def locate_neighborhood(
    criteria: SearchCriteria, language: Language = DEFAULT_LANGUAGE
) -> tuple[SearchCriteria, str | None]:
    """Corrige un quartier donné comme ville et complète la ville d'un quartier connu.

    Seuls les quartiers sans ambiguïté sont utilisés ; une ville déjà donnée n'est jamais remplacée
    par une autre ville.
    """
    if criteria.city is not None:
        found = known_neighborhood(criteria.city)
        if found is None:
            return criteria, None
        name, city = found
        updated = criteria.model_copy(update={
            "city": city, "neighborhood": criteria.neighborhood or name, "country": LOCAL_DEFAULT_COUNTRY,
        })
        return updated, translate("criteria.neighborhood_located", language, name=name, city=city)
    if criteria.neighborhood is not None:
        found = known_neighborhood(criteria.neighborhood)
        if found is not None:
            name, city = found
            located = criteria.model_copy(update={"city": city, "country": LOCAL_DEFAULT_COUNTRY})
            return located, translate("criteria.neighborhood_located", language, name=name, city=city)
    return criteria, None


def _apply_updates(
    current: SearchCriteria, extraction: CriteriaExtraction, language: Language
) -> tuple[SearchCriteria, list[str]]:
    """Applique retraits puis mises à jour ; une valeur invalide est ignorée et signalée."""
    merged: dict[str, Any] = current.model_dump()
    for field_name in extraction.remove_fields:
        merged[field_name] = [] if field_name == "preferences" else None

    updates = _drop_blank_strings(extraction.updates.model_dump(exclude_none=True))
    _keep_place_consistent(merged, updates)
    # Les nouvelles préférences s'ajoutent aux anciennes au lieu de les remplacer.
    if "preferences" in updates:
        updates["preferences"] = merged["preferences"] + updates["preferences"]

    # Si l'utilisateur change une borne du budget, l'autre borne contradictoire est retirée.
    if "max_rent" in updates and "min_rent" not in updates:
        if merged["min_rent"] is not None and merged["min_rent"] > updates["max_rent"]:
            merged["min_rent"] = None
    if "min_rent" in updates and "max_rent" not in updates:
        if merged["max_rent"] is not None and merged["max_rent"] < updates["min_rent"]:
            merged["max_rent"] = None

    try:
        return SearchCriteria.model_validate({**merged, **updates}), []
    except ValidationError:
        pass

    # Repli champ par champ pour conserver les mises à jour valides.
    rejected: list[str] = []
    for field_name, value in updates.items():
        candidate = {**merged, field_name: value}
        try:
            SearchCriteria.model_validate(candidate)
            merged = candidate
        except ValidationError:
            label_key = f"field.{field_name}"
            rejected.append(translate(label_key, language) if label_key in MESSAGES else field_name)
    notices = (
        [translate("criteria.invalid_value", language, fields=", ".join(rejected))] if rejected else []
    )
    return SearchCriteria.model_validate(merged), notices


def _keep_place_consistent(merged: dict[str, Any], updates: dict[str, Any]) -> None:
    """Ville et pays vont ensemble : changer l'un ne doit pas garder un autre pays ou une autre ville."""
    if "city" in updates and "country" not in updates:
        if normalize_text(updates["city"]) in CANONICAL_CITIES:
            updates["country"] = LOCAL_DEFAULT_COUNTRY
        elif normalize_text(updates["city"]) != normalize_text(merged.get("city") or ""):
            merged["country"] = None  # Pays inconnu : le modèle ne l'a pas donné, on ne le garde pas.
    country = str(updates.get("country", "")).strip().upper()
    if country and country != (merged.get("country") or "") and "city" not in updates:
        # Nouveau pays sans ville : l'ancienne ville (et son quartier) n'y est sans doute pas.
        merged["city"] = None
        merged["neighborhood"] = None


def relaxation_suggestions(criteria: SearchCriteria, language: Language = DEFAULT_LANGUAGE) -> list[str]:
    """Critères qu'il est raisonnable d'assouplir quand aucun logement ne correspond."""
    suggestions: list[str] = []
    if criteria.max_rent is not None:
        amount = format_money(criteria.max_rent, criteria.budget_currency, language)
        suggestions.append(translate("relax.max_rent", language, amount=amount))
    if criteria.bedrooms:
        suggestions.append(translate("relax.bedrooms", language, count=criteria.bedrooms))
    if criteria.property_type:
        suggestions.append(translate("relax.property_type", language, property_type=criteria.property_type))
    if criteria.furnished is not None:
        suggestions.append(translate("relax.furnished", language))
    if criteria.min_rent is not None:
        suggestions.append(translate("relax.min_rent", language))
    if criteria.city:
        suggestions.append(translate("relax.city", language, city=criteria.city))
    return suggestions
