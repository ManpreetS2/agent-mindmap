import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Activity } from "@shared/types";
import { LedgerErrorView } from "../components/LedgerErrorView";
import { MindmapLoadingView } from "../components/MindmapLoadingView";
import { MindmapView } from "../views/MindmapView";
import { LEDGER_ERROR_PATH } from "../utils/viewState";
import { buildMindmapStatusBar } from "../utils/refreshFlow";
import emptyFixture from "../fixtures/state-empty.json";
import partialError from "../fixtures/state-partial-github-error.json";
import partialRate from "../fixtures/state-partial-github-rate-limited.json";
import partialSkipped from "../fixtures/state-partial-github-skipped.json";
import staleFixture from "../fixtures/state-stale.json";
import unparsedFixture from "../fixtures/state-unparsed.json";
import { renderMindmap } from "./renderMindmap";

const STALE_NOW = new Date("2026-10-20T12:00:00-07:00").getTime();

describe("UI states (MM-007)", () => {
  it("demo mode shows the source banner without a Retry the server refuses", () => {
    const data = {
      ...(partialSkipped as unknown as Activity),
      meta: { ...partialSkipped.meta, mode: "demo" },
    } as unknown as Activity;
    renderMindmap(
      <MindmapView
        activity={data}
        onRefresh={() => {}}
        statusBar={{ segments: ["GitHub: skipped"], retryDisabled: false, showRetry: true }}
      />,
    );
    expect(screen.getByText("GitHub: skipped")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("loading view shows ledger + GitHub message and skeletons", () => {
    render(<MindmapLoadingView />);
    expect(screen.getByText(/Reading ledger and GitHub/i)).toBeInTheDocument();
    expect(document.querySelectorAll(".skeleton-node").length).toBeGreaterThan(0);
  });

  it("empty fixture shows no-activity banner with idle graph nodes", () => {
    renderMindmap(<MindmapView activity={emptyFixture as unknown as Activity} />);
    expect(screen.getByText(/No activity recorded yet/i)).toBeInTheDocument();
    expect(screen.getByTestId("agent-node-director")).toBeInTheDocument();
  });

  it("empty fixture shows every bot as IDLE (QA-MM007-1)", () => {
    const data = emptyFixture as unknown as Activity;
    expect(data.nodes.length).toBeGreaterThan(0);
    for (const node of data.nodes) {
      expect(node.status).toBe("IDLE");
      expect(node.current_task).toBeUndefined();
    }
    renderMindmap(<MindmapView activity={data} />);
    const idlePills = screen.getAllByText("IDLE");
    expect(idlePills.length).toBe(data.nodes.length);
  });

  it("partial GitHub fixtures carry no GitHub events (QA-MM007-2)", () => {
    for (const partial of [partialError, partialSkipped, partialRate] as unknown as Activity[]) {
      for (const event of partial.events) {
        expect(event.source_url).not.toMatch(/github\.com/i);
      }
    }
  });

  it("partial GitHub error names the source in banner", () => {
    const activity = partialError as unknown as Activity;
    const statusBar = buildMindmapStatusBar({
      meta: activity.meta,
      sse: "connected",
      refreshError: null,
      rateLimitSeconds: null,
    });
    renderMindmap(<MindmapView activity={activity} statusBar={statusBar} />);
    expect(
      document.querySelector(".partial-source-banner")?.textContent,
    ).toMatch(/SOURCE UNAVAILABLE.*GitHub: error/i);
  });

  it("partial GitHub skipped names the source in banner", () => {
    const activity = partialSkipped as unknown as Activity;
    const statusBar = buildMindmapStatusBar({
      meta: activity.meta,
      sse: "connected",
      refreshError: null,
      rateLimitSeconds: null,
    });
    renderMindmap(<MindmapView activity={activity} statusBar={statusBar} />);
    expect(
      document.querySelector(".partial-source-banner")?.textContent,
    ).toMatch(/SOURCE UNAVAILABLE.*GitHub: skipped/i);
  });

  it("partial GitHub rate_limited names the source in banner", () => {
    const activity = partialRate as unknown as Activity;
    const statusBar = buildMindmapStatusBar({
      meta: activity.meta,
      sse: "connected",
      refreshError: null,
      rateLimitSeconds: null,
    });
    renderMindmap(<MindmapView activity={activity} statusBar={statusBar} />);
    expect(
      document.querySelector(".partial-source-banner")?.textContent,
    ).toMatch(/SOURCE UNAVAILABLE/i);
  });

  it("stale generated_at shows age hint", () => {
    renderMindmap(
      <MindmapView
        activity={staleFixture as unknown as Activity}
        nowMs={STALE_NOW}
      />,
    );
    expect(screen.getByText(/stale/i)).toBeInTheDocument();
    expect(screen.getByText(/refresh/i)).toBeInTheDocument();
  });

  it("unparsed fixture renders debug drawer toggle", () => {
    renderMindmap(<MindmapView activity={unparsedFixture as unknown as Activity} />);
    expect(screen.getByRole("button", { name: /Debug \(\d+\)/ })).toBeInTheDocument();
  });

  it("ledger error view shows path and retry", async () => {
    const user = userEvent.setup();
    let retried = false;
    render(<LedgerErrorView onRetry={() => { retried = true; }} />);
    expect(screen.getByRole("alert")).toHaveTextContent(LEDGER_ERROR_PATH);
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(retried).toBe(true);
  });
});
