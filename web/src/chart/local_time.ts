/**
 * The viewer's clock for the time axis. The times of the bars stay UTC everywhere; only the words on the axis and
 * the places where a day, a month or a year begins are local.
 */

const DAY_SECONDS = 86_400;
/** Every time zone changes its offset at a quarter of an hour. */
const BLOCK_SECONDS = 900;
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The numbers of the chart library's own axis: a higher one is the label that stays when there is little room. */
const YEAR = 70;
const MONTH = 60;
const DAY = 50;
const HALF_DAY = 33;
const WITHIN_A_DAY: readonly (readonly [seconds: number, weight: number])[] = [
  [43_200, HALF_DAY],
  [21_600, 32],
  [10_800, 31],
  [3600, 30],
  [1800, 22],
  [300, 21],
  [60, 20],
];

/** Asking the browser for every bar would be slow. */
const offsets = new Map<number, number>();

/** How far the viewer's clock is ahead of UTC at that moment, in seconds. */
function offsetAt(time: number): number {
  const block = Math.floor(time / BLOCK_SECONDS);
  const known = offsets.get(block);
  if (known !== undefined) return known;
  const offset = new Date(block * BLOCK_SECONDS * 1000).getTimezoneOffset() * -60;
  offsets.set(block, offset);
  return offset;
}

/** A date whose UTC fields are the local ones. */
function localDate(time: number): Date {
  return new Date((time + offsetAt(time)) * 1000);
}

/** How much a label at the bar `time` matters when the bar before it started at `previous`. */
export function tickWeight(time: number, previous: number): number {
  const now = time + offsetAt(time);
  const before = previous + offsetAt(previous);
  if (Math.floor(now / DAY_SECONDS) !== Math.floor(before / DAY_SECONDS)) return dayWeight(localDate(time), localDate(previous));
  const changed = WITHIN_A_DAY.find(([seconds]) => Math.floor(now / seconds) !== Math.floor(before / seconds));
  return changed?.[1] ?? 0;
}

function dayWeight(now: Date, before: Date): number {
  if (now.getUTCFullYear() !== before.getUTCFullYear()) return YEAR;
  if (now.getUTCMonth() !== before.getUTCMonth()) return MONTH;
  // The session of Monday can open on Sunday evening. The label of Monday is the one that should stay.
  return now.getUTCDay() === 0 ? HALF_DAY : DAY;
}

export function hourText(time: number): string {
  return localDate(time).toISOString().slice(11, 16);
}

export function dayText(time: number): string {
  const date = localDate(time);
  return `${WEEKDAYS[date.getUTCDay()] ?? ""} ${date.getUTCDate()}`;
}

export function monthText(time: number): string {
  return MONTHS[localDate(time).getUTCMonth()] ?? "";
}

export function yearText(time: number): string {
  return String(localDate(time).getUTCFullYear());
}

/** "Thu 14 Jan 14:35" */
export function momentText(time: number): string {
  return `${dayText(time)} ${monthText(time)} ${hourText(time)}`;
}
