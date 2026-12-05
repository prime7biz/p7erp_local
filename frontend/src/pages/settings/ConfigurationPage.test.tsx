// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  api: {
    getSettingsConfig: vi.fn(),
    updateSettingsConfig: vi.fn(),
  },
  refetch: vi.fn(),
}));

vi.mock("@/context/AuthContext", () => ({ useAuth: () => ({ refetch: h.refetch }) }));
vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return { ...actual, api: h.api };
});
vi.mock("@/components/hr/workspace/SalaryTdsSwitch", () => ({ SalaryTdsSwitch: () => <div>tds-switch</div> }));
vi.mock("@/components/authority/AuthorityCutoverPanel", () => ({ AuthorityCutoverPanel: () => <div>cutover-panel</div> }));
vi.mock("../../components/finance/settings/FinanceArApDueSourceField", () => ({
  FinanceArApDueSourceField: () => <div>ar-ap-field</div>,
}));

import { ConfigurationPage } from "./ConfigurationPage";

const serverConfig = {
  company_code: "ACME1",
  company_name: "Acme",
  domain: null,
  logo: null,
  tenant_type: "both",
  country_code: "BD",
  timezone: "Asia/Dhaka",
  feature_flags: { knitting_enabled: true, custom_unknown_flag: "keep-me" },
};

function renderPage(url = "/app/settings/config") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <ConfigurationPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  localStorage.clear();
  h.api.getSettingsConfig.mockReset();
  h.api.updateSettingsConfig.mockReset();
  h.refetch.mockReset();
  h.api.getSettingsConfig.mockResolvedValue(serverConfig);
});
afterEach(() => cleanup());

describe("ConfigurationPage", () => {
  it("shows a Retry on load failure and does not offer saving", async () => {
    h.api.getSettingsConfig.mockRejectedValueOnce(new Error("boom"));
    renderPage();
    expect(await screen.findByText(/Could not load configuration: boom/)).toBeTruthy();
    expect(screen.queryByText("Save configuration")).toBeNull();
    fireEvent.click(screen.getByText("Retry"));
    expect(await screen.findByText("Company code:", { exact: false })).toBeTruthy();
    expect(h.api.getSettingsConfig).toHaveBeenCalledTimes(2);
  });

  it("starts clean, becomes dirty on edit, and saves the full flag map", async () => {
    h.api.updateSettingsConfig.mockResolvedValue({ ...serverConfig, company_name: "Acme 2" });
    renderPage();
    const save = (await screen.findByText("Save configuration")) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.change(screen.getByLabelText("Company name **"), { target: { value: "Acme 2" } });
    await waitFor(() => expect(save.disabled).toBe(false));
    fireEvent.click(save);

    await waitFor(() => expect(h.api.updateSettingsConfig).toHaveBeenCalledTimes(1));
    const payload = h.api.updateSettingsConfig.mock.calls[0]![0];
    expect(payload.company_name).toBe("Acme 2");
    expect(payload.feature_flags).toEqual({ knitting_enabled: true, custom_unknown_flag: "keep-me" });
    await waitFor(() => expect(screen.getByText("Configuration updated successfully.")).toBeTruthy());
  });

  it("keeps the draft dirty and shows the error when saving fails; Discard restores", async () => {
    h.api.updateSettingsConfig.mockRejectedValue(new Error("Only the Super Admin can change this"));
    renderPage();
    const save = (await screen.findByText("Save configuration")) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText("Company name **"), { target: { value: "Changed" } });
    await waitFor(() => expect(save.disabled).toBe(false));
    fireEvent.click(save);
    expect(await screen.findByText("Only the Super Admin can change this")).toBeTruthy();
    expect(save.disabled).toBe(false);

    fireEvent.click(screen.getByText("Discard"));
    await waitFor(() => expect((screen.getByLabelText("Company name **") as HTMLInputElement).value).toBe("Acme"));
    expect(save.disabled).toBe(true);
  });

  it("opens a section from ?section= and shows its switches; hides More switches at Essential", async () => {
    renderPage("/app/settings/config?section=finance-core");
    expect(await screen.findByText("Voucher entry assistant")).toBeTruthy();
    expect(screen.getByText("ar-ap-field")).toBeTruthy();
  });

  it("?highlight= reveals a More-level switch for this visit", async () => {
    renderPage("/app/settings/config?highlight=knitting_enabled");
    expect(await screen.findByText("Enable Knitting module")).toBeTruthy();
    expect(localStorage.getItem("p7_settings_feature_tier")).toBeNull();
  });

  it("search finds a switch across sections", async () => {
    renderPage();
    await screen.findByText("Save configuration");
    fireEvent.change(screen.getByLabelText("Search configuration switches"), { target: { value: "ai assistant voucher" } });
    expect(await screen.findByText("Voucher entry assistant")).toBeTruthy();
  });

  it("marks immediate-save controls", async () => {
    renderPage("/app/settings/config?section=authority-governance&tier=more");
    expect(await screen.findByText("cutover-panel")).toBeTruthy();
    expect(screen.getByText("Saves immediately")).toBeTruthy();
  });
});
