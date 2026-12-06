import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import NodeDetail from "./NodeDetail";
import { apiFetch } from "../../utils/api";

vi.mock("../../utils/api", () => ({
  apiFetch: vi.fn(),
}));

const node = {
  id: "src/components/App.jsx",
  path: "src/components/App.jsx",
  language: "javascript",
  line_count: 42,
  import_count: 2,
};

function renderNodeDetail(props = {}) {
  return render(
    <NodeDetail
      node={node}
      edges={[]}
      repoId={17}
      repoOwner="octocat"
      repoName="demo"
      repoBranch="main"
      aiEnabled={false}
      {...props}
    />,
  );
}

describe("NodeDetail", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders the selected file path", () => {
    renderNodeDetail();

    expect(screen.getByText("App.jsx")).toBeTruthy();
    expect(screen.getByText("src/components")).toBeTruthy();
  });

  it("shows the AI summary in the info tab", () => {
    renderNodeDetail({
      node: {
        ...node,
        ai_summary: "Renders the main application view.",
        ai_summary_detail: null,
      },
    });

    expect(screen.getByRole("tab", { name: "Info" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("Renders the main application view.")).toBeTruthy();
  });

  it("calls apiFetch when AI analysis is requested", async () => {
    apiFetch.mockResolvedValue({
      ok: true,
      json: async () => ({ ai_summary: "A component." }),
    });
    const user = userEvent.setup();
    renderNodeDetail({ aiEnabled: true });

    await user.click(screen.getByRole("button", { name: /Run AI analysis/ }));

    await waitFor(() => {
      expect(apiFetch).toHaveBeenCalledWith("/files/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo_id: 17, file_path: "src/components/App.jsx" }),
      });
    });

  });
});