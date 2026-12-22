import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Activity } from "@shared/types";
import { MindmapView } from "../views/MindmapView";
import emptyFixture from "../fixtures/state-empty.json";
import { renderMindmap } from "./renderMindmap";

const desktopMatchMedia = window.matchMedia;

const activity = emptyFixture as unknown as Activity;

function mockMedia(...matching: string[]) {
  window.matchMedia = (query: string) => ({
    ...desktopMatchMedia(query),
    matches: matching.includes(query),
  });
}

const PHONE = "(max-width: 767px)";
const REDUCED = "(prefers-reduced-motion: reduce)";

// jsdom has no scrollIntoView.
function spyScroll() {
  const spy = vi.fn();
  Element.prototype.scrollIntoView = spy;
  return spy;
}

function botButton(name: string) {
  const roster = screen.getByRole("table", { name: "Bots roster" });
  return within(roster).getByRole("button", { name });
}

afterEach(() => {
  window.matchMedia = desktopMatchMedia;
  delete (Element.prototype as Partial<Element>).scrollIntoView;
});

describe("phone width", () => {
  it("shows the list, not the hidden graph or a button leading to it", () => {
    window.matchMedia = (query: string) => ({
      ...desktopMatchMedia(query),
      matches: query === "(max-width: 767px)",
    });
    renderMindmap(<MindmapView activity={emptyFixture as unknown as Activity} />);
    expect(document.querySelector(".list-view")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /(graph|list) view/i }),
    ).not.toBeInTheDocument();
  });

  it("scrolls to the details on each tap of a row, not on live updates", async () => {
    mockMedia(PHONE);
    const scroll = spyScroll();
    const user = userEvent.setup();
    const { rerender } = renderMindmap(<MindmapView activity={activity} />);
    expect(scroll).not.toHaveBeenCalled();

    await user.click(botButton("Director"));
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll.mock.contexts[0]).toBe(
      screen.getByRole("complementary", { name: "Details for Director" }),
    );
    expect(scroll).toHaveBeenLastCalledWith({ behavior: "smooth", block: "start" });

    rerender(
      <div style={{ width: 1280, height: 720 }}>
        <MindmapView activity={structuredClone(activity)} />
      </div>,
    );
    expect(scroll).toHaveBeenCalledTimes(1);

    // Tapping the already selected row scrolls back to its details.
    await user.click(botButton("Director"));
    expect(scroll).toHaveBeenCalledTimes(2);
  });

  it.each(["{Enter}", " "])("scrolls on keyboard activation with %j", async (key) => {
    mockMedia(PHONE);
    const scroll = spyScroll();
    const user = userEvent.setup();
    renderMindmap(<MindmapView activity={activity} />);
    botButton("Director").focus();
    await user.keyboard(key);
    expect(scroll).toHaveBeenCalledTimes(1);
  });

  it("jumps without animation under reduced motion", async () => {
    mockMedia(PHONE, REDUCED);
    const scroll = spyScroll();
    renderMindmap(<MindmapView activity={activity} />);
    await userEvent.setup().click(botButton("Director"));
    expect(scroll).toHaveBeenLastCalledWith({ behavior: "instant", block: "start" });
  });

  it("does not scroll in the desktop list view", async () => {
    const scroll = spyScroll();
    renderMindmap(<MindmapView activity={activity} initialListView />);
    await userEvent.setup().click(botButton("Director"));
    expect(
      screen.getByRole("complementary", { name: "Details for Director" }),
    ).toBeInTheDocument();
    expect(scroll).not.toHaveBeenCalled();
  });
});
