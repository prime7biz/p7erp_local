/**
 * Phone placeholder hint by country. Only a hint: the stored value is whatever the user types
 * (no SMS check, no reformatting).
 */
const CALLING: Record<string, { code: string; example: string }> = {
  BD: { code: "+880", example: "1XXX-XXXXXX" },
  IN: { code: "+91", example: "98XXX XXXXX" },
  CN: { code: "+86", example: "13X XXXX XXXX" },
  VN: { code: "+84", example: "9X XXX XXXX" },
  PK: { code: "+92", example: "3XX XXXXXXX" },
  LK: { code: "+94", example: "7X XXX XXXX" },
  MM: { code: "+95", example: "9X XXX XXXX" },
  KH: { code: "+855", example: "XX XXX XXX" },
  TR: { code: "+90", example: "5XX XXX XX XX" },
  US: { code: "+1", example: "XXX XXX XXXX" },
  GB: { code: "+44", example: "7XXX XXXXXX" },
  DE: { code: "+49", example: "15X XXXXXXXX" },
};

export function phonePlaceholder(countryCode: string): string {
  const row = CALLING[countryCode];
  return row ? `${row.code} ${row.example}` : "+<country code> <number>";
}
