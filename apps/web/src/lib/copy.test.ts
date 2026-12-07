import { describe, expect, it } from "vitest";
import { ANONYMITY_COPY, containsForbiddenTerm, EMERGENCY_COPY, FORBIDDEN_TERMS } from "./copy";

const sources = import.meta.glob(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!./copy.ts"], {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("product copy", () => {
  it("uses the required anonymity wording without promising absolute anonymity", () => {
    expect(ANONYMITY_COPY).toBe("You can submit without providing your identity.");
    const all = Object.values(sources).join("\n").toLowerCase();
    for (const phrase of ["completely anonymous", "fully anonymous", "guaranteed anonymous", "100% anonymous"]) {
      expect(all).not.toContain(phrase);
    }
  });

  it("directs emergencies to 911", () => {
    expect(EMERGENCY_COPY).toContain("911");
  });

  it("never uses accusatory or enforcement language in UI source", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(10);
    for (const [file, text] of Object.entries(sources)) {
      expect(containsForbiddenTerm(text), file).toBeNull();
    }
  });

  it("detects forbidden terms case-insensitively", () => {
    expect(containsForbiddenTerm("Violation Confirmed")).toBe("violation confirmed");
    expect(FORBIDDEN_TERMS).toContain("offender");
    expect(containsForbiddenTerm("Report received")).toBeNull();
  });

  it("does not claim production readiness or official authorization", () => {
    const all = Object.values(sources).join("\n").toLowerCase();
    for (const phrase of ["trl 7", "production-ready", "production ready", "authorized by the city", "legally compliant"]) {
      expect(all).not.toContain(phrase);
    }
  });
});
