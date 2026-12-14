"""Politesses reconnues en dur, avec une réponse fixe dans la langue de l'utilisateur.

Seul un message composé uniquement de ces formules reçoit une réponse fixe : « bonjour, je
cherche un studio à Douala » contient une demande et part vers la recherche. Les formules sont
reconnues en français comme en anglais ; la réponse suit la langue choisie dans l'interface.
"""

import re

from app.engines.scout.registry import normalize_prompt
from app.schemas.language import DEFAULT_LANGUAGE, Language
from app.services.messages import translate

# Ordre = priorité de la réponse quand plusieurs formules sont combinées.
# Chaque entrée : clé du catalogue de messages, formules reconnues (texte normalisé).
SMALL_TALK: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("smalltalk.about", (
        "qui es tu", "qui etes vous", "que sais tu faire", "que peux tu faire",
        "tu fais quoi", "comment ca marche", "comment tu marches",
        "who are you", "what can you do", "what do you do", "how does it work",
    )),
    ("smalltalk.how_are_you", (
        "comment ca va", "comment vas tu", "comment allez vous", "ca va", "ca va bien",
        "tu vas bien", "vous allez bien", "la forme", "quoi de neuf",
        "how are you", "how are you doing", "how is it going", "what s up",
    )),
    ("smalltalk.goodbye", (
        "au revoir", "bye", "bye bye", "a plus", "a bientot", "bonne journee", "bonne soiree", "bonne nuit",
        "goodbye", "see you", "see you soon", "have a nice day", "good night",
    )),
    ("smalltalk.thanks", (
        "merci", "merci beaucoup", "merci bien", "ok merci", "super merci",
        "thanks", "thank you", "thank you very much", "thanks a lot", "ok thanks",
    )),
    ("smalltalk.greeting", (
        "bonjour", "bonsoir", "salut", "hello", "hi", "coucou", "bjr", "slt", "yo", "hey", "bonjour a vous",
        "good morning", "good afternoon", "good evening",
    )),
)
ALL_PHRASES = sorted(
    {phrase for _, phrases in SMALL_TALK for phrase in phrases}, key=len, reverse=True
)
PHRASE_PATTERN = re.compile(r"\b(" + "|".join(re.escape(phrase) for phrase in ALL_PHRASES) + r")\b")


def small_talk_reply(message: str, language: Language = DEFAULT_LANGUAGE) -> str | None:
    """Réponse fixe si le message n'est fait que de politesses, sinon `None`."""
    text = re.sub(r"[^a-z0-9 ]", " ", normalize_prompt(message))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    found = set(PHRASE_PATTERN.findall(text))
    if not found or PHRASE_PATTERN.sub(" ", text).strip():
        return None
    for message_key, phrases in SMALL_TALK:
        if found.intersection(phrases):
            return translate(message_key, language)
    return None
