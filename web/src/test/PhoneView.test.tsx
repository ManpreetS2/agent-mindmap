import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Activity } from "@shared/types";
import { MindmapView } from "../views/MindmapView";
import emptyFixture from "../fixtures/state-empty.json";
import { renderMindmap } from "./renderMindmap";

const desktopMatchMedia = window.matchMedia;

afterEach(() => {
  window.matchMedia = desktopMatchMedia;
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
});
