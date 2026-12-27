import type { Locator } from "@playwright/test";

/** How many pixels of `target` have exactly this colour. The chart is a canvas: what it shows can only be seen. */
export async function countPixels(target: Locator, colour: string): Promise<number> {
  const picture = (await target.screenshot()).toString("base64");
  return await target.page().evaluate(
    async ([data, wanted]) => {
      const image = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (sign) => sign.charCodeAt(0))]));
      const context = new OffscreenCanvas(image.width, image.height).getContext("2d");
      if (context === null) throw new Error("no canvas");
      context.drawImage(image, 0, 0);
      const pixels = new Uint32Array(context.getImageData(0, 0, image.width, image.height).data.buffer);
      const [red, green, blue] = [1, 3, 5].map((start) => Number.parseInt(wanted.slice(start, start + 2), 16));
      const value = ((255 << 24) | ((blue ?? 0) << 16) | ((green ?? 0) << 8) | (red ?? 0)) >>> 0;
      return pixels.reduce((count, pixel) => count + Number(pixel === value), 0);
    },
    [picture, colour] as const,
  );
}
