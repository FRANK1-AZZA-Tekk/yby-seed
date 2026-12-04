import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

describe("YBY design tokens", () => {
  it("should pin web touch min to 48px and keep U0 hex palette", () => {
    const css = readFileSync(join(here, "tokens.css"), "utf8");
    expect(css).toMatch(/--yby-touch-min:\s*48px/);
    expect(css).toMatch(/--yby-color-bg:\s*#000000/);
    expect(css).toMatch(/--yby-color-fg:\s*#ffffff/i);
    expect(css).toMatch(/--yby-color-critical:\s*#ff3b30/i);
    expect(css).toMatch(/--yby-focus-ring:/);
    expect(css).not.toMatch(/#00ff66/i);
    expect(css).not.toMatch(/backdrop-filter/);
  });

  it("should declare reduced-motion and focus-visible in app.css", () => {
    const css = readFileSync(join(here, "app.css"), "utf8");
    expect(css).toMatch(/prefers-reduced-motion:\s*reduce/);
    expect(css).toMatch(/:focus-visible/);
    expect(css).toMatch(/\.yby-stack/);
    expect(css).not.toMatch(/transition:\s*all/);
  });
});
