/** Keeps the parts of the page apart from each other. */

import type { ComponentChildren, JSX } from "preact";
import { useErrorBoundary } from "preact/hooks";
import { reportOnce } from "../net/report.ts";

interface Props {
  /** What the trader reads instead. */
  readonly words: string;
  readonly children: ComponentChildren;
}

/** What fails inside of it is replaced by a sentence, and the rest of the page goes on. */
export function Guard({ words, children }: Props): JSX.Element {
  const [error] = useErrorBoundary((failure: unknown) => reportOnce(words, failure));
  if (error === undefined) return <>{children}</>;
  return (
    <p class="failure" role="alert">
      {words}
    </p>
  );
}
