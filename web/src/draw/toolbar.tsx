/** The drawing tools at the left edge of the chart. */

import type { JSX } from "preact";
import { activeTool } from "../state.ts";
import type { Book } from "./book.ts";
import type { Commands } from "./commands.ts";
import { Icon } from "./icons.tsx";
import { freeKeyboard } from "./keyboard.ts";
import { isMac, keyText, type Tool, TOOLS } from "./tools.ts";

interface Props {
  readonly book: Pick<Book, "drawings">;
  readonly commands: Pick<Commands, "toggleTool" | "removeAll">;
}

export function ToolBar({ book, commands }: Props): JSX.Element {
  return (
    <div class="tools" role="group" aria-label="Drawing tools" data-active={activeTool.value !== null} onMouseDown={freeKeyboard}>
      {TOOLS.map((tool) => (
        <ToolKey key={tool.kind} tool={tool} onPress={() => commands.toggleTool(tool.kind)} />
      ))}
      <DeleteAll book={book} onPress={commands.removeAll} />
    </div>
  );
}

function ToolKey({ tool, onPress }: { readonly tool: Tool; readonly onPress: () => void }): JSX.Element {
  return (
    <button
      type="button"
      class="tool"
      aria-label={tool.name}
      title={`${tool.name} (${keyText(tool, isMac())})`}
      aria-pressed={activeTool.value === tool.kind}
      onClick={onPress}
    >
      <Icon name={tool.kind} />
    </button>
  );
}

function DeleteAll({ book, onPress }: Pick<Props, "book"> & { readonly onPress: () => void }): JSX.Element {
  const name = "Delete all drawings";
  const isEmpty = book.drawings.value.length === 0;
  return (
    <button type="button" class="tool" aria-label={name} title={name} disabled={isEmpty} onClick={onPress}>
      <Icon name="delete" />
    </button>
  );
}
