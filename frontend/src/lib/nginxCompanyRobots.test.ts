import { describe, expect, it } from "vitest";
import nginxProdConf from "../../nginx.prod.conf?raw";

describe("nginx.prod.conf company-host X-Robots-Tag", () => {
  it("maps company slug hosts to noindex and excludes www/platform/apex", () => {
    expect(nginxProdConf).toMatch(/map\s+\$host\s+\$p7_company_x_robots/);
    expect(nginxProdConf).toMatch(/noindex,\s*nofollow/);
    expect(nginxProdConf).toMatch(/www\.prime7erp\.com\s+""/);
    expect(nginxProdConf).toMatch(/platform\.prime7erp\.com\s+""/);
    expect(nginxProdConf).toMatch(/~?\*?\[a-z0-9\].*prime7erp\\\.com\$/);
    expect(nginxProdConf).toMatch(/add_header\s+X-Robots-Tag\s+\$p7_company_x_robots\s+always/);
  });
});
