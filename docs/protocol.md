# Protocol between server and page

The shapes of all messages are in [`web/src/protocol.ts`](../web/src/protocol.ts). `pachart/server/protocol.py` is the
other end of that file; a test compares the two. This document says when a message is sent and what the
receiver has to do. All messages are JSON objects with a field `t`. Prices are whole ticks. A moment inside a text for people is
written as epoch seconds in braces, for example `{1798135800}`; the page puts the time of day there as it is where the trader sits,
with the day of the week when it is more than 24 hours ahead.

## 1. Transport

`GET /ws` on the same host and port as the page. Only text frames. The server offers `permessage-deflate`.

| Path | Method | Purpose |
|---|---|---|
| `/` | GET | the page |
| `/assets/...` | GET | its files, named by content, cached for a year |
| `/ws` | GET | the WebSocket |
| `/api/drawings/{family}` | GET, PUT | drawings of ES (with MES) or NQ (with MNQ), only for clients that may trade |
| `/health` | GET | state of the parts as JSON, without account data |
| `/api/sim` | POST | only in a simulation (`--sim`): makes the market or the gateway do something |

A request is refused with 403 when its `Host` is not an address, `localhost` or listed in `server.allowed_hosts`, and a
WebSocket or a PUT or POST also when its `Origin` does not match the `Host`. A client that may only look can use any local name
(`.local`, `.lan`, or without a dot) as well.

## 2. Opening

1. The page connects. The server answers with `hello`.
2. When `version` or `build` is not the page's own, the page reloads itself (once; if that does not help it says so).
3. The page sends `watch` with the symbol it wants and the exit rule for it.
4. The server sends `status`, then `snap`, then, to a page that may trade, `trade`. While the first bars are still being loaded the `snap` comes
   later, and `trade` does not wait for it.

The snapshot and the registration for live messages happen in one step on the server: the first `live` after a `snap` continues
exactly where the snapshot ended.

## 3. Live data

- `seq` counts the `snap` and `live` messages of one connection. When the page sees a gap, or a `live` of a symbol it does not
  show, it ignores the message; on a gap it also sends `watch` with `fresh: true`.
- `bars` holds complete bars. The page replaces the bar with the same start time or inserts it. More than one bar comes at a
  change of bar and when history corrected something.
- A roll, its announcement, a new trade date, a long outage or many corrected bars are not described as a difference: the server sends a
  new `snap`. When the first day of the chart moves on nothing is said: a page that is open shows the older bars until its next `snap`.
- `signal` is present when the prices of the signal pad changed, `null` when there are no bars. From its stops and from `nearest` the page
  also works out the stop of an order at market or at a price (design, 4.2).
- The first change after a pause is sent at once, further ones are gathered for 25 ms. Only the newest state is sent.
- A client that is slow gets fewer messages, each with everything that has changed since the one before. When it takes nothing at all
  for 2 s it gets a new `snap`, and after 20 s its connection is cut.

`status` is sent when it changes and at least every 5 s, so silence means that the connection is dead.

The page sends `ping` right after `hello` and then every 5 s; `pong` returns its value and the server's time. The clock offset is the
one of the ping with the shortest round trip of the last ten. When nothing at all arrives for 12 s the page gives the
connection up and makes a new one at once. When a connection ends or cannot be made, the page tries again after 0.25 s, then 0.5, 1, 2, and
every 3 s from then on. A device that comes back online, or a page that becomes visible, waits for neither: without a sign of life in the last
6 s it connects anew. The old chart stays on the screen, marked as old.

## 4. Trading

Only pages whose address is in `server.trading_clients` get `trade` and `note`, and only their `cmd`, `account` and `roll` messages are
accepted; the answer to all others is an `ack` with `not_allowed`. For them `signal` is always `null`.

- `trade` is always the complete state of the active account. It is sent on every change, at most every 50 ms. Its `limits` are those the server
  checks every entry against, so the page can switch off a key beforehand and say why. What differs with the index is in `limits.symbols`, by
  symbol: how far the market may be beyond an entry, and the exit rule the panel starts with.
- The `status` of an order is `sending` (no answer yet), `pending` (the broker has it, the exchange has not taken it yet, which can last a
  whole weekend), `held` (an exit that waits for its entry), `working`, `changing`, `cancelling` or `unknown` (nobody knows what became of
  it, the trader has to say so with `settle`). A `pending` order can be cancelled; a new price for it waits until the exchange has it.
- An alert of the kind `stranger` stands for living orders that carry our name although the ledger does not know them, all those of one trade
  together. The desk never touches them by itself. `cancel` with the `orderIds` of the alert ends all of them: an entry that waits takes its
  exits with it. The list is empty while they are being cancelled already.
- An alert of the kind `mismatch` says that the account holds something else than our trades make. Its `missing` is there when the account has
  held fewer contracts in the direction of our position for 5 s, also after the last fill of ours: which contract, and how many. The orders
  that still work would then open a new position. It is `null` when the account holds more, and while an order of these trades is in doubt.
  When the reversal of a trade that was closed there has been filled, `positions` has no entry for the contract, because the two make zero.
- `closedElsewhere` is the answer to that, the word of the trader that these contracts were closed in TWS or in IBKR's app: contract and number
  as in `missing`, and the price. The desk books them as an exit, first of a trade whose orders were called off, then of the oldest one, and
  then does what it does after every exit: the orders of a flat trade are cancelled, those of a smaller one get smaller. No limit and no closed
  market stands against it. It is refused when the account lacks another number by now or lacks this one for less than 5 s, while the end of an
  order of this trade is not known or the trade is being closed, and for a price that is more than a fifth away from the last one.
- Every `cmd` is answered with one `ack`. `ok: true` means that the engine accepted it and has sent the orders, not that the broker did; what
  comes later shows up in `trade` and as a `note`. The `trade` that shows what the command itself has changed comes before the `ack`.
- The page never sends a command twice by itself. When the connection breaks before the `ack`, the page says that the outcome is unknown and the
  next `trade` shows what is true. The server remembers the last 500 command ids and answers a repeated one with its first `ack`.
- `cmd.account` must be the active account.
- `cmd`, `account` and `roll` carry the moment of the press (`atMs`) and are refused when it was more than 5 s ago: a line that is about to
  break can hold a message back while the trader goes on.
- `account` switches all pages. The server answers with `ack` and sends every page a new `trade`.

Codes of a refused command (`ack.code`):

| Code | Meaning |
|---|---|
| `bad_request` | malformed, unknown symbol, price or quantity out of range |
| `not_allowed` | this address may not trade |
| `wrong_account` | another account is active now |
| `too_old` | the command was on its way for more than 5 s, or the clock of the page is ahead by as much |
| `not_ready` | no connection to the gateway, old prices, bars that lack prices after an interruption, or a ledger that cannot be written |
| `market_closed` | also for a target of an open trade that is given or taken away: its stop would go with it |
| `stale_price` | the bar behind the button has changed |
| `stale_position` | the position, or what the account lacks of it, is not what the page showed |
| `wrong_contract` | the contract has rolled |
| `limit` | contracts, losing trades, daily loss, or the number of orders IBKR takes on one side of a contract |
| `duplicate` | the same entry again within a moment |
| `not_found` | the order or group is no longer there |
| `not_possible` | does not fit the state, for example a target below the market when long; `text` says why |

## 5. Drawings

`GET ?month=202703` names the delivery month of the contract on the chart and returns `{"version": 1, "month": "202703", "shift": 0,
"drawings": [...]}`, with an empty list when nothing is stored. ES and MES can show two months at the same time: one has rolled, the other waits
for an open trade. When no chart shows the month that was asked for, `month` in the answer is the one of ES or NQ. `shift` is the number of
ticks the page has to add to every price, because the drawings were saved under another contract. It is `null` when the server cannot tell; just
after its start it may know a moment later, so a page that gets drawings keeps asking for a minute and a half. As soon as it knows, it saves
them shifted; when it never learns the shift, they stay at their old prices, and the page says so. `PUT` takes `{"version": 1, "month":
"202703", "drawings": [...]}` and replaces the document. It is refused with 409 when no chart shows `month`, and with 413 above 512 KiB. Both
answer 503 as long as the active contract is not known, for a moment after the first start. To the server the drawings are opaque; prices in
them are decimal prices, not ticks, because they belong to the drawing library.
