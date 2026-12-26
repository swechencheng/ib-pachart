// @vitest-environment happy-dom
import { beforeEach, expect, test, vi } from "vitest";
import { judgeBuild } from "../../src/net/build_check.ts";

beforeEach(() => sessionStorage.clear());

test("a page from the build of the server fits", () => {
  expect(judgeBuild({ version: 1, build: "a" }, "a")).toBe("fits");
});

test("another build: load the page again, but only once for this build of the server", () => {
  expect(judgeBuild({ version: 1, build: "b" }, "a")).toBe("reload");
  expect(judgeBuild({ version: 1, build: "b" }, "a")).toBe("other build");
  expect(judgeBuild({ version: 1, build: "b" }, "a")).toBe("other build");
  expect(judgeBuild({ version: 1, build: "c" }, "a")).toBe("reload");
});

test("when loading again has helped, the next change of the server may do it again", () => {
  judgeBuild({ version: 1, build: "b" }, "a");
  expect(judgeBuild({ version: 1, build: "b" }, "b")).toBe("fits");

  expect(judgeBuild({ version: 1, build: "a" }, "b")).toBe("reload");
});

test("another version of the protocol is worse than another build", () => {
  expect(judgeBuild({ version: 2, build: "a" }, "a")).toBe("reload");
  expect(judgeBuild({ version: 2, build: "a" }, "a")).toBe("other version");
});

test("a page from the development server fits every build, but not every version", () => {
  expect(judgeBuild({ version: 1, build: "b" }, "dev")).toBe("fits");
  expect(judgeBuild({ version: 2, build: "b" }, "dev")).toBe("reload");
});

test("without a memory the page is never loaded again, it could go on for ever", () => {
  const blocked = {
    ...sessionStorage,
    getItem: vi.fn(() => null),
    setItem: vi.fn(() => {
      throw new DOMException("no room", "QuotaExceededError");
    }),
    removeItem: vi.fn(),
  };

  expect(judgeBuild({ version: 1, build: "b" }, "a", blocked)).toBe("other build");
});
