import { describe, expect, it } from "vitest";

import { en } from "./en";
import { ru } from "./ru";

describe("i18n dictionaries", () => {
  it("have exactly the same keys", () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(ru).sort());
  });

  it("have no empty translations", () => {
    for (const [key, value] of Object.entries(ru)) {
      expect(value, `ru:${key}`).not.toBe("");
    }
    for (const [key, value] of Object.entries(en)) {
      expect(value, `en:${key}`).not.toBe("");
    }
  });
});
