import { expect, test } from "vitest";

test("frontend test runner uses the pinned Node.js major", () => {
  expect(process.versions.node.split(".")[0]).toBe("26");
});
