import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "./api";
import { apiFetchWithTurnstile } from "./turnstile";

vi.mock("./api", () => ({ apiFetch: vi.fn() }));

describe("apiFetchWithTurnstile", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "public-site-key");
    delete window.turnstile;
  });

  afterEach(() => {
    delete window.turnstile;
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("only loads Turnstile after an uncached request asks for a challenge", async () => {
    apiFetch
      .mockResolvedValueOnce({ status: 200 })
      .mockResolvedValueOnce({ status: 428 })
      .mockResolvedValueOnce({ status: 202 });

    await apiFetchWithTurnstile("/repos/analyze", { method: "POST" });
    expect(apiFetch).toHaveBeenCalledTimes(1);

    const turnstile = {
      render: vi.fn((_container, options) => {
        queueMicrotask(() => options.callback("challenge-token"));
        return "widget-1";
      }),
      execute: vi.fn(),
      remove: vi.fn(),
    };
    vi.spyOn(document.head, "appendChild").mockImplementation((script) => {
      window.turnstile = turnstile;
      queueMicrotask(() => script.onload());
      return script;
    });

    await apiFetchWithTurnstile("/repos/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });

    expect(apiFetch).toHaveBeenCalledTimes(3);
    expect(apiFetch.mock.calls[2][1].headers).toEqual({
      "content-type": "application/json",
      "x-turnstile-token": "challenge-token",
    });
    expect(turnstile.execute).toHaveBeenCalledWith("widget-1");
    expect(turnstile.remove).toHaveBeenCalledWith("widget-1");
  });
});
