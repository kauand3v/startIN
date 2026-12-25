import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

vi.mock("next/navigation", () => import("./src/test/navigation"));

if (typeof window !== "undefined") {
  // Not in jsdom, and used by Radix, the stage and the media queries.
  window.matchMedia ??= (query: string) =>
    ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList;
  window.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
}

afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  if (typeof window === "undefined") return;
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  const [{ router }, { useUi }, { useComposer }, { useToasts }] = await Promise.all([
    import("./src/test/navigation"),
    import("./src/stores/ui"),
    import("./src/stores/composer"),
    import("./src/stores/toasts"),
  ]);
  Object.values(router).forEach((mock) => mock.mockClear());
  useUi.setState(useUi.getInitialState());
  useComposer.getState().reset();
  useToasts.setState({ toasts: [] });
});
