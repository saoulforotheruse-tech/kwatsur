"""Préparation d'un message de prise de contact. Rien n'est envoyé par Kwatsur."""

from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import ContactDraftResponse, PropertyRead
from app.services.messages import translate
from app.services.money import format_price
from app.services.risk_service import missing_information


def build_contact_draft(listing: PropertyRead, language: Language = DEFAULT_LANGUAGE) -> ContactDraftResponse:
    location = ", ".join(filter(None, (listing.neighborhood, listing.city)))
    questions = [translate("contact.still_available", language)]
    questions += [
        translate("contact.clarify", language, label=label.lower())
        for label in missing_information(listing, language)[:3]
    ]

    message = "\n".join(
        [
            translate("contact.greeting", language),
            "",
            translate(
                "contact.interest", language,
                title=listing.title, location=location, price=format_price(listing, language),
            ),
            *questions,
            translate("contact.visit", language),
            "",
            translate("contact.thanks", language),
        ]
    )

    notice = translate("contact.safety", language)
    if listing.source_is_demo:
        notice = translate("contact.demo_notice", language) + notice
    elif not listing.contact_information:
        notice = translate("contact.no_contact_notice", language) + notice

    return ContactDraftResponse(
        property_id=listing.id,
        message=message,
        contact_information=listing.contact_information,
        source_url=listing.source_url,
        notice=notice,
    )
