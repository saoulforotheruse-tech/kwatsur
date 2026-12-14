import { en } from "./en.js";
import { fr } from "./fr.js";

// Langue de l'interface : choix mémorisé, sinon langue du navigateur (anglais → en), sinon français.
const LANGUAGE_STORAGE_KEY = "kwatsur.language";
const DEFAULT_LANGUAGE = "fr";
const dictionaries = { fr, en };
const LOCALES = { fr: "fr-FR", en: "en-US" };

function readStoredLanguage() {
  try {
    return localStorage.getItem(LANGUAGE_STORAGE_KEY);
  } catch {
    return null;
  }
}

function detectLanguage() {
  const stored = readStoredLanguage();
  if (stored && stored in dictionaries) {
    return stored;
  }
  return navigator.language?.toLowerCase().startsWith("en") ? "en" : DEFAULT_LANGUAGE;
}

const activeLanguage = detectLanguage();
const activeDictionary = dictionaries[activeLanguage];
document.documentElement.lang = activeLanguage;

// « fr » ou « en » : envoyé au backend avec chaque message.
export function currentLanguage() {
  return activeLanguage;
}

// Locale complète pour les dates, les nombres et la voix (« fr-FR », « en-US »).
export function currentLocale() {
  return LOCALES[activeLanguage];
}

// Traduit une clé et remplace les {paramètres}. Une clé absente retombe sur le français, puis sur la clé.
export function t(key, params = {}) {
  const template = activeDictionary[key] ?? fr[key] ?? key;
  return template.replace(/\{(\w+)\}/g, (_match, name) => String(params[name] ?? ""));
}

// Mémorise le choix puis recharge la page : tous les textes sont reconstruits dans la nouvelle langue.
export function setLanguage(language) {
  if (!(language in dictionaries) || language === activeLanguage) {
    return;
  }
  try {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  } catch {
    // Stockage bloqué : le choix ne survivra pas au rechargement, la langue du navigateur s'applique.
  }
  window.location.reload();
}

// Textes statiques du HTML : data-i18n (texte), data-i18n-placeholder, -aria-label, -title,
// -content (balise meta) et -example (exemple inséré dans la zone de message).
const ATTRIBUTE_BINDINGS = [
  ["i18nPlaceholder", "placeholder"],
  ["i18nAriaLabel", "aria-label"],
  ["i18nTitle", "title"],
  ["i18nContent", "content"],
];

export function applyTranslations(root = document) {
  for (const element of root.querySelectorAll("[data-i18n]")) {
    element.textContent = t(element.dataset.i18n);
  }
  for (const [datasetKey, attribute] of ATTRIBUTE_BINDINGS) {
    const selector = `[data-${datasetKey.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)}]`;
    for (const element of root.querySelectorAll(selector)) {
      element.setAttribute(attribute, t(element.dataset[datasetKey]));
    }
  }
  for (const element of root.querySelectorAll("[data-i18n-example]")) {
    element.dataset.example = t(element.dataset.i18nExample);
  }
}

// Boutons FR / EN : état visible (aria-pressed) et changement de langue au clic.
export function initLanguageSwitch(container) {
  if (!container) {
    return;
  }
  for (const button of container.querySelectorAll("[data-language]")) {
    const active = button.dataset.language === activeLanguage;
    button.setAttribute("aria-pressed", String(active));
    button.addEventListener("click", () => setLanguage(button.dataset.language));
  }
}
