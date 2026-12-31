/** The page: the connection to the server, and the frame with everything in it. */

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/chart.css";
import "./styles/panel.css";
import { render } from "preact";
import { createFiveMinuteChart } from "./chart/five.ts";
import { createSideChart } from "./chart/side.ts";
import { listenToKeys } from "./keys.ts";
import { connectServer } from "./net/api.ts";
import { createSession } from "./net/session.ts";
import { attachOrders } from "./orders/attach.ts";
import { TradingPanel } from "./panel/panel.tsx";
import { TradeBar } from "./panel/trade_bar.tsx";
import { exposeToTests } from "./ui/exposed.ts";
import { followWindow } from "./ui/layout.ts";
import type { ShellParts } from "./ui/parts.ts";
import { Shell } from "./ui/shell.tsx";
import { followTitle } from "./ui/title.ts";
import { keepAwake } from "./ui/wake.ts";
import { followZone } from "./ui/zone.ts";

const parts: ShellParts = {
  createFiveMinuteChart,
  createSideChart,
  attachOrders,
  loadDrawings: () => import("./draw/attach.ts"),
  TradingPanel,
  TradeBar,
};

function socketUrl({ protocol, host }: Location): string {
  return `${protocol === "https:" ? "wss:" : "ws:"}//${host}/ws`;
}

const reload = (): void => location.reload();
const place = document.getElementById("page");
if (place === null) throw new Error("index.html has no place for the page");
connectServer(createSession({ url: socketUrl(location), build: __BUILD_ID__, reload }));
listenToKeys(window);
followWindow();
followTitle();
keepAwake();
followZone(reload);
exposeToTests();
render(<Shell parts={parts} />, place);
