"""Orchestration de l'agent Kwatsur.

Flux d'un message :
  1. charger la conversation et ses critères ;
  2. Scout Intent (moteur Meterless) classe l'intention, contrôle les risques et signe un
     contrat d'exécution ; sans contrat (blocage ou clarification), aucun outil n'agit ;
  3. selon l'intention : recherche, comparaison, brouillon de contact, proposition d'annonce
     par un propriétaire, images d'une pièce ou redirection, chaque outil vérifiant le
     contrat avant d'agir ;
  4. pour une recherche : extraction des critères par le modèle, fusion et validation,
     question si la ville manque, sinon recherche, filtres, classement, risques, puis
     explication rédigée par le modèle à partir des seuls faits calculés ;
  5. enregistrer l'échange et renvoyer réponse + logements structurés + trace Scout.
"""

import logging
import re

from app.core.exceptions import KwatsurError
from app.engines.scout import ScoutDecision, ScoutEngine
from app.engines.scout.interpret import bind_ranks
from app.integrations.llm.base import ChatTurn, LLMProvider, ReplyContext
from app.models.conversation import Conversation
from app.schemas.chat import ChatResponse, ReplyAuthor, ScoutTrace
from app.schemas.criteria import KNOWN_NEIGHBORHOODS, SearchCriteria, normalize_text
from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.schemas.property import DataSourceName, PropertyRead, PropertySearchResult
from app.services.comparison_service import build_comparison
from app.services.contact_service import build_contact_draft
from app.services.conversation_service import ConversationService
from app.services.criteria_service import merge_criteria, relaxation_suggestions
from app.services.image_service import ImageService
from app.services.messages import translate
from app.services.money import format_price
from app.services.search_service import SearchOutcome, SearchService
from app.services.small_talk import small_talk_reply
from app.services.submission_service import SubmissionService, fields_of

logger = logging.getLogger(__name__)

RESULTS_RETURNED = 10
RESULTS_EXPLAINED = 5
# Marqueur présent dans le texte des annonces fictives : retiré avant de générer une image.
DEMO_TAG = "[DÉMO — annonce fictive]"


def scout_trace(decision: ScoutDecision) -> ScoutTrace:
    """Résumé de la décision Scout renvoyé au frontend : intention, risque, contrat, modèle."""
    contract = decision.contract
    return ScoutTrace(
        trace_id=decision.trace_id,
        intent=decision.intent_id,
        confidence=decision.confidence,
        band=decision.band,
        risk_level=decision.risk.level,
        risk_flags=[flag["kind"] for flag in decision.risk.flags],
        contract_id=contract["contractId"] if contract else None,
        tool_plan=[step["tool"] for step in decision.tool_plan],
        model=contract["modelProfile"]["model"] if contract else None,
        clarification_options=decision.clarification.options if decision.clarification else [],
        latency_ms=decision.latency_ms,
    )


def clarification_reply(decision: ScoutDecision, language: Language = DEFAULT_LANGUAGE) -> str:
    """Question de Scout et options numérotées, rédigées dans la langue de l'utilisateur."""
    clarification = decision.clarification
    variant = clarification.trigger
    if variant == "params":
        # Deux questions « params » : pas encore de recherche (une option) ou rang manquant.
        variant = "no-search" if clarification.option_ids else "rank"
    labels = [translate(f"scout.option.{intent_id}", language) for intent_id in clarification.option_ids]
    options = [f"{index}. {label[0].upper()}{label[1:]}" for index, label in enumerate(labels, 1)]
    return "\n".join([translate(f"scout.question.{variant}", language), *options])


def summarize_for_model(result: PropertySearchResult, language: Language = DEFAULT_LANGUAGE) -> dict:
    """Vue compacte d'un résultat : uniquement des faits issus de la source et du classement."""
    listing = result.property
    return {
        "rank": result.rank,
        "title": listing.title,
        "city": listing.city,
        "neighborhood": listing.neighborhood,
        "property_type": listing.property_type,
        # Prix tel que publié : loyer mensuel (« rent »), prix de vente (« sale ») ou non précisé (null).
        "price": listing.monthly_rent,
        "currency": listing.currency,
        "transaction_type": listing.transaction_type,
        "price_label": format_price(listing, language),
        "country": listing.country,
        "bedrooms": listing.bedrooms,
        "source_name": listing.source_name,
        "source_is_demo": listing.source_is_demo,
        "listing_status": listing.listing_status,
        # Texte de l'annonce tel que fourni par la source : permet de répondre à « a-t-elle une cour ? ».
        "description": listing.description,
        "location_description": listing.location_description,
        "reasons": result.reasons,
        "tradeoffs": result.tradeoffs,
        "to_verify": result.to_verify,
        "risk_signals": result.risk_signals,
        "images": [
            image.model_dump(include={
                "id", "url", "kind", "room", "label", "is_ai_generated",
                "caption", "property_id", "credit", "source_url",
            })
            for image in result.images
        ],
    }


def named_visualization_results(
    message: str, results: list[PropertySearchResult],
) -> list[PropertySearchResult] | None:
    """Un nom explicite prime sur le premier résultat ; aucune substitution silencieuse."""
    def normalized(value: str) -> str:
        return " ".join(re.sub(r"[^\w\s]", " ", normalize_text(value)).split())

    text = normalized(message)
    names = {normalized(name) for name, _city in KNOWN_NEIGHBORHOODS.values()}
    names.update(normalized(result.property.title) for result in results)
    names.update(normalized(result.property.neighborhood) for result in results if result.property.neighborhood)
    mentioned = {name for name in names if f" {name} " in f" {text} "}
    if not mentioned:
        # Une référence nommée inconnue doit être clarifiée, pas remplacée par le n°1.
        if re.search(r"\b(?:celui|celle)\s+(?:de|du|a)\s+\w+", text):
            return []
        return None
    return [
        result for result in results
        if any(
            f" {name} " in f" {normalized(result.property.title)} "
            or name == normalized(result.property.neighborhood or "")
            for name in mentioned
        )
    ]


def illustration_brief(listing: PropertyRead) -> str:
    """Description transmise au générateur d'images : seulement le texte réel de l'annonce."""
    description = (listing.description or "").replace(DEMO_TAG, "").strip()
    return description or listing.title


def build_template_reply(context: ReplyContext) -> str:
    """Réponse de secours rédigée par le code, dans `context.reply_language`."""
    language = context.reply_language
    if context.total_results == 0:
        lines = [translate("template.no_result", language)]
        if context.relaxation_suggestions:
            suggestions = translate("template.or", language).join(context.relaxation_suggestions[:2])
            lines.append(translate("template.try_relaxing", language, suggestions=suggestions))
    else:
        lines = [translate("template.found", language, total=context.total_results)]
        for result in context.top_results[:3]:
            demo = translate("template.demo_suffix", language) if result["source_is_demo"] else ""
            lines.append(translate(
                "template.result_line", language,
                rank=result["rank"], title=result["title"], demo=demo, price=result["price_label"],
            ))
            if result["to_verify"]:
                lines.append(translate("template.to_verify", language, item=result["to_verify"][0]))
    if context.follow_up_question:
        lines.append(context.follow_up_question)
    return "\n".join(lines)


class AgentService:
    def __init__(
        self,
        llm_provider: LLMProvider,
        search_service: SearchService,
        conversation_service: ConversationService,
        scout: ScoutEngine,
        submissions: SubmissionService | None = None,
        images: ImageService | None = None,
        scout_routing: bool = True,
    ) -> None:
        self.llm = llm_provider
        self.search_service = search_service
        self.conversations = conversation_service
        self.scout = scout
        self.submissions = submissions
        self.images = images
        # Sans classification : seules les demandes explicites ouvrent les outils spécialisés.
        self.scout_routing = scout_routing

    def handle_message(
        self, message: str, conversation_id: str | None, language: Language = DEFAULT_LANGUAGE
    ) -> ChatResponse:
        """Traite un message ; les textes produits par le backend suivent `language`."""
        conversation = self.conversations.get_or_create(conversation_id)
        current = self.conversations.current_criteria(conversation)
        session_id = conversation.session_id
        # Recherche en cours : une ville, ou un pays hors source locale (le pays suffit à l'étranger).
        active_search = current.city is not None or self.search_service.is_international(current)

        draft = self.submissions.open_draft(session_id) if self.submissions else None
        if not self.scout_routing:
            canned = small_talk_reply(message, language)
            if canned is not None:
                response = self._answer_without_search(session_id, current, canned, "template", [])
                self.conversations.record_exchange(conversation, message, response.reply, response.criteria)
                return response
            # Seul le début explicite d'une annonce (« je mets mon appartement en location ») est détecté.
            owner_flow = draft is not None or self.scout.starts_submission(message)
            intent = "listing.submit" if owner_flow else "housing.search"
            if not owner_flow and self.scout.requests_visualization(message):
                intent = "listing.visualize"
            decision = self.scout.authorize(message, intent, has_active_search=active_search)
        else:
            decision = self.scout.decide(
                message,
                has_active_search=active_search,
                active_workflow="submission" if draft else None,
                search_in_progress=not current.is_empty(),
            )
        if not decision.risk.blocked and decision.intent_id != "listing.submit" and draft is None:
            visual_request = self.scout.requests_visualization(message)
            if visual_request and decision.intent_id != "listing.visualize":
                decision = self.scout.authorize(
                    message, "listing.visualize", has_active_search=active_search
                )
            elif not visual_request and decision.intent_id == "listing.visualize":
                decision = self.scout.authorize(
                    message, "housing.search", has_active_search=active_search
                )
        if not decision.proceeds:
            response = self._answer_without_contract(session_id, current, decision, language)
        elif decision.intent_id == "listing.submit":
            response = self._handle_submission(session_id, message, current, conversation, decision, language)
        elif decision.intent_id == "listing.visualize":
            response = self._visualize(session_id, current, decision, message, language)
        elif decision.intent_id == "housing.search":
            response = self._handle_search(session_id, message, current, conversation, decision, language)
        elif decision.intent_id == "housing.compare":
            response = self._compare(session_id, current, decision, language)
        elif decision.intent_id == "contact.draft":
            response = self._draft_contact(session_id, current, decision, language)
        else:
            self.scout.verifier.require(decision.contract, "reply.redirect")
            off_topic = translate("agent.off_topic", language)
            response = self._answer_without_search(session_id, current, off_topic, "template", [])

        response.scout = scout_trace(decision)
        self.conversations.record_exchange(conversation, message, response.reply, response.criteria)
        return response

    def _answer_without_contract(
        self, session_id: str, criteria: SearchCriteria, decision: ScoutDecision, language: Language
    ) -> ChatResponse:
        if decision.clarification:
            return self._answer_without_search(
                session_id, criteria, clarification_reply(decision, language), "template", []
            )
        reply_key = "agent.payment_refusal" if decision.intent_id == "payment.send" else "agent.blocked"
        reply = translate(reply_key, language)
        response = self._answer_without_search(session_id, criteria, reply, "template", [])
        response.needs_clarification = False
        return response

    def _handle_search(
        self,
        session_id: str,
        message: str,
        current: SearchCriteria,
        conversation: Conversation,
        decision: ScoutDecision,
        language: Language,
    ) -> ChatResponse:
        history = self.conversations.recent_history(conversation)
        # Les erreurs d'extraction remontent : sans compréhension fiable, on ne cherche pas.
        extraction = self.llm.extract_criteria(message, history, current, language)
        criteria, notices = merge_criteria(current, extraction, language)

        if extraction.intent == "other" and criteria.is_empty():
            off_topic = translate("agent.off_topic", language)
            return self._answer_without_search(session_id, criteria, off_topic, "template", notices)
        # Hors des pays locaux, le pays suffit (« une location aux États-Unis »).
        if criteria.city is None and not self.search_service.is_international(criteria):
            question = extraction.clarification_question
            author: ReplyAuthor = self.llm.name if question else "template"
            return self._answer_without_search(
                session_id, criteria, question or translate("agent.city_question", language), author, notices
            )
        return self._search_and_explain(
            session_id, message, criteria, extraction.clarification_question, notices, decision, history,
            language,
        )

    def _ranked_results(
        self, criteria: SearchCriteria, decision: ScoutDecision, language: Language
    ) -> tuple[list[PropertySearchResult], DataSourceName]:
        """Relance la recherche courante pour retrouver les logements par leur rang."""
        self.scout.verifier.require(decision.contract, "listings.search")
        outcome = self.search_service.search(criteria, limit=RESULTS_RETURNED, language=language)
        return self._with_images(outcome.results), outcome.data_source

    def _with_images(self, results: list[PropertySearchResult]) -> list[PropertySearchResult]:
        return self.images.attach_photos(results) if self.images else results

    # --- Proposition d'annonce par un propriétaire --------------------------------------

    def _handle_submission(
        self,
        session_id: str,
        message: str,
        current: SearchCriteria,
        conversation: Conversation,
        decision: ScoutDecision,
        language: Language,
    ) -> ChatResponse:
        # Le dialogue de proposition d'annonce reste en français (submission_service).
        if self.submissions is None:
            unavailable = translate("agent.feature_unavailable", language)
            return self._answer_without_search(session_id, current, unavailable, "template", [])
        self.scout.verifier.require(decision.contract, "submission.collect")
        draft = self.submissions.open_draft(session_id) or self.submissions.start_draft(session_id)
        history = self.conversations.recent_history(conversation)
        extraction = self.llm.extract_listing(message, history, fields_of(draft))
        reply = self.submissions.apply(draft, extraction)
        response = self._answer_without_search(session_id, current, reply, "template", [])
        response.needs_clarification = draft.status == "draft"
        response.submission = self.submissions.to_read(draft)
        return response

    # --- Images d'une pièce : vraie photo d'abord, illustration IA sinon -----------------

    def _visualize(
        self, session_id: str, criteria: SearchCriteria, decision: ScoutDecision, message: str,
        language: Language,
    ) -> ChatResponse:
        results, data_source = self._ranked_results(criteria, decision, language)
        rank, room = decision.parameters["rank"], decision.parameters["room"]
        named = named_visualization_results(message, results)
        if named is not None:
            explicit_ranks = bind_ranks(message)
            if explicit_ranks:
                named = [result for result in named if result.rank == explicit_ranks[0]]
            if len(named) != 1:
                options = " ; ".join(
                    translate("visual.option", language, rank=result.rank, title=result.property.title)
                    for result in named
                )
                reply = (
                    translate("visual.ambiguous", language, options=options)
                    if named else translate("visual.not_found", language)
                )
                response = self._answer_with_results(session_id, criteria, reply, named, data_source)
                response.needs_clarification = True
                return response
            selected = named
            rank = selected[0].rank
        else:
            selected = [result for result in results if result.rank == rank]
        if not selected:
            reply = translate("listing.no_rank", language, rank=rank, count=len(results))
            return self._answer_with_results(session_id, criteria, reply, [], data_source)
        if self.images is None:
            unavailable = translate("agent.feature_unavailable", language)
            return self._answer_with_results(session_id, criteria, unavailable, selected, data_source)

        listing = selected[0].property
        room_label = translate(f"room.{room}", language)
        self.scout.verifier.require(decision.contract, "images.show")
        if isinstance(listing.id, str):
            return self._show_source_photos(session_id, criteria, selected, rank, room, data_source, language)
        photos = self.images.owner_photos(listing.id, room)
        if photos:
            reply = translate("visual.owner_photo", language, room=room_label, rank=rank, title=listing.title)
            response = self._answer_with_results(session_id, criteria, reply, selected, data_source)
            response.images = photos
            return response

        samples = [
            image for image in selected[0].images
            if image.kind == "sample_photo" and image.room == room
        ]
        if samples:
            reply = translate("visual.sample_photo", language, room=room_label, rank=rank, title=listing.title)
            response = self._answer_with_results(session_id, criteria, reply, selected, data_source)
            response.images = samples
            return response

        existing = self.images.existing_illustration(listing.id, room)
        if existing is not None:
            # Déjà générée pour ce logement et cette pièce : réutilisée, sans consommer de quota.
            reply = translate(
                "visual.existing_illustration", language, room=room_label, rank=rank, title=listing.title
            )
            response = self._answer_with_results(session_id, criteria, reply, selected, data_source)
            response.images = [existing]
            return response

        self.scout.verifier.require(decision.contract, "images.generate")
        try:
            illustration = self.images.generate_illustration(illustration_brief(listing), room, listing)
        except KwatsurError as error:
            # Pas de photo et pas d'illustration possible : on le dit, sans rien inventer.
            reply = translate(
                "visual.generation_failed", language, rank=rank, room=room_label, error=error.public_message
            )
            return self._answer_with_results(session_id, criteria, reply, selected, data_source)
        sources = translate("visual.sources_description", language)
        if illustration.reference_photo_kind == "owner_photo":
            sources += translate("visual.sources_owner", language, count=illustration.reference_photo_count)
        elif illustration.reference_photo_kind == "sample_photo":
            sources += translate("visual.sources_sample", language, count=illustration.reference_photo_count)
        reply = translate(
            "visual.generated", language, room=room_label, rank=rank, title=listing.title, sources=sources
        )
        response = self._answer_with_results(session_id, criteria, reply, selected, data_source)
        response.images = [illustration]
        return response

    def _show_source_photos(
        self,
        session_id: str,
        criteria: SearchCriteria,
        selected: list[PropertySearchResult],
        rank: int,
        room: str,
        data_source: DataSourceName,
        language: Language,
    ) -> ChatResponse:
        """Annonce internationale : ses vraies photos (liens de la source), jamais d'illustration IA."""
        listing = selected[0].property
        photos = [image for image in selected[0].images if image.kind == "source_photo"]
        if not photos:
            reply = translate("source_photos.none", language, rank=rank, title=listing.title)
        else:
            total = len(listing.photo_urls)
            if total > len(photos):
                shown = translate("source_photos.shown_first", language, count=len(photos))
            elif total == 1:
                shown = translate("source_photos.shown_one", language)
            else:
                shown = translate("source_photos.shown_all", language, count=total)
            reply = translate(
                "source_photos.intro", language,
                shown=shown, rank=rank, title=listing.title, source=listing.source_name,
            )
            if room != "facade":
                # La source ne dit pas quelle pièce montre chaque photo : on ne le prétend pas.
                reply += translate("source_photos.unclassified", language, room=translate(f"room.{room}", language))
            if total > len(photos):
                reply += translate("source_photos.total", language, total=total)
        if listing.source_url:
            reply += translate("source_photos.full_listing", language, url=listing.source_url)
        response = self._answer_with_results(session_id, criteria, reply, selected, data_source)
        response.images = photos
        return response

    def _compare(
        self, session_id: str, criteria: SearchCriteria, decision: ScoutDecision, language: Language
    ) -> ChatResponse:
        results, data_source = self._ranked_results(criteria, decision, language)
        self.scout.verifier.require(decision.contract, "listings.compare")
        wanted = decision.parameters["ranks"]
        selected = [result for result in results if result.rank in wanted]
        if len(selected) < 2:
            reply = translate("compare.need_two", language, count=len(results))
        else:
            reply = build_comparison(selected, language)
        return self._answer_with_results(session_id, criteria, reply, selected, data_source)

    def _draft_contact(
        self, session_id: str, criteria: SearchCriteria, decision: ScoutDecision, language: Language
    ) -> ChatResponse:
        results, data_source = self._ranked_results(criteria, decision, language)
        self.scout.verifier.require(decision.contract, "contact.draft")
        rank = decision.parameters["rank"]
        selected = [result for result in results if result.rank == rank]
        if selected:
            draft = build_contact_draft(selected[0].property, language)
            reply = f"{draft.message}\n\n{draft.notice}"
        else:
            reply = translate("listing.no_rank", language, rank=rank, count=len(results))
        return self._answer_with_results(session_id, criteria, reply, selected, data_source)

    def _answer_with_results(
        self,
        session_id: str,
        criteria: SearchCriteria,
        reply: str,
        results: list[PropertySearchResult],
        data_source: DataSourceName,
    ) -> ChatResponse:
        return ChatResponse(
            conversation_id=session_id,
            reply=reply,
            reply_generated_by="template",
            criteria=criteria,
            needs_clarification=False,
            searched=True,
            total=len(results),
            data_source=data_source,
            results=results,
        )

    def _answer_without_search(
        self,
        session_id: str,
        criteria: SearchCriteria,
        reply: str,
        author: ReplyAuthor,
        notices: list[str],
    ) -> ChatResponse:
        return ChatResponse(
            conversation_id=session_id,
            reply=reply,
            reply_generated_by=author,
            criteria=criteria,
            needs_clarification=True,
            searched=False,
            notices=notices,
        )

    def _search_and_explain(
        self,
        session_id: str,
        message: str,
        criteria: SearchCriteria,
        follow_up_question: str | None,
        notices: list[str],
        decision: ScoutDecision,
        history: list[ChatTurn],
        language: Language,
    ) -> ChatResponse:
        self.scout.verifier.require(decision.contract, "listings.search")
        outcome = self.search_service.search(criteria, limit=RESULTS_RETURNED, language=language)
        outcome.results = self._with_images(outcome.results)
        notices = notices + outcome.notices
        context = ReplyContext(
            user_message=message,
            criteria=criteria,
            total_results=outcome.total,
            top_results=[summarize_for_model(item, language) for item in outcome.results[:RESULTS_EXPLAINED]],
            follow_up_question=follow_up_question,
            relaxation_suggestions=relaxation_suggestions(criteria, language) if outcome.total == 0 else [],
            notices=notices,
            conversation_history=history,
            reply_language=language,
        )

        author: ReplyAuthor = self.llm.name
        self.scout.verifier.require(decision.contract, "reply.explain")
        explain_tool = next(step["tool"] for step in decision.tool_plan if step["capability"] == "reply.explain")
        if explain_tool == "template.explain":
            # Scout a choisi l'outil local : aucun modèle n'est configuré (mode démo).
            reply = build_template_reply(context)
            author = "template"
            notices.append(translate("agent.demo_mode_notice", language))
            return self._explained_response(session_id, reply, author, criteria, follow_up_question, outcome, notices)
        try:
            reply = self.llm.write_reply(context)
        except KwatsurError as error:
            # Les résultats sont déjà calculés : on les explique sans IA, en le signalant.
            logger.warning("Rédaction IA impossible, réponse de secours : %s", error)
            reply = build_template_reply(context)
            author = "template"
            notices.append(translate("agent.model_unavailable_notice", language))
        return self._explained_response(session_id, reply, author, criteria, follow_up_question, outcome, notices)

    @staticmethod
    def _explained_response(
        session_id: str,
        reply: str,
        author: ReplyAuthor,
        criteria: SearchCriteria,
        follow_up_question: str | None,
        outcome: SearchOutcome,
        notices: list[str],
    ) -> ChatResponse:
        return ChatResponse(
            conversation_id=session_id,
            reply=reply,
            reply_generated_by=author,
            criteria=criteria,
            needs_clarification=follow_up_question is not None,
            searched=True,
            total=outcome.total,
            data_source=outcome.data_source,
            notices=notices,
            results=outcome.results,
        )
