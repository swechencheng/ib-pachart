/**
 * Blocks below each other without overlap, each one as near as possible to where it wants to be. The result
 * follows its input without jumps as long as the order of the blocks stays the same.
 */

/** Between two blocks. */
export const GAP = 2;

export interface Block {
  readonly key: string;
  /** Where its middle wants to be. */
  readonly y: number;
  readonly height: number;
  /** What a pixel up and a pixel down cost: the others make room for a block that is dear to move. */
  readonly up: number;
  readonly down: number;
}

/** Neighbours that touch each other move as one. `at` is where the first block of the stack would lie then. */
interface Cluster {
  readonly blocks: readonly Block[];
  readonly at: number;
}

/** `blocks` from top to bottom, this order is kept. The result holds the middle of each one. */
export function stack(blocks: readonly Block[], top: number, bottom: number): ReadonlyMap<string, number> {
  const offsets = offsetsOf(blocks, bottom - top);
  const [highest, lowest] = limitsOf(blocks, offsets.at(-1) ?? 0, top, bottom);
  // Without its offset every block wants a place of its own, and the places must not decrease: neighbours for
  // whom they would are joined at the place that is cheapest for all of them.
  let clusters: readonly Cluster[] = [];
  blocks.forEach((block, index) => {
    const y = block.y - (offsets[index] ?? 0);
    clusters = settled([...clusters, { blocks: [{ ...block, y }], at: y }]);
  });
  const places = clusters.flatMap(({ blocks: members, at }) => members.map(() => Math.min(Math.max(at, highest), lowest)));
  return new Map(blocks.map(({ key }, index) => [key, (places[index] ?? 0) + (offsets[index] ?? 0)]));
}

/** The distances from the first block, pressed together when the blocks need more than `space`. */
function offsetsOf(blocks: readonly Block[], space: number): readonly number[] {
  let last = 0;
  const offsets = blocks.map(({ height }, index) => {
    const before = blocks[index - 1];
    last += before === undefined ? 0 : (before.height + height) / 2 + GAP;
    return last;
  });
  const free = Math.max(0, space - halfOf(blocks[0]) - halfOf(blocks.at(-1)));
  return last <= free ? offsets : offsets.map((offset) => (offset * free) / last);
}

function limitsOf(blocks: readonly Block[], reach: number, top: number, bottom: number): readonly [number, number] {
  const highest = top + halfOf(blocks[0]);
  const lowest = bottom - halfOf(blocks.at(-1)) - reach;
  const middle = (highest + lowest) / 2;
  return highest <= lowest ? [highest, lowest] : [middle, middle];
}

const halfOf = (block: Block | undefined): number => (block?.height ?? 0) / 2;

function settled(clusters: readonly Cluster[]): readonly Cluster[] {
  const [before, last] = clusters.slice(-2);
  if (before === undefined || last === undefined || before.at <= last.at) return clusters;
  const blocks = [...before.blocks, ...last.blocks];
  return settled([...clusters.slice(0, -2), { blocks, at: cheapest(blocks) }]);
}

/** Where the blocks that want to go up pull as strongly as those that want to go down. */
function cheapest(blocks: readonly Block[]): number {
  const pull = (at: number): number => blocks.reduce((sum, { y, up, down }) => sum + (at - y) * (at < y ? up : down), 0);
  const stops = blocks.map(({ y }) => y).sort((a, b) => a - b);
  const below = stops.findLast((y) => pull(y) <= 0) ?? 0;
  const costs = blocks.map(({ y, up, down }) => (y <= below ? down : up));
  const sum = costs.reduce((total, cost) => total + cost, 0);
  return blocks.reduce((total, { y }, index) => total + y * (costs[index] ?? 0), 0) / sum;
}
