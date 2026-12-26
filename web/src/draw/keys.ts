/** The keys of the drawings. */

import type { KeyHandler } from "../keys.ts";
import { question } from "../state.ts";
import type { Commands } from "./commands.ts";
import { toolForKey } from "./tools.ts";

export function drawingKeys(commands: Commands): KeyHandler {
  return (event) => {
    if (question.peek() !== null) return false; // the keys belong to the dialog
    const tool = toolForKey(event);
    if (tool !== null) {
      if (!event.repeat) commands.toggleTool(tool.kind);
      return true;
    }
    if (isUndo(event)) {
      if (event.shiftKey) commands.redo();
      else commands.undo();
      return true;
    }
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
    if (event.key === "Escape") return commands.escape();
    return (event.key === "Delete" || event.key === "Backspace") && commands.removeSelected();
  };
}

/** By the letter, because it has another place on a German keyboard. */
const isUndo = ({ key, ctrlKey, metaKey, altKey }: KeyboardEvent): boolean =>
  key.toLowerCase() === "z" && (ctrlKey || metaKey) && !altKey;
