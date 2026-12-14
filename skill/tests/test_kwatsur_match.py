"""Tests hors ligne du script de la skill. Toutes les annonces sont fictives.

Le service de localisation est remplacé par `FakeGeocoder` : aucun appel réseau.
"""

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


def place(neighborhood, city, country, code, importance=0.5, state=None):
    label = ", ".join(part for part in (neighborhood, city, state, country) if part)
    return km.Place(neighborhood, city, state, country, code, label, importance)


class FakeGeocoder(km.Geocoder):
    """Faux service de localisation : réponses fixées, requêtes enregistrées."""

    attribution = "fake"

    def __init__(self, answers=None, available=True):
        self.answers = {km.normalize_text(key): value for key, value in (answers or {}).items()}
        self.available = available
        self.queries = []

    def search(self, query, lang):
        self.queries.append(query)
        if not self.available:
            return None
        return self.answers.get(km.normalize_text(query), [])


GEO = FakeGeocoder({
    "Bastos": [place("Bastos", "Yaoundé", "Cameroun", "CM")],
    "Akwa": [place("Akwa", "Douala", "Cameroun", "CM")],
    "Brooklyn": [
        place("Brooklyn", "New York", "United States", "US", 0.8),
        place(None, "Brooklyn", "United States", "US", 0.7, state="Ohio"),
    ],
    "Austin": [place(None, "Austin", "United States", "US", 0.8, state="Texas")],
    "Akwa, Douala, CM": [place("Akwa", "Douala", "Cameroun", "CM")],
    "Mueller, Austin, US": [place("Mueller", "Austin", "United States", "US")],
})


def fake_listing(**overrides):
    """Annonce fictive de test, complète par défaut (Yaoundé)."""
    listing = {
        "id": "1", "title": "Appartement fictif", "description": "Appartement calme avec parking.",
        "country": "CM", "city": "Yaoundé", "neighborhood": "Bastos", "property_type": "appartement",
        "price": 140000, "currency": "XAF", "transaction": "rent", "bedrooms": 2, "bathrooms": 1,
        "furnished": False, "water_available": True, "electricity_available": True,
        "location_description": None, "source": "test", "contact": None, "last_seen": "2026-12-10",
    }
    listing.update(overrides)
    return listing


def us_listing(**overrides):
    """Annonce fictive américaine."""
    listing = {
        "id": "us-1", "title": "2BR/1BA apartment", "description": "Bright unit, laundry in building.",
        "country": "US", "city": "Austin", "neighborhood": "Mueller", "property_type": "apartment",
        "price": 1650, "currency": "USD", "transaction": "rent", "bedrooms": 2, "bathrooms": 1,
        "furnished": False, "pets_allowed": True, "utilities_included": None,
        "source": "test", "last_seen": "2026-12-12",
    }
    listing.update(overrides)
    return listing


def criteria_from(updates, remove=(), lang="fr", geocoder=None):
    merged, _, _ = km.merge_criteria(
        km.empty_criteria(), {"updates": updates, "remove_fields": list(remove)}, lang, geocoder or GEO
    )
    return merged


# --- Localisation automatique -------------------------------------------------------------

def test_neighborhood_is_located_by_the_service():
    merged, notices, candidates = km.merge_criteria(km.empty_criteria(), {"updates": {"neighborhood": "Bastos"}}, "fr", GEO)
    assert (merged["city"], merged["country"]) == ("Yaoundé", "CM")
    assert notices == ["Bastos se trouve à Yaoundé, Cameroun : recherche à Yaoundé."]
    assert candidates == []


def test_neighborhood_given_as_city_is_fixed():
    merged, _, _ = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Akwa"}}, "fr", GEO)
    assert (merged["city"], merged["neighborhood"], merged["country"]) == ("Douala", "Akwa", "CM")


def test_us_city_gets_its_country():
    merged, notices, _ = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Austin"}}, "en", GEO)
    assert (merged["city"], merged["country"]) == ("Austin", "US")
    assert notices == ["Austin is in Austin, United States: searching in Austin."]


def test_ambiguous_place_is_not_guessed():
    merged, notices, candidates = km.merge_criteria(km.empty_criteria(), {"updates": {"neighborhood": "Brooklyn"}}, "en", GEO)
    assert merged["city"] is None and merged["country"] is None
    assert len(candidates) == 2 and "please say which city" in notices[0]


def test_known_city_and_country_need_no_lookup():
    geocoder = FakeGeocoder()
    criteria_from({"city": "Douala", "country": "CM", "neighborhood": "Makepe"}, geocoder=geocoder)
    assert geocoder.queries == []


def test_service_unavailable_keeps_values_unknown():
    merged, notices, _ = km.merge_criteria(
        km.empty_criteria(), {"updates": {"neighborhood": "Bastos"}}, "fr", FakeGeocoder(available=False)
    )
    assert merged["city"] is None
    assert notices == ["La localisation n'a pas pu être vérifiée automatiquement (service indisponible)."]


def test_unknown_place_is_reported():
    _, notices, _ = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Zzyzxville"}}, "en", GEO)
    assert notices == ["\"Zzyzxville\" was not found by the location service: check the spelling."]


def test_listing_neighborhood_is_checked_inside_the_wanted_city():
    criteria = criteria_from({"city": "Douala", "country": "CM"})
    listings = [fake_listing(country=None, city=None, neighborhood="Akwa")]
    results = km.rank_listings(criteria, listings, TODAY, geocoder=GEO)["results"]
    assert results[0]["reasons"][0] == "Quartier Akwa retrouvé à Douala par le service de localisation."


def test_listing_city_written_as_neighborhood_is_not_excluded():
    criteria = criteria_from({"city": "Douala", "country": "CM"})
    listings = [fake_listing(country=None, city="Akwa", neighborhood=None)]
    output = km.rank_listings(criteria, listings, TODAY, geocoder=GEO)
    assert output["total_matching"] == 1 and output["location_data"] == "fake"


# --- Fusion des critères ------------------------------------------------------------------

def test_refinement_keeps_previous_criteria_and_removes_fields():
    first = criteria_from({"city": "Douala", "country": "CM", "neighborhood": "Makepe", "bedrooms": 2, "max_rent": 150000})
    second, _, _ = km.merge_criteria(first, {"updates": {"max_rent": 200000}, "remove_fields": ["neighborhood"]}, "fr", GEO)
    assert second["bedrooms"] == 2 and second["max_rent"] == 200000
    assert second["neighborhood"] is None and second["city"] == "Douala"


def test_changing_city_drops_the_old_country_and_neighborhood():
    first = criteria_from({"city": "Douala", "country": "CM", "neighborhood": "Makepe"})
    second, _, _ = km.merge_criteria(first, {"updates": {"city": "Austin"}}, "en", GEO)
    assert (second["city"], second["country"], second["neighborhood"]) == ("Austin", "US", None)


def test_new_max_below_min_drops_min():
    first = criteria_from({"city": "Douala", "country": "CM", "min_rent": 100000})
    second, _, _ = km.merge_criteria(first, {"updates": {"max_rent": 80000}}, "fr", GEO)
    assert second["min_rent"] is None and second["max_rent"] == 80000


def test_invalid_value_is_rejected_not_guessed():
    merged, notices, _ = km.merge_criteria(
        km.empty_criteria(), {"updates": {"city": "Douala", "country": "CM", "bedrooms": "deux"}}, "fr", GEO
    )
    assert merged["bedrooms"] is None and merged["city"] == "Douala"
    assert notices == ["Valeur non retenue car invalide : nombre de chambres."]


def test_preferences_accumulate_without_duplicates():
    first = criteria_from({"preferences": ["calme"]})
    second, _, _ = km.merge_criteria(first, {"updates": {"preferences": ["Calme", "parking"]}}, "fr", GEO)
    assert second["preferences"] == ["calme", "parking"]


def test_property_types_and_currencies_are_normalized():
    criteria = criteria_from({"property_type": "appartement", "currency": "FCFA", "bathrooms": 1.5})
    assert (criteria["property_type"], criteria["currency"], criteria["bathrooms"]) == ("apartment", "XAF", 1.5)
    assert criteria_from({"property_type": "chambre"})["property_type"] == "room"


def test_missing_essentials_asks_for_a_place_first():
    assert km.missing_essentials(km.empty_criteria()) == ["city", "max_rent"]
    assert km.missing_essentials(criteria_from({"country": "US", "max_rent": 2000})) == []


# --- Filtres et classement ----------------------------------------------------------------

def test_unknown_values_do_not_exclude_but_contrary_values_do():
    criteria = criteria_from({"city": "Yaoundé", "country": "CM", "bedrooms": 2, "water_available": True, "max_rent": 150000, "currency": "XAF"})
    listings = [
        fake_listing(id="unknown", bedrooms=None, water_available=None),
        fake_listing(id="no-water", water_available=False),
        fake_listing(id="too-small", bedrooms=1),
        fake_listing(id="too-expensive", price=200000),
        fake_listing(id="other-city", city="Douala", neighborhood="Akwa"),
        fake_listing(id="rented", withdrawn=True),
    ]
    output = km.rank_listings(criteria, listings, TODAY, geocoder=GEO)
    assert [item["id"] for item in output["results"]] == ["unknown"]
    assert output["excluded"] == 5
    assert "Nombre de chambres non renseigné par l'annonce." in output["results"][0]["to_verify"]
    assert "Accès à l'eau non précisé par l'annonce." in output["results"][0]["to_verify"]


def test_ranking_order_and_explanations():
    criteria = criteria_from({"city": "Yaoundé", "country": "CM", "neighborhood": "Bastos", "bedrooms": 2,
                              "max_rent": 150000, "currency": "XAF", "preferences": ["parking"]})
    listings = [fake_listing(id="elsewhere", neighborhood="Essos", price=100000), fake_listing(id="match")]
    results = km.rank_listings(criteria, listings, TODAY, geocoder=GEO)["results"]
    assert [item["id"] for item in results] == ["match", "elsewhere"]
    assert "Dans le quartier souhaité (Bastos)." in results[0]["reasons"]
    assert "« parking » est mentionné dans l'annonce." in results[0]["reasons"]
    assert results[1]["tradeoffs"] == ["Situé à Essos, pas à Bastos."]
    assert results[0]["price_label"] == "140 000 FCFA par mois"


def test_us_search_in_english():
    criteria = criteria_from({"city": "Austin", "country": "US", "property_type": "apartment", "bedrooms": 2,
                              "bathrooms": 1, "pets_allowed": True, "max_rent": 1800, "currency": "USD"}, lang="en")
    listings = [
        us_listing(),
        us_listing(id="no-pets", pets_allowed=False),
        us_listing(id="dallas", city="Dallas", neighborhood="Uptown"),
        us_listing(id="unknown-city", city=None, neighborhood="Mueller", pets_allowed=None, bathrooms=1.5),
    ]
    output = km.rank_listings(criteria, listings, TODAY, lang="en", geocoder=GEO)
    results = output["results"]
    assert [item["id"] for item in results] == ["us-1", "unknown-city"]
    assert results[0]["price_label"] == "$1,650 per month"
    assert "Rent of $1,650 per month, within your budget (maximum $1,800)." in results[0]["reasons"]
    assert "Pets allowed according to the listing." in results[0]["reasons"]
    assert "Neighborhood Mueller found in Austin by the location service." in results[1]["reasons"]
    assert "1.5 bathrooms (you asked for at least 1)." in results[1]["reasons"]
    assert "The listing does not say whether pets are allowed." in results[1]["to_verify"]
    # Les équipements non exigés ne polluent pas les informations manquantes.
    assert "Water access" not in results[0]["missing_information"]


def test_other_currency_is_not_converted():
    criteria = criteria_from({"city": "Yaoundé", "country": "CM", "max_rent": 150000, "currency": "XAF"})
    results = km.rank_listings(criteria, [fake_listing(price=300, currency="EUR")], TODAY, geocoder=GEO)["results"]
    assert results[0]["price_label"] == "300 € par mois"
    assert any("aucune conversion" in item for item in results[0]["to_verify"])


def test_potential_signals():
    criteria = criteria_from({"city": "Yaoundé", "country": "CM"})
    listings = [fake_listing(id=str(n), price=150000) for n in range(4)]
    listings.append(fake_listing(id="cheap", price=50000, last_seen="2026-08-01",
                                 description="Belle chambre, paiement d'avance par Western Union."))
    results = {item["id"]: item for item in km.rank_listings(criteria, listings, TODAY, geocoder=GEO)["results"]}
    signals = results["cheap"]["risk_signals"]
    assert any("Prix nettement inférieur" in item for item in signals)
    assert any("peut-être déjà louée" in item for item in signals)
    assert any("ne payez rien avant d'avoir visité" in item for item in signals)


def test_no_result_gives_relaxation_suggestions():
    criteria = criteria_from({"city": "Austin", "country": "US", "max_rent": 900, "currency": "USD", "pets_allowed": True}, lang="en")
    output = km.rank_listings(criteria, [us_listing()], TODAY, lang="en", geocoder=GEO)
    assert output["results"] == []
    assert output["relaxation_suggestions"][0] == "raise the maximum budget (currently $900)"
    assert "stop requiring: pets allowed" in output["relaxation_suggestions"]


def test_listing_without_price_is_an_error():
    with pytest.raises(km.InputError):
        km.rank_listings(km.empty_criteria(), [fake_listing(price=None)], TODAY)


def test_money_formats():
    assert km.format_money(1500, "USD", "en") == "$1,500"
    assert km.format_money(1500, "USD", "fr") == "1 500 $US"
    assert km.format_money(150000, "XAF", "en") == "150,000 FCFA"
    assert km.format_money(900, "CAD", "en") == "900 CAD"


def test_invalid_language_is_rejected():
    with pytest.raises(km.InputError):
        km.validate_language("de")


def test_same_place_ignores_city_prefix_and_accents():
    assert km.same_place("New York", "City of New York")
    assert km.same_place("Yaounde", "Yaoundé")
    assert not km.same_place("Douala", "Yaoundé")


# --- Service Nominatim (sans réseau) ------------------------------------------------------

def test_nominatim_answer_is_parsed():
    item = {"display_name": "Bastos, Yaoundé, Cameroun", "importance": 0.4,
            "address": {"suburb": "Bastos", "city": "Yaoundé", "country": "Cameroun", "country_code": "cm"}}
    parsed = km.place_from_nominatim(item)
    assert (parsed.neighborhood, parsed.city, parsed.country_code) == ("Bastos", "Yaoundé", "CM")


def test_nominatim_uses_its_cache_without_network(tmp_path, monkeypatch):
    cache = tmp_path / "geocache.json"
    cached = km.asdict(place("Bastos", "Yaoundé", "Cameroun", "CM"))
    cache.write_text(json.dumps({"results": {"fr|bastos": [cached]}}), encoding="utf-8")

    def no_network(*_args, **_kwargs):
        raise AssertionError("aucun appel réseau attendu")

    monkeypatch.setattr(km.urllib.request, "urlopen", no_network)
    places = km.NominatimGeocoder(cache).search("Bastos", "fr")
    assert places[0].city == "Yaoundé"


def test_nominatim_network_error_means_unavailable(tmp_path, monkeypatch):
    def failing(*_args, **_kwargs):
        raise km.urllib.error.URLError("hors ligne")

    monkeypatch.setattr(km.urllib.request, "urlopen", failing)
    monkeypatch.setattr(km.time, "sleep", lambda _seconds: None)
    assert km.NominatimGeocoder(tmp_path / "geocache.json").search("Bastos", "fr") is None


# --- Ligne de commande --------------------------------------------------------------------

def test_cli_merge_then_rank_offline(tmp_path, capsys):
    criteria_file = tmp_path / "criteria.json"
    extraction = tmp_path / "extraction.json"
    extraction.write_text(json.dumps({"intent": "search", "language": "en", "updates": {
        "city": "Yaoundé", "country": "CM", "neighborhood": "Bastos", "max_rent": 150000, "currency": "XAF"}}), encoding="utf-8")
    listings = tmp_path / "listings.json"
    listings.write_text(json.dumps([fake_listing()]), encoding="utf-8")

    assert km.main(["merge", "--criteria", str(criteria_file), "--extraction", str(extraction), "--offline"]) == 0
    merged = json.loads(capsys.readouterr().out)
    assert merged["language"] == "en" and merged["missing_essentials"] == []
    assert merged["location_candidates"] == []

    assert km.main(["rank", "--criteria", str(criteria_file), "--listings", str(listings), "--today", "2026-12-14", "--offline"]) == 0
    ranked = json.loads(capsys.readouterr().out)
    assert ranked["results"][0]["price_label"] == "140,000 FCFA per month"
    assert km.main(["rank", "--criteria", str(criteria_file), "--listings", str(listings), "--lang", "fr", "--offline"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["price_label"] == "140 000 FCFA par mois"


def test_cli_reports_invalid_json(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{pas du json", encoding="utf-8")
    assert km.main(["merge", "--criteria", str(tmp_path / "c.json"), "--extraction", str(bad), "--offline"]) == 1
    assert "error" in json.loads(capsys.readouterr().out)


def test_old_criteria_file_still_loads(tmp_path):
    path = tmp_path / "criteria.json"
    old = {name: None for name in ("country", "city", "neighborhood", "property_type", "min_rent", "max_rent",
                                   "currency", "transaction", "bedrooms", "water_available",
                                   "electricity_available", "furnished")}
    path.write_text(json.dumps({**old, "city": "Douala", "property_type": "appartement", "preferences": []}), encoding="utf-8")
    criteria, language = km._load_state(path)
    assert criteria["city"] == "Douala" and criteria["property_type"] == "apartment" and language is None


def test_places_with_another_name_do_not_make_a_city_ambiguous():
    geocoder = FakeGeocoder({"Austin": [
        km.Place(None, "Austin", "Texas", "United States", "US", "Austin, Travis County, Texas, United States", 0.7),
        km.Place(None, None, "Texas", "United States", "US", "Austin County, Texas, United States", 0.6),
    ]})
    merged, _, candidates = km.merge_criteria(km.empty_criteria(), {"updates": {"city": "Austin"}}, "en", geocoder)
    assert (merged["city"], merged["country"], candidates) == ("Austin", "US", [])


def test_numbered_district_is_not_taken_as_the_city():
    item = {"display_name": "Akwa, Deido, Douala I, Wouri, Littoral, Cameroon", "importance": 0.1,
            "address": {"suburb": "Akwa", "city": "Douala I", "country": "Cameroon", "country_code": "cm"}}
    assert km.place_from_nominatim(item).city == "Douala"


# --- Publication sur Kwatsur (faux serveur) -----------------------------------------------

def publishable(**overrides):
    listing = us_listing(contact="owner@example.com", bathrooms=1.5)
    listing.update(overrides)
    return listing


def test_payload_maps_fields_without_inventing():
    payload = km.submission_payload(publishable())
    assert payload["property_type"] == "appartement" and payload["monthly_rent"] == 1650
    assert (payload["country"], payload["currency"]) == ("US", "USD")
    assert "bathrooms" not in payload  # 1,5 n'est pas un entier : rien n'est arrondi
    assert "utilities_included" not in payload


def test_payload_refuses_incomplete_or_sale_listings():
    with pytest.raises(km.InputError, match="contact"):
        km.submission_payload(publishable(contact=None))
    with pytest.raises(km.InputError, match="vente"):
        km.submission_payload(publishable(transaction="sale"))


def test_publish_without_server_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("KWATSUR_API_URL", raising=False)
    listing = tmp_path / "listing.json"
    listing.write_text(json.dumps(publishable()), encoding="utf-8")
    assert km.main(["publish", "--listing", str(listing)]) == 1
    assert "aucun serveur Kwatsur" in json.loads(capsys.readouterr().out)["error"]


def test_publish_then_status_with_fake_server(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_http(method, url, headers, body=None):
        calls.append((method, url, headers.get("X-Conversation-Id"), headers.get("Content-Type")))
        if url.endswith("/api/submissions"):
            return {"id": 42, "status": "pending", "fields": {**json.loads(body), "title": "Logement"}}
        if "/photos" in url:
            return {"id": 1}
        return {"id": 42, "status": "approved", "fields": {"title": "Logement"}, "review_note": "OK", "images": [{}]}

    monkeypatch.setattr(km, "http_json", fake_http)
    (tmp_path / "salon.jpg").write_bytes(b"jpeg")
    (tmp_path / "listing.json").write_text(json.dumps(publishable()), encoding="utf-8")
    assert km.main(["publish", "--listing", "listing.json", "--photo", "salon.jpg:living room",
                    "--api-url", "https://kwatsur.example"]) == 0
    published = json.loads(capsys.readouterr().out)
    assert published["submission_id"] == 42 and published["photos_uploaded"] == ["salon.jpg"]
    assert calls[1][1] == "https://kwatsur.example/api/submissions/42/photos?room=salon"
    assert calls[0][2] == calls[1][2] and calls[1][3] == "image/jpeg"

    assert km.main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)["submissions"][0]
    assert (status["status"], status["photos"]) == ("approved", 1)
    assert calls[-1][2] == calls[0][2]


def test_publish_refuses_plain_http_servers():
    with pytest.raises(km.InputError, match="https"):
        km.api_url("http://kwatsur.example")
