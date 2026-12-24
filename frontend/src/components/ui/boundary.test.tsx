import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Boundary } from "./boundary";

const Broken = () => {
  throw new Error("no context");
};

it("keeps a fault inside, and reports it once", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const onError = vi.fn();
  render(
    <>
      <p>The rest of the page</p>
      <Boundary fallback={<p>Instead</p>} onError={onError}>
        <Broken />
      </Boundary>
    </>,
  );
  expect(screen.getByText("Instead")).toBeVisible();
  expect(screen.getByText("The rest of the page")).toBeVisible();
  expect(onError).toHaveBeenCalledTimes(1);
});
