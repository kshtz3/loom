// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import { SearchableSelect } from "../src/ui/searchable-select.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("SearchableSelect (9.11)", () => {
  it("hides search below threshold and supports keyboard navigation and selection", () => {
    const onChange = vi.fn();
    render(
      <SearchableSelect
        value="a"
        ariaLabel="Model selector"
        options={[
          { value: "a", label: "Alpha" },
          { value: "b", label: "Beta" },
          { value: "c", label: "Gamma" },
        ]}
        onChange={onChange}
      />,
    );

    const trigger = screen.getByRole("button", { name: "Model selector" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(screen.queryByRole("textbox")).toBeNull();

    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("b");
  });

  it("shows search input automatically when options length >= 10 and filters matches", () => {
    const onChange = vi.fn();
    const options = Array.from({ length: 12 }, (_, idx) => ({
      value: `opt-${idx}`,
      label: idx === 10 ? "NVIDIA Nemotron" : `Provider ${idx}`,
    }));
    render(
      <SearchableSelect
        value="opt-0"
        ariaLabel="Provider selector"
        options={options}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Provider selector" }));
    const search = screen.getByRole("searchbox");
    fireEvent.change(search, { target: { value: "nemotron" } });
    fireEvent.click(screen.getByRole("option", { name: /NVIDIA Nemotron/i }));
    expect(onChange).toHaveBeenCalledWith("opt-10");
  });
});
