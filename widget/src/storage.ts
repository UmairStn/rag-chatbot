const STORAGE_PREFIX = "rag_chatbot_session_";

function getAvailableStorage(): Storage | null {
  if (typeof window === "undefined") {
    return null;
  }
  for (const kind of ["localStorage", "sessionStorage"] as const) {
    try {
      const store = window[kind];
      if (!store) continue;
      const probeKey = `${STORAGE_PREFIX}__probe__`;
      store.setItem(probeKey, "1");
      store.removeItem(probeKey);
      return store;
    } catch {
      // Blocked in privacy-restricted iframes
    }
  }
  return null;
}

export function loadSessionId(clientId: string): string | null {
  const store = getAvailableStorage();
  if (!store) return null;
  try {
    return store.getItem(`${STORAGE_PREFIX}${clientId}`);
  } catch {
    return null;
  }
}

export function saveSessionId(clientId: string, sessionId: string): void {
  if (!sessionId) return;
  const store = getAvailableStorage();
  if (!store) return;
  try {
    store.setItem(`${STORAGE_PREFIX}${clientId}`, sessionId);
  } catch {
    // Ignore quota/security errors
  }
}

export function clearSessionId(clientId: string): void {
  const store = getAvailableStorage();
  if (!store) return;
  try {
    store.removeItem(`${STORAGE_PREFIX}${clientId}`);
  } catch {
    // Ignore errors
  }
}
