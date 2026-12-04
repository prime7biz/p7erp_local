import { describe, expect, it } from "vitest";
import { normalizeProvenance, PROVENANCE_CLASSES } from "./provenanceClass";

describe("normalizeProvenance", () => {
  it("maps backend labels to the 7 provenance classes", () => {
    expect(normalizeProvenance("Actual")).toBe("verified_actual");
    expect(normalizeProvenance("Calculated")).toBe("calculated");
    expect(normalizeProvenance("Estimated")).toBe("estimated");
    expect(normalizeProvenance("Forecast")).toBe("forecast");
    expect(normalizeProvenance("Hypothetical scenario")).toBe("hypothetical");
    expect(normalizeProvenance("Recommendation")).toBe("recommendation");
    expect(normalizeProvenance("Unavailable")).toBe("unavailable");
    expect(PROVENANCE_CLASSES).toHaveLength(7);
  });

  it("returns null for empty or unknown text", () => {
    expect(normalizeProvenance("")).toBeNull();
    expect(normalizeProvenance(undefined)).toBeNull();
    expect(normalizeProvenance("something else")).toBeNull();
  });
});
