"""Choix de la langue (fr par défaut, en) : schéma, catalogue de messages et textes déterministes."""

import string

import pytest
from pydantic import ValidationError

from app.integrations.llm.base import ReplyContext
from app.schemas.chat import ChatRequest
from app.schemas.criteria import SearchCriteria
from app.services.agent_service import build_template_reply
from app.services.criteria_service import relaxation_suggestions
from app.services.messages import MESSAGES, translate
from app.services.ranking_service import RankingService
from app.services.risk_service import missing_information
from app.services.small_talk import small_talk_reply
from tests.factories import make_listing


def placeholders(template: str) -> set[str]:
    return {name for _text, name, _spec, _conv in string.Formatter().parse(template) if name}


def test_chat_request_language_defaults_to_french() -> None:
    assert ChatRequest(message="Bonjour").language == "fr"


def test_chat_request_accepts_english() -> None:
    assert ChatRequest(message="Hello", language="en").language == "en"


@pytest.mark.parametrize("language", ["de", "EN", "", "english"])
def test_chat_request_rejects_unknown_language(language: str) -> None:
    with pytest.raises(ValidationError):
        ChatRequest(message="Hello", language=language)


def test_every_message_exists_in_both_languages_with_same_parameters() -> None:
    for key, versions in MESSAGES.items():
        assert set(versions) == {"fr", "en"}, key
        assert placeholders(versions["fr"]) == placeholders(versions["en"]), key


def test_translate_defaults_to_french() -> None:
    assert translate("agent.blocked").startswith("Je ne peux pas")
    assert translate("agent.blocked", "en").startswith("I cannot")


def test_small_talk_answers_in_requested_language() -> None:
    assert small_talk_reply("Bonjour, comment ça va ?").startswith("Je vais bien")
    assert small_talk_reply("Bonjour, comment ça va ?", "en").startswith("I'm fine")
    assert small_talk_reply("Thank you!", "en") == translate("smalltalk.thanks", "en")
    assert small_talk_reply("hello, I want a studio in Douala", "en") is None


def test_template_reply_without_result_is_in_english() -> None:
    criteria = SearchCriteria(city="Douala", max_rent=50000, bedrooms=3)
    context = ReplyContext(
        user_message="3 bedrooms in Douala",
        criteria=criteria,
        total_results=0,
        top_results=[],
        relaxation_suggestions=relaxation_suggestions(criteria, "en"),
        reply_language="en",
    )

    reply = build_template_reply(context)

    assert reply.startswith("I found no home matching all your criteria.")
    assert "You could try to increase the maximum budget (currently 50,000 FCFA) or reduce" in reply


def test_ranking_and_missing_information_are_translated_without_guessing() -> None:
    listing = make_listing(bedrooms=None, water_available=None)
    criteria = SearchCriteria(city="Douala", bedrooms=2, water_available=True)

    english = RankingService().evaluate(listing, criteria, "en")
    french = RankingService().evaluate(listing, criteria)

    assert "Number of bedrooms not specified by the listing." in english.to_verify
    assert "Water access not specified by the listing." in english.to_verify
    assert "Nombre de chambres non renseigné par l'annonce." in french.to_verify
    assert "Water access" in missing_information(listing, "en")


def test_english_amounts_use_english_formatting() -> None:
    from app.services.money import format_money, property_type_label

    assert format_money(1650, "USD", "en") == "$1,650"
    assert format_money(150000, "XAF", "en") == "150,000 FCFA"
    assert format_money(150000, "XAF") == "150 000 FCFA"
    assert property_type_label("appartement", "en") == "apartment"
    assert property_type_label("appartement") == "appartement"
