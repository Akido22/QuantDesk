import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Badge } from "./Badge";

describe("Badge", () => {
  it("renders its content with the tone class", () => {
    render(<Badge tone="danger">live</Badge>);
    const badge = screen.getByText("live");
    expect(badge).toBeInTheDocument();
    expect(badge.className).toContain("text-rose-300");
  });

  it("uses the neutral tone by default", () => {
    render(<Badge>paper</Badge>);
    expect(screen.getByText("paper").className).toContain("text-mist-400");
  });
});
