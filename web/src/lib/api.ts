import { getCsrfToken } from "@studypilot/api-client";
import { client } from "@studypilot/api-client/client";

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

export type Problem = {
  status?: number;
  code?: string;
  title?: string;
  detail?: string;
  errors?: { field: string; message: string }[];
};

export function isUnauthenticated(error: unknown): boolean {
  return (error as Problem | null)?.code === "unauthenticated";
}

/** The server's own words for an error, or `fallback`. */
export function problemMessage(error: unknown, fallback: string): string {
  const p = error as Problem | null;
  return p?.detail ?? p?.title ?? fallback;
}

let configured = false;

/** Same-origin client config. Safe to call more than once. */
export function configureApiClient() {
  if (configured) return;
  configured = true;
  client.setConfig({
    baseUrl: window.location.origin,
    credentials: "same-origin",
    // Resolve fetch lazily so test stubs are honored.
    fetch: (input) => globalThis.fetch(input),
  });
  client.interceptors.response.use(async (response, request) => {
    if (response.ok && new URL(request.url).pathname === "/api/me") {
      const body = (await response.clone().json()) as { csrf_token?: string };
      if (body.csrf_token) csrfToken = body.csrf_token;
    }
    return response;
  });
  client.interceptors.request.use(async (request) => {
    if (!UNSAFE.has(request.method.toUpperCase())) return request;
    if (!csrfToken) {
      const { data } = await getCsrfToken({ throwOnError: true });
      csrfToken = data.csrf_token;
    }
    request.headers.set("X-CSRF-Token", csrfToken);
    return request;
  });
}
