import { describe, expect, it } from "vitest";
import { screenContextFromPath } from "./screenContext";

describe("screenContextFromPath", () => {
  it("detects record detail pages", () => {
    expect(screenContextFromPath("/app/orders/14")).toEqual({ route: "/app/orders/14", record_type: "order", record_id: 14 });
    expect(screenContextFromPath("/erp/app/customers/3/")?.record_type).toBe("customer");
    expect(screenContextFromPath("/app/accounts/vouchers/9")?.record_type).toBe("voucher");
    expect(screenContextFromPath("/app/hr/employees/21")?.record_id).toBe(21);
    expect(screenContextFromPath("/app/merchandising/styles/5")?.record_type).toBe("style");
    expect(screenContextFromPath("/app/inquiries/42")?.record_type).toBe("inquiry");
    expect(screenContextFromPath("/app/inquiries/42/edit")?.record_id).toBe(42);
    expect(screenContextFromPath("/app/quotations/7")?.record_type).toBe("quotation");
    expect(screenContextFromPath("/app/commercial/proforma-invoices/9/edit")?.record_type).toBe("proforma_invoice");
    expect(screenContextFromPath("/app/inventory/goods-receiving/3/print")?.record_type).toBe("goods_receiving");
    expect(screenContextFromPath("/app/inventory/delivery-challans/4")?.record_id).toBe(4);
    expect(screenContextFromPath("/app/inventory/purchase-orders/12/print")?.record_type).toBe("purchase_order");
  });

  it("builds chip context for PO and BTB without detail routes", async () => {
    const { screenContextForRecord } = await import("./screenContext");
    expect(screenContextForRecord("purchase_order", 9)?.record_id).toBe(9);
    expect(screenContextForRecord("btb_lc", 3)?.route).toContain("btb");
  });

  it("ignores lists, new forms and non-numeric ids", () => {
    expect(screenContextFromPath("/app/orders")).toBeNull();
    expect(screenContextFromPath("/app/orders/new")).toBeNull();
    expect(screenContextFromPath("/app/inquiries/new")).toBeNull();
    expect(screenContextFromPath("/app/customers/abc")).toBeNull();
    expect(screenContextFromPath("/app/orders/0")).toBeNull();
  });
});
