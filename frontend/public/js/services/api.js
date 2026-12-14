import { currentLanguage, t } from "../i18n/index.js";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

// Appel JSON commun : transforme les erreurs HTTP en messages lisibles.
async function requestJson(url, options = {}) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: { "Content-Type": "application/json", ...options.headers },
    });
  } catch {
    throw new ApiError(t("error.network"), 0);
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : t("error.generic");
    throw new ApiError(detail, response.status);
  }
  return body;
}

export function sendChatMessage(message, conversationId) {
  return requestJson("/api/chat", {
    method: "POST",
    // La langue choisie dans l'interface : le backend répond et explique dans cette langue.
    body: JSON.stringify({ message, conversation_id: conversationId, language: currentLanguage() }),
  });
}

export function fetchConversation(conversationId) {
  return requestJson(`/api/conversations/${encodeURIComponent(conversationId)}`);
}

export function searchProperties(queryParameters) {
  const query = new URLSearchParams(queryParameters);
  query.set("language", currentLanguage());
  return requestJson(`/api/properties?${query.toString()}`);
}

export function createContactDraft(propertyId) {
  const language = encodeURIComponent(currentLanguage());
  return requestJson(`/api/properties/${propertyId}/contact-draft?language=${language}`, { method: "POST" });
}

export function fetchHealth() {
  return requestJson("/health");
}

export function fetchImageStatus() {
  return requestJson("/api/images/status");
}

export function generateImage(description, room, propertyId = null) {
  return requestJson("/api/images/generate", {
    method: "POST",
    body: JSON.stringify({ description, room, property_id: propertyId }),
  });
}

export function fetchSubmission(submissionId, conversationId) {
  return requestJson(`/api/submissions/${submissionId}`, {
    headers: { "X-Conversation-Id": conversationId },
  });
}

export function fetchAdminSubmissions(status, token) {
  return requestJson(`/api/admin/submissions?status=${encodeURIComponent(status)}`, {
    headers: { "X-Admin-Token": token },
  });
}

export function reviewSubmission(submissionId, action, note, token) {
  return requestJson(`/api/admin/submissions/${submissionId}/${action}`, {
    method: "POST",
    headers: { "X-Admin-Token": token },
    body: JSON.stringify({ note: note.trim() || null }),
  });
}

// La photo est envoyée telle quelle (corps brut) ; le serveur vérifie qu'il s'agit d'une image.
export function uploadSubmissionPhoto(submissionId, conversationId, file, room) {
  return requestJson(`/api/submissions/${submissionId}/photos?room=${encodeURIComponent(room)}`, {
    method: "POST",
    headers: { "X-Conversation-Id": conversationId, "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
}
