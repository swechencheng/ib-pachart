import type { JSX } from "preact";

/** A text and what remains of it where there is little room; the style sheet chooses. The key around it has the full name. */
export function Short({ text, rest }: { readonly text: string; readonly rest: string }): JSX.Element {
  return (
    <>
      <span class="long">{text}</span>
      <span class="short">{rest}</span>
    </>
  );
}
