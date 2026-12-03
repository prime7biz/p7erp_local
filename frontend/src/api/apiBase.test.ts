// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

describe("resolveApiBase", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it("returns empty string on a company slug host even when VITE_API_BASE_URL is absolute apex", async () => {
    vi.stubGlobal("location", {
      hostname: "lakhsma.prime7erp.com",
      port: "",
      href: "https://lakhsma.prime7erp.com/login",
    });
    vi.stubEnv("VITE_API_BASE_URL", "https://prime7erp.com");
    const { resolveApiBase } = await import("./apiBase");
    expect(resolveApiBase()).toBe("");
  });

  it("keeps configured base on apex prime7erp.com", async () => {
    vi.stubGlobal("location", {
      hostname: "prime7erp.com",
      port: "",
      href: "https://prime7erp.com/login",
    });
    vi.stubEnv("VITE_API_BASE_URL", "https://prime7erp.com");
    const { resolveApiBase } = await import("./apiBase");
    expect(resolveApiBase()).toBe("https://prime7erp.com");
  });

  it("returns empty string for localhost:5173 when configured as localhost:8000", async () => {
    vi.stubGlobal("location", {
      hostname: "localhost",
      port: "5173",
      href: "http://localhost:5173/login",
    });
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000");
    const { resolveApiBase } = await import("./apiBase");
    expect(resolveApiBase()).toBe("");
  });

  it("does not treat www or platform as company hosts", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "https://api.example.com");
    for (const hostname of ["www.prime7erp.com", "platform.prime7erp.com"]) {
      vi.stubGlobal("location", { hostname, port: "", href: `https://${hostname}/` });
      vi.resetModules();
      const { resolveApiBase } = await import("./apiBase");
      expect(resolveApiBase()).toBe("https://api.example.com");
    }
  });
});
