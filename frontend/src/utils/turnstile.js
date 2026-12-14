import { apiFetch } from "./api";

const TURNSTILE_SCRIPT_URL =
  "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
let turnstileScriptPromise;

function loadTurnstile() {
  if (window.turnstile) return Promise.resolve(window.turnstile);

  if (!turnstileScriptPromise) {
    turnstileScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = TURNSTILE_SCRIPT_URL;
      script.async = true;
      script.defer = true;
      script.onload = () => {
        if (window.turnstile) {
          resolve(window.turnstile);
        } else {
          reject(new Error("Could not initialize CAPTCHA verification."));
        }
      };
      script.onerror = () => reject(new Error("Could not load CAPTCHA verification."));
      document.head.appendChild(script);
    }).catch((error) => {
      turnstileScriptPromise = undefined;
      throw error;
    });
  }

  return turnstileScriptPromise;
}

async function getTurnstileToken(siteKey) {
  if (!siteKey) {
    throw new Error("CAPTCHA is enabled, but VITE_TURNSTILE_SITE_KEY is not configured.");
  }

  const turnstile = await loadTurnstile();
  return new Promise((resolve, reject) => {
    const container = document.createElement("div");
    document.body.appendChild(container);
    let widgetId;
    let settled = false;
    const timeout = window.setTimeout(
      () => finish(reject, new Error("CAPTCHA verification timed out.")),
      120_000,
    );

    function finish(callback, value) {
      if (settled) return;
      settled = true;
      window.clearTimeout(timeout);
      if (widgetId !== undefined) turnstile.remove(widgetId);
      container.remove();
      callback(value);
    }

    try {
      widgetId = turnstile.render(container, {
        sitekey: siteKey,
        size: "invisible",
        execution: "execute",
        callback: (token) => finish(resolve, token),
        "error-callback": () => {
          finish(reject, new Error("CAPTCHA verification failed."));
          return false;
        },
        "expired-callback": () => finish(reject, new Error("CAPTCHA token expired.")),
        "timeout-callback": () => finish(reject, new Error("CAPTCHA verification timed out.")),
      });
      turnstile.execute(widgetId);
    } catch (error) {
      finish(reject, error);
    }
  });
}

export async function apiFetchWithTurnstile(path, options) {
  const response = await apiFetch(path, options);
  if (response.status !== 428) return response;

  const token = await getTurnstileToken(
    (import.meta.env.VITE_TURNSTILE_SITE_KEY || "").trim(),
  );
  const headers = new Headers(options?.headers || {});
  headers.set("X-Turnstile-Token", token);
  return apiFetch(path, {
    ...options,
    headers: Object.fromEntries(headers.entries()),
  });
}
