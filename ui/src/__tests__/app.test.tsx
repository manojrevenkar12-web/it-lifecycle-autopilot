import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { duration } from "../lib/format";
import fixture from "./fixture.json";

afterEach(() => vi.restoreAllMocks());
const ok = (body: unknown = fixture) => new Response(JSON.stringify(body));

describe("dashboard", () => {
  it("shows a skeleton, then every section", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(ok());
    render(<App />);
    expect(screen.getAllByLabelText("Loading results").length).toBeGreaterThan(0);
    for (const h of [/What one company spends/, /Accounts left open/, /Joiners, movers and leavers/, /Requests in the IT Slack/, /audit log/]) {
      expect(await screen.findByRole("heading", { name: h })).toBeTruthy();
    }
    expect(screen.getByRole("img", { name: /Accounts of people who had left/ })).toBeTruthy();
  });

  it("switches leaver and design", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(ok());
    render(<App />);
    const auto = await screen.findByRole("radio", { name: "Autopilot" });
    fireEvent.click(auto);
    await waitFor(() => expect(auto.getAttribute("aria-checked")).toBe("true"));
    expect(screen.getByRole("img", { name: /^Autopilot:/ })).toBeTruthy();
    const tabs = screen.getAllByRole("tab");
    fireEvent.click(tabs[2]!);
    expect(tabs[2]!.getAttribute("aria-selected")).toBe("true");
  });

  it("explains a failed load and retries", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response("", { status: 500 })).mockResolvedValue(ok());
    render(<App />);
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    fireEvent.click(screen.getByText("Try again"));
    expect(await screen.findByRole("heading", { name: /What one company spends/ })).toBeTruthy();
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("formats durations the way people say them", () => {
    expect(duration(null)).toBe("still open at the end");
    expect(duration(0.0002)).toBe("under a minute");
    expect(duration(0.5)).toBe("30 min");
    expect(duration(39.7)).toBe("40 h");
    expect(duration(88.9)).toBe("3.7 days");
  });
});
