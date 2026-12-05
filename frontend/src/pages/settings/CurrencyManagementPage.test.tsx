// @vitest-environment jsdom
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  api: {
    listCurrencyExchangeRates: vi.fn(),
    createCurrencyExchangeRate: vi.fn(),
    updateCurrencyExchangeRate: vi.fn(),
    deleteCurrencyExchangeRate: vi.fn(),
  },
}));

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return { ...actual, api: h.api };
});

import { CurrencyManagementPage } from "./CurrencyManagementPage";

beforeEach(() => {
  for (const fn of Object.values(h.api)) fn.mockReset();
  h.api.listCurrencyExchangeRates.mockResolvedValue([
    {
      id: 1,
      from_currency: "USD",
      to_currency: "BDT",
      exchange_rate: "110.000000",
      effective_date: "2026-11-01",
      source: "manual",
      is_active: true,
    },
  ]);
});

afterEach(cleanup);

describe("CurrencyManagementPage", () => {
  it("uses one Actions menu per row instead of side-by-side Edit/Delete", async () => {
    render(
      <MemoryRouter>
        <CurrencyManagementPage />
      </MemoryRouter>,
    );
    const trigger = await screen.findByRole("button", { name: /actions/i });
    // Edit/Delete are not visible until the menu opens.
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    fireEvent.click(trigger);
    expect(await screen.findByText("Edit")).toBeTruthy();
    expect(screen.getByText("Delete")).toBeTruthy();
  });
});
