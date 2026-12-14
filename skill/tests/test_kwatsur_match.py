"""Tests hors ligne du script de la skill. Toutes les annonces sont fictives."""

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "kwatsur-housing-match" / "scripts" / "kwatsur_match.py"
spec = importlib.util.spec_from_file_location("kwatsur_match", SCRIPT)
km = importlib.util.module_from_spec(spec)
sys.modules["kwatsur_match"] = km  # requis par dataclasses avec `from __future__ import annotations`
spec.loader.exec_module(km)

TODAY = date(2026, 12, 14)


def fake_listing(**overrides):
    """Annonce fictive de test, complète par défaut."""
    listing = {
        "id": "1", "title": "Appartement fictif", "description": "Appartement calme avec parking.",
        "city": "Yaoundé", "neighborhood": "Bastos", "property_type": "appartement",
        "price": 140000, "currency": None, "transaction": "rent", "bedrooms": 2, "bathrooms": 1,
        "furnished": False, "water_available": True, "electricity_available": True,
        "location_description": None, "source": "test", "contact": None, "last_seen": "2026-12-10",
    }
    listing.update(overrides)
    return listing


def criteria_from(updates, remove=()):
    merged, _ = km.merge_criteria(km.empty_criteria(), {"updates": updates, "remove_fields": list(remove)})
    return merged


def test_neighborhood_fills_city():
    merged, notices = km.merge_criteria(km.empty_criteria(), {"updates": {"neighborhood": "bastos"}})
    assert merged["city"] == "Yaoundé" and merged["country"] == "CM"
    assert notices == ["Bastos est un quartier de Yaoundé : recherche à Yaoundé."]


def test_neighborhood_given_as_city_is_fixed():
    merged, _ = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Akwa"}})
    assert (merged["city"], merged["neighborhood"]) == ("Douala", "Akwa")


def test_refinement_keeps_previous_criteria_and_removes_fields():
    first = criteria_from({"city": "Douala", "neighborhood": "Makepe", "bedrooms": 2, "max_rent": 150000})
    second, _ = km.merge_criteria(first, {"updates": {"max_rent": 200000}, "remove_fields": ["neighborhood"]})
    assert second["bedrooms"] == 2 and second["max_rent"] == 200000
    assert second["neighborhood"] is None and second["city"] == "Douala"


def test_new_max_below_min_drops_min():
    first = criteria_from({"city": "Douala", "min_rent": 100000})
    second, _ = km.merge_criteria(first, {"updates": {"max_rent": 80000}})
    assert second["min_rent"] is None and second["max_rent"] == 80000


def test_invalid_value_is_rejected_not_guessed():
    merged, notices = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Douala", "bedrooms": "deux"}})
    assert merged["bedrooms"] is None and merged["city"] == "Douala"
    assert notices == ["Valeur non retenue car invalide : nombre de chambres."]


def test_preferences_accumulate_without_duplicates():
    first = criteria_from({"preferences": ["calme"]})
    second, _ = km.merge_criteria(first, {"updates": {"preferences": ["Calme", "parking"]}})
    assert second["preferences"] == ["calme", "parking"]


def test_unknown_values_do_not_exclude_but_contrary_values_do():
    criteria = criteria_from({"city": "Yaoundé", "bedrooms": 2, "water_available": True, "max_rent": 150000})
    listings = [
        fake_listing(id="unknown", bedrooms=None, water_available=None),
        fake_listing(id="no-water", water_available=False),
        fake_listing(id="too-small", bedrooms=1),
        fake_listing(id="too-expensive", price=200000),
        fake_listing(id="other-city", city="Douala", neighborhood="Akwa"),
        fake_listing(id="rented", withdrawn=True),
    ]
    output = km.rank_listings(criteria, listings, TODAY)
    assert [item["id"] for item in output["results"]] == ["unknown"]
    assert output["excluded"] == 5
    assert "Nombre de chambres non renseigné par l'annonce." in output["results"][0]["to_verify"]
    assert "Accès à l'eau non précisé par l'annonce." in output["results"][0]["to_verify"]


def test_ranking_order_and_explanations():
    criteria = criteria_from({"neighborhood": "Bastos", "bedrooms": 2, "max_rent": 150000, "preferences": ["parking"]})
    listings = [
        fake_listing(id="elsewhere", neighborhood="Essos", price=100000),
        fake_listing(id="match", price=140000),
    ]
    results = km.rank_listings(criteria, listings, TODAY)["results"]
    assert [item["id"] for item in results] == ["match", "elsewhere"]
    assert "Dans le quartier souhaité (Bastos)." in results[0]["reasons"]
    assert "« parking » est mentionné dans l'annonce." in results[0]["reasons"]
    assert results[1]["tradeoffs"] == ["Situé à Essos, pas à Bastos."]
    assert results[0]["price_label"] == "140 000 FCFA par mois"


def test_other_currency_is_not_converted():
    criteria = criteria_from({"city": "Yaoundé", "max_rent": 150000})
    results = km.rank_listings(criteria, [fake_listing(price=300, currency="EUR")], TODAY)["results"]
    assert results[0]["price_label"] == "300 EUR par mois"
    assert any("aucune conversion" in item for item in results[0]["to_verify"])


def test_low_price_and_old_listing_are_potential_signals():
    criteria = criteria_from({"city": "Yaoundé"})
    listings = [fake_listing(id=str(n), price=150000) for n in range(4)]
    listings.append(fake_listing(id="cheap", price=50000, last_seen="2026-08-01"))
    results = {item["id"]: item for item in km.rank_listings(criteria, listings, TODAY)["results"]}
    signals = results["cheap"]["risk_signals"]
    assert any("signal potentiel" in item for item in signals)
    assert any("peut-être déjà louée" in item for item in signals)


def test_no_result_gives_relaxation_suggestions():
    criteria = criteria_from({"city": "Douala", "max_rent": 50000})
    output = km.rank_listings(criteria, [fake_listing(city="Douala", neighborhood="Akwa")], TODAY)
    assert output["results"] == []
    assert output["relaxation_suggestions"][0].startswith("augmenter le budget maximum")


def test_listing_city_comes_from_known_neighborhood():
    criteria = criteria_from({"city": "Yaoundé"})
    results = km.rank_listings(criteria, [fake_listing(city=None, neighborhood="Bastos")], TODAY)["results"]
    assert results[0]["reasons"][0] == "Situé à Yaoundé."


def test_listing_without_price_is_an_error():
    with pytest.raises(km.InputError):
        km.rank_listings(km.empty_criteria(), [fake_listing(price=None)], TODAY)


def test_cli_merge_then_rank(tmp_path, capsys):
    criteria_file = tmp_path / "criteria.json"
    extraction = tmp_path / "extraction.json"
    extraction.write_text(json.dumps({"intent": "search", "updates": {"neighborhood": "Bastos", "max_rent": 150000}}), encoding="utf-8")
    listings = tmp_path / "listings.json"
    listings.write_text(json.dumps([fake_listing()]), encoding="utf-8")

    assert km.main(["merge", "--criteria", str(criteria_file), "--extraction", str(extraction)]) == 0
    merged = json.loads(capsys.readouterr().out)
    assert merged["criteria"]["city"] == "Yaoundé" and merged["missing_essentials"] == []

    assert km.main(["rank", "--criteria", str(criteria_file), "--listings", str(listings), "--today", "2026-12-14"]) == 0
    ranked = json.loads(capsys.readouterr().out)
    assert ranked["total_matching"] == 1


def test_cli_reports_invalid_json(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{pas du json", encoding="utf-8")
    assert km.main(["merge", "--criteria", str(tmp_path / "c.json"), "--extraction", str(bad)]) == 1
    assert "error" in json.loads(capsys.readouterr().out)


# --- Anglais ------------------------------------------------------------------------------

def test_english_messages_for_merge_and_rank():
    merged, notices = km.merge_criteria(
        km.empty_criteria(), {"updates": {"neighborhood": "Bastos", "bedrooms": 2, "max_rent": 150000,
                                          "property_type": "apartment", "water_available": True}}, "en"
    )
    assert merged["property_type"] == "appartement"
    assert notices == ["Bastos is a neighborhood of Yaoundé: searching in Yaoundé."]
    listings = [fake_listing(), fake_listing(id="elsewhere", neighborhood="Essos", water_available=None)]
    results = km.rank_listings(merged, listings, TODAY, lang="en")["results"]
    assert results[0]["price_label"] == "140 000 FCFA per month"
    assert "In the neighborhood you want (Bastos)." in results[0]["reasons"]
    assert "Property type: apartment." in results[0]["reasons"]
    assert results[1]["tradeoffs"] == ["Located in Essos, not in Bastos."]
    assert "Water access not stated in the listing." in results[1]["to_verify"]


def test_english_risk_signals_and_relaxation():
    criteria = criteria_from({"city": "Douala", "max_rent": 50000})
    output = km.rank_listings(criteria, [fake_listing(city="Douala", neighborhood="Akwa")], TODAY, lang="en")
    assert output["relaxation_suggestions"][0] == "raise the maximum budget (currently 50 000 FCFA)"
    old = km.rank_listings(km.empty_criteria(), [fake_listing(last_seen="2026-08-01", source=None)], TODAY, lang="en")
    signals = old["results"][0]["risk_signals"]
    assert "Listing source unknown." in signals
    assert any("may already be rented" in item for item in signals)


def test_invalid_language_is_rejected():
    with pytest.raises(km.InputError):
        km.validate_language("de")


def test_cli_saves_language_and_rank_reuses_it(tmp_path, capsys):
    criteria_file = tmp_path / "criteria.json"
    extraction = tmp_path / "extraction.json"
    extraction.write_text(json.dumps({"intent": "search", "language": "en", "updates": {"neighborhood": "Bastos"}}), encoding="utf-8")
    listings = tmp_path / "listings.json"
    listings.write_text(json.dumps([fake_listing()]), encoding="utf-8")

    assert km.main(["merge", "--criteria", str(criteria_file), "--extraction", str(extraction)]) == 0
    assert json.loads(capsys.readouterr().out)["language"] == "en"
    assert km.main(["rank", "--criteria", str(criteria_file), "--listings", str(listings), "--today", "2026-12-14"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["price_label"] == "140 000 FCFA per month"
    assert km.main(["rank", "--criteria", str(criteria_file), "--listings", str(listings), "--lang", "fr"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["price_label"] == "140 000 FCFA par mois"


def test_old_criteria_file_without_language_still_loads(tmp_path):
    path = tmp_path / "criteria.json"
    path.write_text(json.dumps(criteria_from({"city": "Douala"})), encoding="utf-8")
    criteria, language = km._load_state(path)
    assert criteria["city"] == "Douala" and language is None
