"use client";

const STORE_KEY = "traveltrack.oauth";
const SCOPES = "openid email profile";

interface Pending {
  verifier: string;
  state: string;
  nonce: string;
  next: string;
}

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  for (const b of arr) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function random(len = 32): string {
  return b64url(crypto.getRandomValues(new Uint8Array(len)));
}

export function redirectUri(): string {
  return `${window.location.origin}/auth/callback`;
}

export async function startGoogleLogin(opts: {
  clientId: string;
  domainHint: string;
  next: string;
}): Promise<void> {
  const verifier = random(48);
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const pending: Pending = {
    verifier,
    state: random(16),
    nonce: random(16),
    next: opts.next,
  };
  sessionStorage.setItem(STORE_KEY, JSON.stringify(pending));

  const params = new URLSearchParams({
    client_id: opts.clientId,
    redirect_uri: redirectUri(),
    response_type: "code",
    scope: SCOPES,
    state: pending.state,
    nonce: pending.nonce,
    code_challenge: challenge,
    code_challenge_method: "S256",
    prompt: "select_account",
    ...(opts.domainHint ? { hd: opts.domainHint } : {}),
  });
  window.location.assign(`https://accounts.google.com/o/oauth2/v2/auth?${params}`);
}

export class OAuthError extends Error {}

export function completeGoogleLogin(): {
  code: string;
  codeVerifier: string;
  redirectUri: string;
  nonce: string;
  next: string;
} {
  const q = new URLSearchParams(window.location.search);
  const raw = sessionStorage.getItem(STORE_KEY);
  sessionStorage.removeItem(STORE_KEY);

  if (q.get("error")) {
    const desc = q.get("error_description") ?? q.get("error") ?? "";
    throw new OAuthError(desc.split(/\r?\n/)[0] || "Google sign-in was cancelled");
  }
  if (!raw) throw new OAuthError("Sign-in session expired. Please try again.");
  const pending = JSON.parse(raw) as Pending;
  const code = q.get("code");
  if (!code || q.get("state") !== pending.state) {
    throw new OAuthError("Sign-in check failed. Please try again.");
  }
  return {
    code,
    codeVerifier: pending.verifier,
    redirectUri: redirectUri(),
    nonce: pending.nonce,
    next: pending.next,
  };
}
