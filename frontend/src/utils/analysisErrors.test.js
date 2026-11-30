import { describe, expect, it, vi } from "vitest";
import { getAnalysisError } from "./analysisErrors";

describe("getAnalysisError", () => {
  it("explains an exhausted AI budget without offering a retry", async () => {
    const response = {
      status: 429,
      statusText: "Too Many Requests",
      json: vi.fn().mockResolvedValue({ detail: "Hourly AI budget exceeded" }),
    };

    await expect(getAnalysisError(response)).resolves.toEqual({
      message: "AI budget used up",
      rateLimited: true,
    });
  });

  it("surfaces backend details for service-unavailable errors", async () => {
    const response = {
      status: 503,
      statusText: "Service Unavailable",
      json: vi.fn().mockResolvedValue({ detail: "AI service is temporarily unavailable" }),
    };

    await expect(getAnalysisError(response)).resolves.toEqual({
      message: "AI service is temporarily unavailable",
      rateLimited: false,
    });
  });
});