// @vitest-environment happy-dom
import { beforeEach, expect, test, vi } from "vitest";
import { judgeBuild } from "../../src/net/build_check.ts";
import { PROTOCOL_VERSION as THIS } from "../../src/protocol.ts";

const NEXT = THIS + 1;

beforeEach(() => sessionStorage.clear());

test("a page from the build of the server fits", () => {
  expect(judgeBuild({ version: THIS, build: "a" }, "a")).toBe("fits");
});

test("another build: load the page again, but only once for this build of the server", () => {
  expect(judgeBuild({ version: THIS, build: "b" }, "a")).toBe("reload");
  expect(judgeBuild({ version: THIS, build: "b" }, "a")).toBe("other build");
  expect(judgeBuild({ version: THIS, build: "b" }, "a")).toBe("other build");
  expect(judgeBuild({ version: THIS, build: "c" }, "a")).toBe("reload");
});

test("when loading again has helped, the next change of the server may do it again", () => {
  judgeBuild({ version: THIS, build: "b" }, "a");
  expect(judgeBuild({ version: THIS, build: "b" }, "b")).toBe("fits");

  expect(judgeBuild({ version: THIS, build: "a" }, "b")).toBe("reload");
});

test("another version of the protocol is worse than another build", () => {
  expect(judgeBuild({ version: NEXT, build: "a" }, "a")).toBe("reload");
  expect(judgeBuild({ version: NEXT, build: "a" }, "a")).toBe("other version");
});

test("a page from the development server fits every build, but not every version", () => {
  expect(judgeBuild({ version: THIS, build: "b" }, "dev")).toBe("fits");
  expect(judgeBuild({ version: NEXT, build: "b" }, "dev")).toBe("reload");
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

  expect(judgeBuild({ version: THIS, build: "b" }, "a", blocked)).toBe("other build");
});
