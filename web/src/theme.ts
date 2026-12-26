/** The colours of styles/tokens.css for everything that is drawn on a canvas. A test compares the two files. */
export const theme = {
  ground: "#000000",
  key: "#191d23",
  edge: "#22272e",
  ink: "#e9ebee",
  inkSoft: "#a7aeb8",
  inkFaint: "#737b87",
  up: "#37a86b",
  down: "#e0524d",
  ema5m: "#6be4ff",
  ema15m: "#4c9bff",
  ema1h: "#8390ff",
  yesterday: "#b388ff",
  today: "#ffb74d",
  entry: "#5b9dff",
  stop: "#ff6b66",
  target: "#3ed598",
  warn: "#ffb020",
  alarm: "#ff4d47",
  drawLemon: "#f0eb7a",
  drawLime: "#9fce3a",
  drawOrchid: "#d96fe0",
  drawPink: "#ffb3d1",
} as const;

/** The digits of these fonts are equally wide, so numbers do not jump while they change. */
export const FIGURES =
  '"DIN Alternate", Bahnschrift, "Roboto Condensed", "sans-serif-condensed", "Arial Narrow", sans-serif';
