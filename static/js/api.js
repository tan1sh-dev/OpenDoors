/**
 * REST API Client & JWT Session Store for Open Doors.
 */

const TOKEN_KEY = 'open_doors_token';
const USER_KEY = 'open_doors_user';
const GUEST_CHAT_KEY = 'open_doors_guest_chat_id';

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

function randomId() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID().replace(/-/g, '');
  const bytes = new Uint8Array(16);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

/**
 * Chat session id. Signed-in users' history is tied to their account on the server;
 * guests get a random per-browser id so no two visitors ever share a conversation.
 */
export function getChatSessionId() {
  if (getToken()) return 'main';
  let id = localStorage.getItem(GUEST_CHAT_KEY);
  if (!id || id.length < 24) {
    id = `g${randomId()}`;
    localStorage.setItem(GUEST_CHAT_KEY, id);
  }
  return id;
}

function errorMessage(data, status) {
  const detail = data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => d?.msg || String(d)).join('; ');
  }
  if (status === 429) return 'Too many requests. Please wait a moment and try again.';
  if (status >= 500) return 'The server had a problem. Please try again.';
  return `Request failed (${status})`;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest(path, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  let resp;
  try {
    resp = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError('You appear to be offline. Check your connection and try again.', 0);
  }
  let data = null;
  const text = await resp.text();
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }

  if (!resp.ok) {
    // A stored token that the server no longer accepts (expired, password changed,
    // account disabled): drop it so the UI returns to the signed-out state.
    if (resp.status === 401 && token) {
      clearSession();
      window.dispatchEvent(new CustomEvent('opendoors:session-expired'));
    }
    throw new ApiError(errorMessage(data, resp.status), resp.status);
  }
  return data;
}
