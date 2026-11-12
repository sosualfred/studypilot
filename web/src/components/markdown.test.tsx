import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { Markdown } from "./markdown";

afterEach(cleanup);

test("a page transcript renders its math with KaTeX", () => {
  const { container } = render(
    <Markdown>
      {"The slope is $a_1 + b_1$.\n\n$$\n\\int_0^1 x^2\\,dx = \\frac{1}{3}\n$$"}
    </Markdown>,
  );
  expect(container.querySelector(".katex-display")).not.toBeNull();
  expect(container.querySelectorAll(".katex")).toHaveLength(2);
  expect(container.querySelector(".katex-error")).toBeNull();
});

test("raw HTML stays text", () => {
  const { container } = render(
    <Markdown>
      {'<img src="x" onerror="alert(1)"> and <script>x()</script>'}
    </Markdown>,
  );
  expect(container.querySelector("img, script")).toBeNull();
});
