import { useCallback, useState } from "react";
import { api, ApiError } from "@/api/client";
import type {
  ExtractionStatus,
  LcExtractionResponse,
  PiExtractionResponse,
  ShippingDocExtractionResponse,
} from "@/types/extraction";
import { logApiError } from "@/utils/logApiError";

type Kind = "lc" | "shipping" | "pi";

/**
 * Thin extraction hook for LC / PI / shipping-doc autofill.
 * Reuses the same status + review pattern as customer/inquiry extraction.
 */
export function useCommercialDocExtraction(kind: "lc"): {
  status: ExtractionStatus;
  error: string | null;
  response: LcExtractionResponse | null;
  extract: (file: File) => Promise<void>;
  clear: () => void;
};
export function useCommercialDocExtraction(kind: "shipping"): {
  status: ExtractionStatus;
  error: string | null;
  response: ShippingDocExtractionResponse | null;
  extract: (file: File, opts?: { type?: "bl" | "awb" | "packing_list"; orderId?: number | null }) => Promise<void>;
  clear: () => void;
};
export function useCommercialDocExtraction(kind: "pi"): {
  status: ExtractionStatus;
  error: string | null;
  response: PiExtractionResponse | null;
  extract: (file: File) => Promise<void>;
  clear: () => void;
};
export function useCommercialDocExtraction(kind: Kind) {
  const [status, setStatus] = useState<ExtractionStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<
    LcExtractionResponse | ShippingDocExtractionResponse | PiExtractionResponse | null
  >(null);

  const clear = useCallback(() => {
    setStatus("idle");
    setError(null);
    setResponse(null);
  }, []);

  const extract = useCallback(
    async (file: File, opts?: { type?: "bl" | "awb" | "packing_list"; orderId?: number | null }) => {
      setError(null);
      setStatus("uploading");
      try {
        const res =
          kind === "lc"
            ? await api.extractLcDocument(file)
            : kind === "pi"
              ? await api.extractPiDocument(file)
              : await api.extractShippingDocument(file, opts);
        setResponse(res);
        const partial =
          res.warnings.length > 0 ||
          Object.keys(res.fields).length === 0 ||
          res.unmapped_text.length > 0;
        setStatus(res.success ? (partial ? "partial" : "extracted") : "failed");
        if (!res.success) setError("No data could be extracted from this file.");
      } catch (e) {
        logApiError(`ai-extract-${kind}`, e);
        setStatus("failed");
        if (e instanceof ApiError) {
          const suffix = e.status === 429 ? " Try again in a minute." : "";
          setError(`${e.message}${suffix}`);
        } else {
          setError(e instanceof Error ? e.message : "Extraction request failed.");
        }
      }
    },
    [kind],
  );

  return { status, error, response, extract, clear };
}
