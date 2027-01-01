# pachart: design

A light chart and order tool for ES, MES, NQ and MNQ, for one trader who trades five-minute price action.
Written 2026-12-26. The wire format has its own document, [protocol.md](protocol.md).

## 1. What it has to do

- A live five-minute chart that is smooth, fast to open and never loses the bar in progress, also not when the
  page is refreshed, the socket drops or the server restarts.
- MES by default; ES, MNQ and NQ one click away. Dark theme. Time axis in the viewer's local time;
  a page that is open while the computer moves to another time zone loads itself again.
- EMA20 always on. Yesterday's high, low, close, today's high, low, open and the bar count can be switched on and off. The
  EMA20 of the 15-minute and 1-hour chart is drawn on the five-minute chart too. No volume.
- Wide screen: left third with the 15-minute chart above the 1-hour chart, each with its EMA20 only; the
  five-minute chart and the trading panel beside it. Phone: the five-minute chart alone, until the trader opens
  the panel below it.
- A countdown to the end of the five-minute bar that cannot be overlooked.
- A trading panel built around the signal bar. Orders go to the paper account; the real account needs an
  explicit switch.
- The quarterly roll happens by itself, for the chart and the orders at the same moment.

Not wanted: volume studies, more indicators, alerts, a strategy that trades alone, cloud services, a login.

## 2. The parts

```text
 IB Gateway 4001 (real login)                          IB Gateway 4002 (paper login)
   client 8771: market data, cannot send orders          client 8772: paper desk
   client 8773: real desk, only after the switch
        |                                                      |
 +------+------------------- pachart, one asyncio process -----+-------------------------+
 |  ib/data.py ----> market/feed.py ----> server/hub.py ----> WebSocket ----> browsers   |
 |                     |    ^   |                 ^                                      |
 |                     v    |   +-> orders/engine.py (one per account) <-> ib/orders.py  |
 |               market.db  roll manager            |                                    |
 |                                             paper.db, real.db                         |
 +---------------------------------------------------------------------------------------+
```

| Folder | Holds | May import |
|---|---|---|
| `pachart/market/` | instruments, calendar, bars, series, roll, store, feed; no IBKR | none of the others |
| `pachart/orders/` | order model, price formulas, engine, ledger, risk; no IBKR | `market` |
| `pachart/ib/` | the only place that knows ib_async | `market`, `orders` (ports and models) |
| `pachart/sim/` | a simulated market and a simulated broker | `market`, `orders` |
| `pachart/accounts.py` | the two desks, and which of them is active | `market`, `orders` |
| `pachart/server/` | HTTP, WebSocket, protocol | `market`, `orders`, `accounts` |
| `pachart/app.py`, `cli.py` | wiring and start; with `lock.py` (one process, see 7) and `watchdog.py` (ends one that hangs) | everything |
| `web/` | the page (TypeScript, Vite) | |

The small modules beside the folders (`clock`, `config`, `errors`, `logs`, `supervision`) are for all of them.

Two ports separate the logic from IBKR: `market/ports.py` (`MarketSource`) and `orders/broker.py` (`Broker`).
Everything above a port runs against the simulator as well, which is how it is tested.

Rules for the whole code base: prices are whole ticks (`int`) everywhere inside; decimals exist only in `ib/`
and on the screen. Domain objects are frozen dataclasses, a change makes a new object. Times are epoch seconds
in UTC. Everything runs on one event loop; nothing blocks it for more than a few milliseconds, except a database
that another program has locked: for a tenth of a second, then it counts as a failure.

## 3. Market data

### 3.1 Streams

Per symbol, always open for every configured symbol, whatever the browsers look at:

| Stream | IBKR request | Character | Used for |
|---|---|---|---|
| fast | `reqMktData`, generic tick 233 | a sample every 250 ms, arrives about 0.2 s after the trade | the close, bid and ask |
| exact | `reqTickByTickData "Last"` | every trade, exchange second, 0.3 to 0.55 s later than the fast one (measured) | true highs, lows and opens |
| pieces | `reqRealTimeBars`, 5 s | about 1.1 s after their end | when the exact stream is missing: the range of a bar, its open and its close |

IBKR allows five tick-by-tick streams per login; the first five configured symbols get one. The others live
with fast and pieces.

`StreamRace` measures, second by second, which stream reports the first trade of a new exchange second first.
The leader moves the close of the candle. The exact stream leads when it is at most 50 ms behind, because it
carries every trade; it loses the lead when it falls more than 150 ms behind. The fast stream leads until twenty
seconds have been compared. The follower never moves the close, otherwise the candle would jump back to an older
price. It takes over when the leader has been silent for two seconds and it has a newer trade.

Whoever leads: an exact trade widens the range of its bar, and it sets the open when it is the first of its bar. The
close of an ended bar is settled once, by its last exact trade: as soon as the exact stream has got to a later bar, at
the latest when the bar becomes final.

A trade belongs to the bar of its exchange second (`lastTimestamp`, tick-by-tick time). RTVolume (tick 48) comes up
to 250 ms earlier but carries the gateway host's clock, which is 0.8 s off. Its price is used with our own arrival
time, except during the first second after a bar boundary, when it is ignored.

**The clock.** Those prices without a time and the end of a bar go by the clock, and the one of this computer can be
wrong: on 2026-12-27 it was two seconds behind for a while. No trade arrives before it has happened, and the quickest
ones need 0.2 s from their exchange second. So the trades of the last minute tell how wrong it is. `ExchangeClock` in
`market/exchange_clock.py` is the clock of this computer as long as that is at most 0.2 s behind or 0.5 s ahead, which
does no harm. It corrects an error of up to ten seconds, and needs 20 seconds with trades within five minutes to see it, or 30
when the clock seems to be ahead: in a thin market the quick trades may just be missing. After this computer has slept its clock
counts until the trades prove it wrong. `ib/data.py` tells `ExchangeClock` the time of every trade, and the whole program goes by
it, the countdown of the page as well.

A trade with a price or size of 0 is a halt marker and is dropped.

### 3.2 The end of a bar

Two moments, on purpose:

- **On screen** the new bar appears with its first trade, and the countdown restarts by the clock.
- **For trading** a bar is final when the first exact trade of a later bar has arrived, or 1.5 s after the boundary:
  then its last five-second piece is there too, which without an exact stream is the only one that knows the last
  trade and every high and low. Then `feed` reports it once. Armed orders, trailing stops and signal prices use only
  final bars.

A bar with a gap is not final before history has filled the gap. The same holds when neither a price nor a quote came in
the last three seconds of the bar: a quiet market looks like a broken line, so the next price or history decides. However
late that is, the bar is reported then, and a trailing stop makes up for it. An armed order looks at the clock itself: it does
not fire later than 10 s after the end of its bar. A gap that history has not filled 30 s after the prices are back stays one,
and its bar becomes final without a report. As long as the signal pad waits for such a bar, from three seconds after its end,
its prices are dimmed.

### 3.3 History has the last word

Six seconds after every boundary (symbols staggered by 0.5 s, the default one first) the bars since
`confirmed_until` are requested again, which is at least one session. IBKR's bars replace ours: that repairs
late corrections and every gap, whatever caused it. When the bar that has just ended is not in the answer yet, the question
is repeated half a minute later. The same request runs after a reconnect, after 1101 and
1102, and after a stream had to be opened again. An empty answer never replaces anything. The bar in progress keeps the
close the streams have told; after a gap it gets the one of history, until a stream has told a price again.

First start: 40 sessions in requests of at most ten days, the newest first and the default symbol first. IBKR has ten days at
hand and answers in a second; whatever is older takes it up to a minute. Later starts load the
database and fetch only what is missing, so a restarted server shows the chart before IBKR has answered.

`market.db` keeps five-minute bars per contract, the bar in progress included (written at most every 2 s), and
`confirmed_until` per contract. Older than 90 days is pruned at start.

### 3.4 Connection

`ib/link.py` owns one `IB` object and its states:

```text
DOWN -> CONNECTING -> READY <-> DEGRADED
```

- `CONNECTING` ends when the socket is open, the server version is at least 226, the account is of the right kind and the
  owner has read what it needs: open orders, finished orders, executions and positions for a desk.
- `DEGRADED`: 1100 or 2110. The socket lives, IBKR does not. No orders, prices are marked as old.
- Life is judged by traffic. Five silent seconds trigger `reqCurrentTime`; when four seconds later still
  nothing has arrived, the transport is aborted and the link starts again.
- Reconnect after 3 s, then every 5 s, always with the same client id. 326 (id in use) waits 15 s. An account that
  does not fit is looked at again every minute, and the page says what is wrong: only a person can put that right.
- Every await on ib_async has a time limit. `RaiseRequestErrors` is on. Each attempt gets a new `IB` object, whose own error
  handler is removed: after 1101 and 1102 it would ask for an account summary.
- After 1101 every stream is cancelled and requested again. After 1102 the streams go on by themselves; one that has not
  done so within half a minute, or a minute while one of IBKR's farms is down, is requested again. A refused stream (10189,
  10190, 10197) is cancelled before the next try after 60 s. When one stream of a contract tells trades and another stays
  silent, the silent one is requested again.

Regular outages (Stockholm time): 00:45 for one to two minutes, 06:25 to about 06:32, Sunday around 01:00. They
are repaired without a message: the status light tells them, and the prices on the page are marked as old.

### 3.5 Sessions and levels

`SessionCalendar` knows CME's equity sessions, holidays and halts by rule and prefers IBKR's `tradingHours` where
they speak. A session belongs to the trade date it closes on; a holiday halt belongs to the next one.

The switch **All hours / Regular hours** decides what is on the chart: all bars, or only 09:30 to 16:15 New York.
Candles, EMAs and levels follow it together. All hours is the default; the time outside the regular hours is shaded a little.

Levels come from the shown bars: "today" is the newest session with a bar, "yesterday" the session with bars
before it. High and low are extremes of the bars, close is the last bar's close, open the first bar's open. With
regular hours only, "today" does not exist before 09:30, so its levels are absent. Yesterday's close is therefore the
last trade, as the chart shows it, and not the settlement price in the daily bars of IBKR and TradingView. On 23
December 2026 the two were 12 points apart in MES.

### 3.6 Roll

Both the chart and the desks ask one object, the feed, for the active contract of a symbol.

- The next contract takes over on CME's roll date: the first trade date on or after the Monday of the week in which the
  current contract expires (`market/roll.py`). On that Monday the next ES contract had more volume than the old one in each of
  the last 18 quarters, and TradingView's continuous contracts change on the same day. The date is known years ahead, and the
  switch falls into the weekend: no bar is cut in two, no day order is alive, nobody can trade. It is seamless.
- On the chart the new contract's own bars begin with the last session before the switch, so yesterday's high, low and
  close are prices that were really traded in the contract on the chart. Bars before that are those of the old contract,
  shifted by the spread at that moment, so the chart has no gap and the EMAs run on. The record (`RollRecord`) with the spread is
  written once.
- The roll is carried out in the break before the first session of the new contract. While a desk holds a position or a working
  order in the old contract it waits for that symbol. The page says so and offers "Roll to ... now", which works as soon as the desk
  is flat. From two business days before the last trade date on, the old contract accepts only orders that reduce a position.
- Two weeks before the last trade date the page starts to show the date of the coming roll.
- Drawings are stored with the contract's month; the server tells the page by how much to shift them.

## 4. Orders

### 4.1 Model

A **group** is one entry with its exits, the smallest thing that can be opened and closed. It has **legs**:
`ENTRY`, `STOP`, `TARGET` and, for a close at market, `EXIT`. A position is the sum of the groups' open
quantities, computed only from our own executions and from what the trader says became of a trade or an order (4.4,
4.5). IBKR's position is shown as a warning when it differs; it is never the basis of an order, because several
programs share the paper account.

Every order carries `orderRef = pachart_<group>_<role>`. Orders without that prefix, or of another client id, are
never touched. `reqGlobalCancel` is never used.

### 4.2 How an entry is sent

- Always as a native bracket: parent (`transmit=False`), target (`transmit=False`), stop (`transmit=True`). An
  entry without a protective stop does not exist; the target is optional.
- Entry `DAY`, exits `GTC`.
- Every stop, entry or exit, is a stop-limit (`STP LMT`, `outsideRth=True`) whose limit lies `max_slippage` beyond the
  stop price: 5 points for ES and MES, 15 for NQ and MNQ, CME's own protection points. IBKR accepts a plain `STP` on
  these futures at night but, after three of its own documents and the reports of several users, does not trigger it
  outside regular hours. A stop-limit rests at the exchange and works at any hour, also while the gateway or IBKR is
  away. Engine and page only know the stop price; the adapter (`ib/order_wire.py`) adds the limit.
- Limit and market orders leave `outsideRth` alone (notice 2109).
- No `ocaGroup` of our own on children (10326); IBKR links the exits of a bracket itself. Exits that are placed later
  get one with `ocaType` 3, the type IBKR gives to a bracket: a target that is filled in part leaves a stop for the
  rest. The two entries of a pair get type 1, the first contract of one cancels the other.
- The group is written to the ledger before anything is sent.

| Action | Entry | Stop | Target |
|---|---|---|---|
| Signal stop, buy | high of the signal bar + 1 tick | swing low - 1 tick, or the bar's low - 1, or a fixed distance | R x risk |
| Signal stop, sell | low of the signal bar - 1 tick | mirrored | R x risk |
| Market | market | beyond the same leg or bar and beyond the running bar, but not within the noise | R x risk from the last price |
| Limit or stop at a price | that price | the same | R x risk |
| Breakout pair | stop above and stop below | the other entry's price | 1 x range |

The swing leg is the run of bars that close in the direction of the trade and end with the signal bar; a doji does
not end it.

Behind a signal bar the trader has chosen that bar, so the stop may be as near as the bar is small. The stop of every other
entry (at market, at a price, the new trade of a reversal at market) and the one of "Protect now" keep out of the noise:

- The running bar belongs to the structure. Within the range it has already traded a stop protects nothing.
- Half of the average range of the last 20 final bars, and 4 ticks at least, is as near as a stop may be. Nearer than that a
  normal bar hits it, and a market order that pays a tick or two more than the last price has its target where it got in.
- When the structure is nearer or on the wrong side of the entry, the fixed distance takes its place (`stop_ticks`: 20 for ES
  and MES, 80 for NQ and MNQ, or the trader's own), and that is not nearer either.
- "Ticks" is exactly the distance the trader asks for, a stop he moves stays where he puts it, and an added trade shares the
  stop of the position.

`exits_for` in `orders/setups.py` decides. The page shows the same before the click: with the prices of the signal pad it is
told how near a stop may be, and the farther stop of the two bars is the structure. `tests/exit_cases.json` holds both together.

**At close** (the keys of "This bar") arms the signal stop: when the bar is final the server computes the prices and sends
the order. Armed orders live on the server, survive a page refresh and are visible on every page. They are dropped at a server
restart, at the end of the session and when the link is down at that moment. An entry is dropped as well when the position is
not what it was. An armed way out (an exit or a reversal) goes on waiting when the position gets larger or smaller, and ends
only when it is flat or has turned round. Every fill is looked at, because a position can end and the next one begin within
half a second. **Now** (the keys of "Last bar") uses the last final bar and is refused when the prices on the button are no
longer the server's prices, and after an interruption until history has told the newest bars, because the last final bar is an
older one until then.

If the market is already beyond a stop entry, it is sent as long as the distance is at most `max_chase_ticks` (4 for ES
and MES, 16 for NQ and MNQ) and at least half of the way to its target is left; otherwise it is refused with a notice, because
it would risk more than it can win. The key on the page is off as long as that is so, and says why. A limit entry beyond the
market is filled at once, so it may not lie further beyond it than that either.

A breakout pair is allowed only when flat. The first fill cancels the other entry, and cancelling one side cancels both. When
IBKR has ended one side by itself, the other one waits two seconds for the news of its fill before it goes too. When one
entry is moved, the stop of the other goes along, and so do targets that lie one range behind their entry; what the trader has
moved himself stays. When the broker declines the new price of the entry, they come back with it.

### 4.3 With a position open

| Entry relative to the position | What happens |
|---|---|
| same direction | a new group; its exits start at the prices of the existing stop and target, held ones included |
| opposite stop, "exit" (default) | the stops move to that price; nothing new is opened |
| opposite stop, "reverse" | the stops move there and a new bracket waits at the same price; when the stop moves later, the whole bracket moves by the same distance, so that its risk stays; filled between two such prices it gets the exits that belong to the nearer one; it is cancelled when the position ends in any other way, or when the broker does not move one of its orders along |
| opposite market, "exit" | the same as Close |
| opposite market, "reverse" | close, wait until flat, then a new market bracket |
| opposite limit | it is the target of the trades that have none, also with "reverse"; the stop is sent anew with it, because the broker links the two only when they come together. Refused when all have one (drag it instead), when a trade has no stop, or while the market is closed |

The page knows these rules too, to say at once why a key is off; the desk has the last word. `tests/order_cases.json` holds
both together: it tells which orders the desk takes in some situations. `python -m tests.order_cases` writes it anew after a
rule has changed on purpose, and then the page's tests show what the page still has to learn.

**An added trade lives and dies with its position.** It is an entry that was given in the direction of an open position, and
the ledger remembers that. While it waits, everything that moves the stop of the position moves its stop too: break-even, the
trail, an exit or a reversal at a stop, and a drag when both had the same price. When that stop reaches its own entry, or when
the position ends in whatever way, the desk takes the add back with a note; contracts that were filled faster than that are
closed. A reversal turns round what has joined the position by then as well. Two entries that were given while flat are
independent of each other.

**No two trades against each other.** Their sum looks like a smaller position or like none. So the first fill of an entry
takes back every entry that waits on the other side of the same contract, with a note; only the one that reverses the position
stays. A reversal at market does that when it is pressed: an entry on the old side that is filled while the position is being
closed is closed as well, or the new trade could not be opened. Both sides of a bar may still wait as long as the position is
flat. When both are filled in the same moment all the same, the alert `opposed` tells it after 3 s until they are closed, the
page shows both sides instead of a position, and no third trade is taken.

Moving a stop further away than it was asks for confirmation on the page. Messages appear at the lower left of the
chart, where they cover neither the newest bar nor the orders beside it.

Legs with the same role and price are one line on the chart and one row in the panel; they are dragged and edited
together. The desk goes by the prices where they are meant to be: with the exit of an open trade goes every other one of the
position that is meant to be at its price, also one that the page shows apart or not at all for a moment, because its entry
has just been filled, a new one is to replace it or its last change is still on its way. A market order that is on its way
belongs to the position; the target of an add that waits for its price is a line of its own. A target that is taken away goes
in the same way, but not a stop: nothing loses its stop unseen. The exits of an entry that ended without a fill are not shown
any more: IBKR ends them by itself, but may tell that late or never.

### 4.4 Changing, closing

The engine keeps for every leg what the user *wants* and what the broker has *confirmed*, and works towards the
wish. A reconciler (`orders/plan.py`) looks at a group after every event and returns the next steps:

- one change in flight per order; a newer wish replaces a wish that has not been sent;
- an order is changed only after the exchange has taken it. While it is `pending`, which means that the broker has it and
  the exchange does not (at the weekend for hours), it can be cancelled and nothing else;
- a refused change puts the wish back to the confirmed terms and tells the user; one that got lost is sent once more, and
  after an outage without counting that;
- an order that ends remembers where it was to go, and what takes its place goes there: the new stop, or the market order of
  "Fill now" with its exits. Only a price that the broker has refused with the order does not count;
- until a lost stop is replaced it counts as if it were still there: a drag of the line, break-even and the trail move it, an
  add shares it, and no reversal is placed behind it. The target that went with it counts in the same way;
- no answer within 10 s: the desk reads all lists of the broker again, later once a minute;
- while a trade is open the desk reads them every five minutes in any case: when the end of a stop was not told, no answer is
  overdue, and the page would show a stop that does not exist.

**Close** turns the target into a marketable limit (`max_slippage` through the market). IBKR cancels the stop
with the fill, so a close can never open a new position. Without a target, or when IBKR has not confirmed the new
price of the target within 3 s, the exits are cancelled first, and when IBKR has confirmed that, a market order for
exactly the open quantity goes out. **Close part** first reduces the exits, waits for the confirmation, then sells the
difference. That takes up to a few seconds, and what stays open can meanwhile be closed, protected and reversed like any
position. Nothing is added to it, and the orders of a trade that is getting smaller cannot be moved or cancelled. The page
knows both: `isClosing` is a trade that goes as a whole, `isShrinking` one of which a part goes.

**At market is not always at once.** IBKR does not let two orders of one account meet. One that would trade is held a tick
before our limit order on the other side, and when that has the best price, even a market order waits there until ours is
filled or taken back. So a market order that closes and gets nothing for 2 s is withdrawn and sent again, the next one after
4 s, then 8 s and so on, as long as prices come. A target that was moved through the market goes a tick further after the same
pauses. An entry at market is taken back after 2 s: late it would be another trade. The same rules help in a panic: CME fills
a market order only as far as its protection points reach and lets the rest wait at their edge.

**A stop never makes way while the market is closed.** The exchange takes neither the cancel nor the new order then. The stop
would end at the open, and only a program that runs in that moment could bring it back. So the target of an open trade is
neither given nor taken away before the market opens: IBKR ends the stop with it. A wish from before that an outage or a
restart has held up waits for the open, too.

**Out means out.** Close, the opposite market order and Flatten end everything that is the position now or in a moment: what
is held, what the broker calls filled although its execution is still missing, a market entry on its way, which nobody can
stop, and what an entry still gets that is just being taken back. The last word of the trader counts: a market order that
waits for its turn (a reversal, "Fill now") is not sent any more after one of them, nor when he cancels the entry whose place
it was to take. The entry of a reversal that waits at the stop is cancelled, and what it gets faster than that is closed; so it
is whenever the position ends by anything else than its stop. At a partial close that is about the part that was to stay.
**Flatten** also takes back every entry of the symbol that waits or is armed.

**Closed somewhere else.** The trader can close a trade in TWS or in IBKR's app, because that is faster or because this program
is down. Others trade in the same account, so its position is never by itself a reason to send, change or cancel an order. But
what the account does not hold in the direction of our position the desk leaves alone, first a trade that has no exit any more
because its orders were called off over there, then the oldest: it is not closed before the break, nor when its stop is overdue
or a trailing stop has been reached, no stop that is gone is placed again, and what waits for the close of the bar is dropped.
Each of these would open a position the other way, often while nobody looks. When the reversal of such a trade is filled, the two
make zero here: the account then tells which side is missing. The account tells its new position a moment before
or after a fill of ours, and in between nobody can say what is missing: so what was missing before that fill, or before the
first of several in a row, counts as missing for 5 s more, and what the first reading of a connection lacks was missing before
all of them. As long as no fill is known, what was missing two seconds ago keeps the desk from acting: after an entry the account
seems to hold for a moment what is gone. What we have just got does not count as missing at the end of a
bar, where a way out would be lost for good. When the difference has lasted for 5 s the page says it in red, with the orders
that still work, and asks; one that began while an order of ours was being filled, perhaps in many parts, has to last for 5 s
after the last of them. **"It was closed elsewhere"** is the word of the trader, with the number the page has shown and the
price: the desk books an exit that was no order of ours, before anything that other trades have done since the account began to
lack the contracts, so that those keep their average and result. What follows is as after every other exit: the orders of a flat
trade are cancelled, those of a smaller one get smaller, and an add or a reversal that waits for the position goes with it. No
limit, block or closed market stands against it, because nothing is bought or sold. It is refused when the number is another one
by now, and while an order of the trade is in doubt or a close is on its way, because that may be the reason of it all. An
execution of ours from before the word that turns up later takes its place; while contracts are missing, IBKR is asked for it
every minute. "Close" remains what it is, whatever the account holds, and so do other exits that the trader wishes. Only what the
account loses while such a wish is still on its way, because IBKR refuses it or is away without a word, is left out of it:
whoever has taken the phone instead wants neither a second close nor a new stop.

**Break-even** moves the stops to the average entry price, one tick on the winning side. **Trail**: off, bar (one
tick behind every final bar), swing (`trail_swing_ticks` behind the newest confirmed higher low, also while a newer one waits for its confirmation, 3 for ES and MES, 10
for NQ and MNQ, once a bar has closed beyond the high between). A trailing stop only ever tightens.

**A way out that is reached already happens at market.** When a bar is final, the market can be at or beyond the price at which
an armed exit, an armed reversal or a trailing stop belongs; that is so after one bar in forty, and mostly after those that
close near their end. The stop would be filled in the same moment, so the desk closes the position as Close does and says so,
however far the market has gone. The reversal gets its new entry at market as well, unless the market is more than
`max_chase_ticks` beyond the price or no new trade is allowed: then the trader is out and hears why there is no reversal. At a
final bar the armed ways out come first, then the trail, then new trades. A stop that the trader drags, types or presses
beyond the market is still refused, because that is a slip of the hand.

### 4.5 What counts as true

- A fill counts when its execution arrives, once per `execId`; a correction (same id up to the last dot) replaces
  the earlier one. The position update arrives before the execution, so it books nothing; it only tells what the desk leaves
  alone and when it has to ask (4.4, closed somewhere else).
- An order is over when its executions fill it, when IBKR reports a final status, or on 202. All other error codes
  leave it alive until the next reading of the open orders says otherwise.
- After a reconnect: read open orders, executions and completed orders, match them by `orderRef` and permanent id,
  adopt what is found. An order that had been acknowledged and is nowhere now is `UNKNOWN`: the group shows a warning,
  blocks nothing but itself, and the user settles it ("It was filled" with the price, or "It is gone"). An order that was never
  acknowledged and is not listed 10 s later is cancelled by its number and never sent again.
- An entry is good for its day only, and IBKR repeats the executions of a week. So an entry that is nowhere after its day, like
  its exits, has ended without a fill, and nobody is asked, as long as the account holds what the other trades make. That is
  decided three minutes after the connection was made: the first lists after a restart of the gateway can lack something.
- "It was filled" is about the contracts that the broker has called filled, when their executions are what is missing; only
  without such a word from the broker it is about all that has not been booked yet, and the warning names the part that has.
  If the broker lists the order as open later, with fewer contracts, the word of the trader is taken back.
- As long as that is not settled, Close, exit and reverse are refused with this reason: the order may have closed the trade
  already, and one more would open the opposite position. Flatten closes the other trades and names the one it leaves. An
  entry can always be taken back, and the desk does so by itself when it is the stop of the entry that nobody knows.
- An open quantity without a working stop for more than 3 s raises an alarm on the page with "Protect now", as far as the
  account holds it. That is refused while a new stop is on its way: with another one in its place the trade would be without a stop for longer.
  It is also refused while the broker does not close the half of a trade and the part that stays has its stop.
- A stop that ends although nobody has asked for that is placed again as soon as the lists of the broker confirm its
  end, where it was meant to be: at its last price, or at the one it was just moving to. The account must hold the trade
  for that: whoever closes it elsewhere cancels its orders there too. This happens once: when the
  new one goes too, the trader has to act. A fill, a new connection or a target that he takes away allows it once
  more. IBKR ends the stop with such a target; a new one takes its place without a question to the broker, at the
  price at which the stop was meant to be by then.
- When the market reaches the price of a stop that is just being replaced, the desk closes the trade at market. After a jump
  the new stop would lie behind the market with its limit.
- A stop is **overdue** when the last price has been beyond it for 3 s without a fill: the market jumped over the
  limit, or the order did not work. When a protective stop is overdue the desk closes the group by itself, as if Close
  had been pressed, and raises an alarm. An entry that is overdue is cancelled with a note; it is never chased. What it has
  got until then stays open, and the time beyond the entry does not count for its stop.
- By IBKR's own words the exits begin to work only when their entry is filled completely. So an entry that is filled in
  part, also one of a pair, has 3 s for its rest; then the desk cancels the rest with a note, and the stop works for what
  was filled.

### 4.6 Limits

New entries, never closing orders, are refused when: the link is not ready, the market is closed, the prices are
older than 10 s, the contract is not the active one, the account of the request is not the active one, the
request is older than 5 s, `max_contracts` would be exceeded, the number of losing
round trips or the loss of the day has reached its limit (`allow_override` lets paper go on), or an entry of the same
symbol and side was accepted less than 0.4 s before (double click).

`max_contracts` counts the contracts of all symbols together: what is open, what the broker calls filled although its execution
is still missing, and what waits. Of every symbol the larger side counts, because a buy and a sell that wait never add up.
An entry and the market order that takes its place ("Fill now") are the same contracts and count once.

A fill is often told a moment before its execution arrives, and only the execution changes the position. Until then no new trade
is taken in that symbol, and none at all when the fill ends a trade, because its result counts for the limits of the day.

At a limit of the day the desk also takes back what waits, in every symbol and with one note: entries, armed signals, reversals
and market orders that wait for a close. Otherwise it could still be filled or be dragged to the market. What has begun to fill
keeps its contracts and its exits, and an armed reversal still ends its position. With "Trade on today" everything stays.

**End of session**: `minutes_before_close` before the daily break the desk closes its position and cancels its
entries. The page warns `warn_minutes` ahead and has "Keep position" for that break. What could not be closed in time is
told until trading begins again, and a close that has begun goes on then. What the account does not hold is not closed; it keeps
its stop, and the page says why.

### 4.7 Accounts

`config/paper.json` and `config/real.json`. The server starts on paper, always. Switching to the real account takes
a dialog and a button that must be held for a second; the page then has a red frame. The account is a state of the
server, so all pages show the same one, and every order names the account it was meant for. The desk of the other
account keeps managing its open trades, and a chip says so when it has any. The real desk connects only when it is
switched on, or at start when its ledger has an open trade.

The paper link accepts only an account that starts with "D", the real link and the data link only one that does
not. Account numbers appear in no message, log line or page.

## 5. The page

### 5.1 Speed

- One WebSocket. The page names its symbol and gets a full snapshot. In the loop turn in which that is built the server begins
  to collect the changes for this page, so nothing can fall between snapshot and stream. A refresh therefore shows the bar in
  progress with its full open, high and low.
- The page derives everything from the five-minute bars: 15-minute and 1-hour bars, EMAs, levels. A symbol switch or a
  reconnect is one message.
- Server side: the first change is sent at once, further ones at most every 25 ms, only the newest state, one queue per
  client. A slow phone never holds up the others.
- Page side: `web/src/chart/feed.ts` writes the newest bar once per animation frame, before the library paints. The close glides to a new
  price over about 80 ms, which makes four samples per second look continuous. Labels, orders and P&L always use the
  exact price.
- 2,500 five-minute bars are on the chart; older ones are added from memory when the user scrolls there.

### 5.2 Look

Black. Candles green and red, muted. Colour carries meaning, one family per kind of thing:

| Family | Things | Style |
|---|---|---|
| cyan to blue | EMA20 5m `#6BE4FF` solid 2 px, 15m `#4C9BFF` solid 1 px, 1h `#8390FF` dashed 1 px | same colour for the EMA of the side chart of that timeframe |
| violet `#B388FF` | yesterday | high and low solid, close dashed |
| amber `#FFB74D` | today | high and low solid, open dotted |
| light grey `#A7AEB8` | bar count | the number of every second bar of the regular hours below its low, bar 1 at the open; of thin bars only one per half hour, then one per hour, then one per two hours. Every day on the chart has them, at every zoom |
| order roles | entry blue `#5B9DFF`, stop red `#FF6B66`, target green `#3ED598` | full line, label at the axis |

The EMA20 of 15 minutes and of 1 hour has one point per bar of its own chart, at the last five-minute bar in it, and straight lines
between them, so it is as smooth as on the side chart. The point of the running long bar goes along with the newest bar and has the value of
now: the line since the last complete long bar still moves, and it has a bend while the next one is young. Between two points of the past the
line is only drawn and can lie beside what it showed at that bar then: on 2,500 bars of MES by 0.5 points on average for 15 minutes and by
1.3 for 1 hour, by 11 at most.

Levels are thin rays that start at the bar that made them. They carry no permanent label, because six tags at the right
edge would cover the newest candles; name and price appear while the crosshair is on the line. The switches in the header
have the colours of the lines, so they are the legend too.

The bar count has its switch at the end of the legend in the chart, on the phone on the sheet. The header has no room for
it: its right end belongs to the warnings. Unlike the levels it has no line whose colour would tell whether it is on, so the
legend says "Bar count off" in words, and the sheet has two keys, On and Off. A single key looks like an offer to show the
numbers, and who takes it switches them off.

### 5.3 Layout

- 1024 px and more: left third 15m over 1h, middle the five-minute chart, right the panel (304 px).
- 768 to 1023 px: five-minute chart and panel.
- Below 768 px, and on every touch screen whose short side is below 500 px: the five-minute chart alone, with symbol, price,
  countdown and status in one slim line above it. A phone held sideways is a phone too. Side charts and drawing tools are not
  even created. A tap on the line opens a sheet with the symbols and the switches of the header.
- A phone that may trade has a second line, below the chart: account, position with its result, and the key that opens the panel
  between this line and the chart. While the panel is closed the line also tells the most important thing in it: that the orders
  have been without a connection for three seconds, else the worst warning, else an entry that is armed for the close of the bar,
  else a trade in another symbol. It says that there is no position only when nothing speaks against it. Held sideways the phone
  has the second line beside the first one and the panel beside the chart.

### 5.4 Countdown

Large digits at the top of the panel with five blocks below them, one per minute, of which the running one drains; the digits
also stand below the price label on the axis, and in the line above the charts on a phone and where there is no panel. Amber
from 30 s, red from 10 s. It follows the server's clock (offset from ping round trips), not the device's. When the market is closed it shows
when the market opens.

### 5.5 Drawing tools

`lightweight-charts-drawing` 0.12.2, pinned, loaded after the first paint, behind one adapter (`web/src/draw/`). Trend line,
ray, horizontal line and ray, channel, fib (0, 0.5, 1, 1.5, 2), long and short position, date and price range, arrow, rectangle,
text. Shift snaps to open, high, low, close. Saved on the server per index family (ES with MES, NQ with MNQ).
Orders are never drawings: they have their own layer. A press on an order never reaches the drawings below it, and with a tool in
the hand no press reaches the orders.

### 5.6 Panel

From top to bottom: countdown; the **signal pad**, two rows (buy above, sell below) by two columns ("Last bar": a stop entry one
tick beyond the bar that has just ended; "This bar": the same for the running bar, sent when it closes), every key with its entry
price and the risk in dollars (from the quote when the market has passed the entry already) and the bar itself between them; one
line that says why a key is off; quantity, stop mode, target; market keys; orders at a price and, without a position, the
breakout pair; the position card; working orders; what is left in the old contract before a roll; at the foot warnings, what is
open in another symbol, and the day. The account is chosen in the header. When the account in the background has open trades, a mark beside the key says what
is open in it, after its worst warning if there is one; it is red when a trade there may have lost its stop.

Hovering a key shows its entry, stop and target on the chart before anything is sent. No keyboard shortcut sends an order.
Escape ends a drag, else it lets go of a drawing, else it takes the prices that are being chosen off the chart.

The browser remembers the stop mode and the target the trader likes, for every symbol. A distance in ticks that he types counts for the
index on the chart alone: 40 in MNQ changes NQ too, but not ES and MES. The number of contracts counts for the account it was
chosen on: what was tried on paper is not the size of the first trade with real money.

What can be clicked does not move by itself: pad and ticket have fixed heights, everything that comes and goes is below them. A key
that has just appeared, moved or changed its meaning ignores the pointer for 300 ms, and so does a second press within 500 ms.

### 5.7 Trading on a phone

The panel is the one of the desk with keys for a thumb, and all its guards against a wrong press count there too. A phone is
carried around, scrolled and handed on, so some things are different:

- The panel is closed after every load. The key that opens it sends nothing, and no key of an order lies where it was tapped.
- While the panel is closed the orders on the chart can only be read: they have no keys, and a finger on them moves the chart.
- The chips of the orders lie at the left edge, where they do not cover the newest candles. As on every touch screen an order
  is pulled by its chip, never by its line.
- One tap sends, as on the desk. A finger that scrolls the panel sends nothing, wherever it began, and neither does a tap within
  300 ms after the phone was turned: every key has moved.
- Messages lie above the chart, over the symbol and the price. There they cover neither the countdown nor the keys of the orders.
- The panel has a fixed height, so the chart above it does not change its size while messages come and go. The line of the day
  stands at the end of what scrolls.

## 6. Who may do what

The page is served to the local network for viewing. Trading is offered only to addresses in `server.trading_clients`,
by default this computer. Others get no account data and no panel; the page tells which address to add to the configuration.
An address is no password: whoever holds a phone that is listed can trade, after the switch with real money too.
Every request must have a `Host` that is an address, `localhost` or on the list, and every WebSocket an `Origin` that matches it, so
no other web site can use the browser to send orders. A local name such as `my-mac.local` is only enough to look: any device in the
network can take one and point it at the trader's computer. No CORS headers. A strict content security policy.

## 7. Operation

`python -m pachart run` starts the server, `run --sim` the same with a simulated market and broker (separate database, port 8778, "Simulation"
in the header of the page), `check-config` reads the configuration. One process per data directory and client id, guarded by lock files. Logs rotate under
`~/Library/Logs/pachart` without account numbers. `launchd/` holds a sample job; the user installs it.

## 8. Decisions and what was rejected

| Decision | Instead of | Because |
|---|---|---|
| Python with ib_async, one process | Node or Go in front of Python | the calendar, roll and order logic need one owner; the data rate is small |
| aiohttp for HTTP and WebSocket | FastAPI and uvicorn | one loop, one process, no reload children, fewer parts |
| bars built from two streams | `keepUpToDate` history | that updates every 4 to 6 s |
| CME's roll date | `ContFuture`, or comparing volumes | IBKR does not say when it switches `ContFuture`, and it cannot be traded; volumes decide a day late and need a second history |
| true UTC times and an own time scale behaviour | shifted timestamps | shifted times collide when the clock goes back |
| native brackets | exits placed after the fill | no moment without a stop |
| stop-limit orders and a watch over them | plain `STP` | a plain stop sleeps outside regular hours; a stop-limit can be jumped over, so the desk watches it |
| wishes and a reconciler | step-by-step callbacks | the same code handles drags, refusals, late fills and reconnects |
| one point per long bar for the EMA of 15 minutes and 1 hour on the five-minute chart | the value of the moment at every five-minute bar | that one was a saw: within a long bar it follows each close by 2/21, and with each new long bar it makes a whole step at once |
| Preact for the panel, plain code for the charts | one framework for both | the charts must not wait for a render |
