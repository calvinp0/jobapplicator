import { expect, it } from "vitest";

import { readVersion, sourceHash } from "../scripts/version.mjs";

it("has a new version number for every change (run `npm run bump`)", async () => {
  expect((await readVersion()).source).toBe(await sourceHash());
});
