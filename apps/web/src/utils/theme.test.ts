import { describe, expect, it } from "vitest";
import { THEME_STORAGE_KEY, applyTheme, nextTheme, persistTheme, resolveTheme, tok } from "./theme";

function fakeStore(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (k: string) => (k in data ? data[k] : null),
    setItem: (k: string, v: string) => {
      data[k] = v;
    },
  };
}

describe("theme", () => {
  it("follows the system preference when nothing is saved", () => {
    expect(resolveTheme(fakeStore(), () => "light")).toBe("light");
    expect(resolveTheme(fakeStore(), () => "dark")).toBe("dark");
  });

  it("a saved choice wins over the system preference", () => {
    expect(resolveTheme(fakeStore({ [THEME_STORAGE_KEY]: "dark" }), () => "light")).toBe("dark");
  });

  it("ignores junk in storage", () => {
    expect(resolveTheme(fakeStore({ [THEME_STORAGE_KEY]: "purple" }), () => "light")).toBe("light");
  });

  it("toggling persists the choice and sets data-theme on the root", () => {
    const store = fakeStore();
    const attrs: Record<string, string> = {};
    const root = { setAttribute: (n: string, v: string) => (attrs[n] = v) };
    const next = nextTheme("dark");
    persistTheme(next, store);
    applyTheme(next, root);
    expect(next).toBe("light");
    expect(store.data[THEME_STORAGE_KEY]).toBe("light");
    expect(attrs["data-theme"]).toBe("light");
    expect(nextTheme(next)).toBe("dark");
  });

  it("does not throw when storage is unavailable", () => {
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
    };
    expect(() => persistTheme("light", broken)).not.toThrow();
    expect(resolveTheme(broken, () => "dark")).toBe("dark");
  });

  it("tok builds a CSS colour from a token", () => {
    expect(tok("diag-conflict")).toBe("rgb(var(--c-diag-conflict))");
    expect(tok("line", 0.1)).toBe("rgb(var(--c-line) / 0.1)");
  });
});
