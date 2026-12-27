/** Numbers and texts as people read them. Prices come in ticks. */

import type { InstrumentInfo } from "./protocol.ts";

const MINUS = "\u2212";

type Grid = Pick<InstrumentInfo, "tickSize" | "decimals">;

/** 27645 ticks of 0.25 are "6911.25". */
export function priceText(ticks: number, grid: Grid): string {
  return (ticks * grid.tickSize).toFixed(grid.decimals);
}

/** The ticks of a typed price; null when it is no number or lies between two ticks. A decimal comma is fine. */
export function parsePrice(text: string, grid: Grid): number | null {
  const cleaned = text.trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null;
  const exact = Number(cleaned) / grid.tickSize;
  const ticks = Math.round(exact);
  return ticks > 0 && Math.abs(exact - ticks) < 1e-6 ? ticks : null;
}

/** An amount without a sign: "$23.75". */
export function moneyText(dollars: number): string {
  return `$${Math.abs(dollars).toFixed(2)}`;
}

/** "+$15.00", "−$23.75", "$0.00": a result always carries its sign. */
export function resultText(dollars: number): string {
  const amount = moneyText(dollars);
  if (amount === moneyText(0)) return amount;
  return `${dollars > 0 ? "+" : MINUS}${amount}`;
}

/** A distance in points with its sign: "+12.50". */
export function changeText(ticks: number, grid: Grid): string {
  const sign = ticks > 0 ? "+" : ticks < 0 ? MINUS : "";
  return `${sign}${priceText(Math.abs(ticks), grid)}`;
}

/** Seconds as "4:07"; from one hour on "17:23:05". */
export function clockText(seconds: number): string {
  const whole = Math.max(0, Math.ceil(seconds));
  const two = (value: number): string => String(value).padStart(2, "0");
  const [hours, minutes, rest] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
  return hours > 0 ? `${hours}:${two(minutes)}:${two(rest)}` : `${minutes}:${two(rest)}`;
}

const timeOfDay = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

/** Local time of day, "14:35". */
export function timeText(epochSeconds: number): string {
  return timeOfDay.format(epochSeconds * 1000);
}

const DAY_MS = 86_400_000;
const dayOfWeek = new Intl.DateTimeFormat("en", { weekday: "long" });

/** For the middle of a sentence: "23:00", or "00:00 on Monday" when the clock shows that time once more before the moment. */
export function momentText(epochSeconds: number, nowMs: number): string {
  const time = timeText(epochSeconds);
  const isFar = epochSeconds * 1000 - nowMs > DAY_MS;
  return isFar ? `${time} on ${dayOfWeek.format(epochSeconds * 1000)}` : time;
}

/** The server writes its texts for the middle of a line: "the market is closed" becomes "The market is closed". */
export function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
