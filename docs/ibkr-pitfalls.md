# IBKR pitfalls and what pachart does about them

Everything that has gone wrong with IBKR in the older tools on this computer, what was measured on the two gateways, and what other users of the API
report. The last column names the place in the code (below `pachart/`, if nothing else is said); the tests next to it show the case.

## Connection

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| C1 | The gateway throws out every client once a day (00:45 Stockholm) and is gone for one to two minutes. Tools that wait longer after every failed try stay dark for minutes after it is back. | Tries again after 3 s, then every 5 s, for ever. | `ib/link.py` `_AFTER_LOSS`, `_AFTER_FAILURE` |
| C2 | The gateway sits behind an ssh tunnel. A dead tunnel keeps the socket open for minutes, a connect to the port says nothing. | Judges by traffic: after five silent seconds it asks for the time, four seconds later it cuts the connection and starts again. | `ib/link.py` `_watch` |
| C3 | Error 1100: the gateway lives, IBKR does not. The socket looks healthy while nothing works. The message itself comes up to two minutes late. | A state of its own (`degraded`) in which nothing is sent. The age of the prices counts, not the message. | `ib/link.py` `_on_news`, `orders/gate.py` |
| C4 | 1102 promises "data maintained", but the ticks in between are lost; 1101 does not bring the streams back at all. | Fetches the bars again after both, and opens streams again that stay silent. | `ib/data.py` `on_streams`, `ib/streams.py` |
| C5 | Another client id after error 326 orphans the orders of the old one. | Fixed ids, one process per id (lock files), waits and tries the same id again. | `ib/link.py` `_AFTER_CLIENT_ID_IN_USE`, `lock.py` |
| C6 | One request without a time limit hung a program for hours. | Every request has a limit. | `ib/link.py` `bounded` |
| C7 | Handlers added again after a reconnect run twice, and every fill counts twice. | A new `IB` object with one set of handlers per connection; fills count once per execution id. | `ib/connection.py` `listen`, `ib/executions.py` |
| C8 | The start-up of ib_async logs requests that failed and calls the connection good; an empty list of positions then reads as "flat". | Asks itself, and start-up errors are errors; the link is ready only after orders and fills have been read. | `ib/link.py` `_open`, `ib/order_reading.py` |
| C9 | Texts after a gateway restart ("paper trading disclaimer must be accepted", "client id already in use") point the wrong way. | Not ready yet, tries again. | `ib/link.py` `_refused`, `ib/codes.py` `GATEWAY_STARTING` |
| C10 | Client id 0 takes over manual orders. | 0 is refused by the configuration. | `config.py`, `ib/orders.py` |
| C11 | The request for finished orders hangs on a busy gateway and holds up the whole start. | Has a limit of its own; the desk goes on with open orders, executions and positions, and takes the list when it comes after all. | `ib/order_reading.py` `_LIST_LIMIT` |

## Prices

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| P1 | `reqMktData` is a sample every 250 ms and misses highs and lows; `keepUpToDate` moves every four to six seconds; tick-by-tick is exact but arrives half a second later. | Uses the fast stream for the close and the exact one for high, low and open; measures which one leads. | `market/race.py` |
| P2 | Two streams of the same trades make the candle jump back and forth. | Only the leading stream moves the close. | `market/race.py` `StreamRace` |
| P3 | A trading halt arrives as a trade at price 0. | Drops prices and sizes that are not positive. | `ib/ticks.py` |
| P4 | The first tick after subscribing is an old trade, sometimes hours old. | A trade belongs to the bar of its exchange time; an old one moves nothing. | `ib/ticks.py` `OLDEST_TRADE`, `market/series.py` `with_print` |
| P5 | The time in RTVolume is the clock of the gateway computer, almost a second off. | Bars are cut by the exchange's second. | `ib/ticks.py` |
| P6 | Five tick-by-tick streams per login; the sixth is refused, and the library keeps the dead one so that asking again does nothing. | Never more than five; cancels before it asks again. A symbol without one takes the range, the open and the close of its bars from IBKR's five-second bars. | `ib/streams.py` `MAX_EXACT`, `market/series.py` `with_piece` |
| P7 | IBKR corrects bars after they have closed, and sometimes serves them late. | Asks for the last bars again six seconds after every boundary; IBKR's version wins. | `market/refresh.py`, `market/series.py` `with_history` |
| P8 | An empty history answer can mean "too many requests", "timed out" or "nothing traded". | Never replaces anything by nothing. | `ib/history.py`, `ib/codes.py` `is_no_data`, `is_pacing` |
| P9 | A bar was taken as finished while it was running, and a stop order used its price. | A bar is final when a trade of a later bar has arrived or 1.5 s have passed; only final bars make orders. | `market/live.py` `FINAL_DELAY` |
| P10 | `outsideRth` for history, session times and time zones cost hours; the computer's own date is not the trade date. | A session calendar in New York time with holidays, checked against IBKR's hours. | `market/calendar.py` |
| P11 | An expired contract delivers silence instead of an error. | Leaves it before it expires, and says so when an open market is silent. | `market/keeper.py` `STALE_SECONDS`, `market/handover.py` |
| P12 | The clock of this computer was two seconds behind for a quarter or half an hour, twice on 2026-12-27: when one answer of the time server is lost, macOS (`timed`) waits two seconds for it and then sets the clock to the time of the answers before. Bars then end at the wrong moment, and some have a wrong high or low when orders use them. | The trades tell the time when the clock is off by more than a few tenths of a second. | `market/exchange_clock.py` `ExchangeClock` |

## Contracts and the roll

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| R1 | Several processes decided on their own which contract is active; for two days chart and orders used different ones. | One place decides, chart and orders ask it; every order names the contract that was on the screen and is refused when that has changed. | `market/feed.py`, `orders/gate.py` `check_contract` |
| R2 | `ContFuture` switches when it wants, cannot be traded, and its prices are adjusted. | Uses dated contracts and CME's roll date. | `market/roll.py` `roll_date` |
| R3 | A roll that is computed at the start only never happens in a program that runs for months. | Looked at in every daily break. | `market/handover.py` |
| R4 | After the switch the old position was invisible and its stop unmanaged. | Waits with the roll until position and orders are gone; trades keep their contract. | `market/handover.py`, `market/feed.py` `hold_rolls` |
| R5 | The next contract is 60 to 80 points higher, and averages and levels jump. | Shifts the old bars by the spread; yesterday's levels come from the new contract itself. | `market/roll.py` `spread_ticks`, `market/continuous.py` |
| R6 | The list of contracts still contains expired ones; the last trade date is not always the third Friday. | Uses IBKR's dates and drops what has expired. | `ib/history.py` `listings`, `market/rolls.py` |
| R7 | `SMART` as exchange gives error 200. | `CME`, from the catalogue. | `market/instruments.py` |

## Orders

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| O1 | A plain stop (`STP`) on a US future is accepted at night but sleeps until the regular hours, so a position has no protection. IBKR's own documents contradict each other on whether `outsideRth` helps. | Every stop is a stop-limit with `outsideRth`, which rests at the exchange and works at any hour; the flag is checked in IBKR's echo. | `ib/order_wire.py` `ibkr_order`, `ib/order_table.py` `_check_hours` |
| O2 | Exits placed after the fill leave the position naked for a moment, or for good when something fails. | Every entry is a bracket: IBKR holds the exits before the entry can fill. | `ib/orders.py` `place` |
| O3 | Two stops for one position, exits larger than the position, exits that open a new position after a close by hand. | One stop per part of the position, sizes follow the fills, Close changes the target so that IBKR itself removes the stop. After a close by hand the page asks, and the word of the trader cancels the exits. | `orders/plan.py`, `orders/elsewhere.py` |
| O4 | A reduced exit was sent with the remaining size, but IBKR counts the filled part too. | Total = filled + remaining. | `orders/plan.py` |
| O5 | A change before the acknowledgement is "duplicate order id". | Waits for it. | `ib/orders.py` `_changeable`, `orders/plan.py` |
| O6 | Ten changes per second while dragging a line: "too late to replace", lost changes. | Sends on release, one change at a time, the newest wish wins. | `orders/plan.py`, `web/src/orders/` |
| O7 | A refused change ends the order in the library, but not at IBKR. | Only IBKR's final status, 202 or the fills end an order; in doubt it asks. | `ib/codes.py` `order_answer`, `ib/order_state.py` `Doubt` |
| O8 | A changed child of a bracket lost its parent (10326, 10327, 10341), its `transmit` flag or its reference. | Sends the linkage exactly as it was placed. | `ib/order_wire.py` `ibkr_order` |
| O9 | A cancel can lose against a fill, sometimes without an answer. | The fill counts. Nothing is sent in its place before the end is certain. | `orders/plan.py`, `ib/order_state.py` |
| O10 | An order sent into a dead connection is neither there nor refused, or only the gateway has it (`ApiPending`, without a permanent id). | An entry is never sent twice. An exit is withdrawn and sent again when no list shows it, because the trade must not stay without one; should both arrive in the end, the desk closes what is too much. | `orders/news.py` `_unlisted`, `orders/plan.py` `_may_still_turn_up` |
| O11 | An order without `tif` gets one from a preset and a warning. | Always explicit: entries for the day, exits until cancelled. | `ib/order_wire.py` `ibkr_order` |
| O12 | Prices off the tick grid (110) and prices of a wrong bar. | Whole ticks inside, decimals only at the edge; the price on the button must still be right. | `market/instruments.py` `to_price`, `orders/entries.py` |
| O13 | `reqGlobalCancel` cancels the orders of every program on the account. | Not in the code; a test looks for it. | `tests/ib/test_orders.py` |
| O14 | Notices (399, 2109, 10349 ...) look like refusals. | Shown as text; the order goes on. | `ib/codes.py` `order_answer` |
| O15 | A double click opened two positions. | One command per press, an id per command, and a pause of 0.4 s. | `orders/gate.py` `DOUBLE_CLICK_SECONDS`, `server/gate.py` |
| O16 | A stop-limit can be jumped over: the market gaps past the limit and the order just rests there. | The desk watches: a stop that the market has passed for three seconds without a fill is overdue, the desk closes the position by itself and says so. An entry that was jumped over is cancelled. | `orders/watch.py` `OVERDUE_SECONDS` |
| O17 | A child of a bracket whose id was lower than one sent before it was dropped without a word. | Ids rise in the order of sending: entry, target, stop. | `ib/orders.py` `_check_family`, `orders/numbering.py` |
| O18 | The exits of an entry that is cancelled before it fills may never report their own end, and stay "being cancelled" for ever. | The trade is over with its entry; one look at the open orders settles the rest. | `ib/order_table.py` `_is_orphan` |
| O19 | An order in the weekend stays at `PendingSubmit` until the market opens. A program that waits for "Submitted" takes it for lost, sends it again or can no longer cancel it. | A state of its own (`pending`): known, can be cancelled, protects nothing, is never sent twice. | `ib/order_state.py`, `orders/news.py` |
| O20 | A new connection counts its order ids from the highest one that has arrived at IBKR. Ids that were written down before a crash and never sent come again, and two orders share one. | Uses only ids above those of all trades it still looks after. | `orders/engine.py` `_next_ids` |
| O21 | Orders outlive the program that has placed them. With an empty or an older ledger nobody looks after them, and they can still be filled. | Finds them by their reference, says so and offers to cancel them; it does nothing else with them. | `orders/intake.py` `_with_stranger`, `orders/alerts.py` `_strangers` |
| O22 | In a group of type 1 the first contract of a target cancels the stop of all the others. | Exits that are placed later get type 3, in which a fill reduces the other one, as IBKR does it in a bracket; only the two entries of a pair get type 1. | `ib/order_wire.py` `_group_type` |
| O23 | Cancelling one order of a group ends the others too, whatever its type is. So a target that is taken away takes the stop along. | Places a new stop as soon as the old one is gone, where that was meant to be by then; the trade is without one for a moment. Refused while the market is closed: the stop would end at the open, and perhaps nobody would be there to place the new one. The end of the stop may not be told: two seconds after the end of the target the open orders are read, and once more when the stop is still among them. | `orders/news.py` `_goes_with_target`, `orders/plan.py` `_new_orders`, `ib/order_table.py` `_is_left` |
| O24 | An order that IBKR declines or holds back can stay among the open ones as `Inactive`. | Counts as pending: it can be cancelled, and it protects nothing. | `ib/order_state.py` `listed` |
| O25 | In IBKR's own programs an order can be made one of another type, and its prices mean something else then. | Says so and goes on with the old terms. | `ib/order_table.py` `_warn_of_type` |
| O26 | A gateway that was restarted can have forgotten an entry that is over. A change of an exit that still names it is refused ("missing parent order"), and no stop can be moved any more. | Names the group in which IBKR holds the exits instead, when IBKR shows an exit without its parent or has refused a change because of it. As long as the entry lives it is always named. | `ib/orders.py` `_linked`, `ib/order_state.py` `_refused` |
| O27 | A refusal can come without the number of the order, or a change gets no answer at all. A close that waits for it keeps the trade open. | After three seconds the exits make way for a market order. | `orders/watch.py` `ANSWER_SECONDS` |
| O28 | IBKR tells what a fill does to linked orders before the fill itself, 10 to 150 ms earlier: the other exit gets smaller or ends, or the other entry of a pair is cancelled. Who answers that at once makes the exit larger again, places a stop for a trade that is just being closed, or cancels the very order that is being filled. | After such a sign the desk waits two seconds for the fill. | `orders/news.py` `_announces_fill`, `orders/links.py` `_paired`, `orders/watch.py` `_may_be_closed` |
| O29 | CME wants to know whether a person or a program sends an order (rules 536-B and 576). IBKR has a field for it, `manualOrderIndicator`, and its web API refuses US futures orders without it. | The gateway takes orders without it (paper account, December 2026), so none carries it. Should IBKR refuse one for that, `orders.manual_indicator` in the file of the account puts the mark on every order and every cancel. | `ib/order_wire.py` `ibkr_order`, `ib/orders.py` `cancel` |
| O30 | IBKR keeps orders of one account apart: one that would meet a limit order of ours on the other side is held a tick before it, with a notice 399 ("repriced so as not to cross a related resting order"). When ours has the best price, even a market order waits there, until ours is filled or taken back or the market comes: half of a trade was to be closed next to a waiting entry, and one contract was open without a stop for two seconds. | A market order that closes is sent again when it gets nothing for two seconds, a target that closes goes a tick further, an entry at market is taken back. | `orders/watch.py` `_end_waiting`, `orders/plan.py` `_marketable` |

### Measured

On 28 December 2026, after the Sunday opening, every kind of order went from the page to the paper account (MES, one and two contracts, and MBT, where
few trade). IBKR plays the exchange there, so fills come easier than at CME; the messages, their order and the delays are those of the gateway.

| | From the key, or the end of the bar, to the news |
|---|---|
| All three orders of a bracket are acknowledged | 0.25 to 0.38 s |
| Market entry is filled and its exits work | 0.35 to 0.43 s |
| A price is changed, an order is cancelled | 0.05 to 0.24 s |
| Close; Close half of two; Reverse | 0.15 s; 0.43 s; 0.43 s |
| Fill now | 0.41 s |
| An armed entry goes out, the trailing stop moves | 0.6 s after the end of the bar |
| A target is taken away or replaced | the trade has no stop for 0.06 to 0.15 s |

- **Stops at night.** Four protective stops were hit between 00:03 and 00:33 Stockholm time, fifteen hours before the regular session. All were filled at
  once, at their price or up to three ticks beyond it.
- **The nightly restart** of the gateways, with a trade open: the lines were cut at 00:45:00, the page was live again after 67 s, and the trade, its stop
  and its target were as before. The first list of executions took nine seconds.
- **An entry that is filled in part** (five times): IBKR gives both exits the size of the part that is filled. The target works after 0.07 s, the stop only
  when the entry is over, filled or cancelled. So the rest of an entry is cancelled after three seconds.
- **An order that is held back** (O30) was filled 17 ms after ours had been cancelled, and 42 ms after ours had been filled.

## Fills and positions

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| F1 | The position arrives before the fill (41 of 41 times), so "was I flat before?" got the wrong answer. And after the next purchase the account seems to hold for a moment what the trader had closed in TWS: its stop came back. | Counts only its own executions. What was missing two seconds ago is still left alone. | `orders/stats.py`, `orders/elsewhere.py` `lacking_lately` |
| F2 | A position is a sum without an owner: other programs trade the same account, and so does the trader in TWS or the app. | Never derives an order from it. Shows a difference as a message, leaves alone what the account does not hold, and asks the trader what became of it. | `orders/alerts.py` `_mismatches`, `orders/elsewhere.py` `lacking`, `closed_elsewhere` |
| F3 | Corrections of a fill count twice. | The newest version of an execution id replaces the older one. | `ib/executions.py`, `orders/ledger.py` |
| F4 | The gateway tells only today's executions unless asked for more (`lastNDays`, seven at most, more gives nothing without an error), and forgets finished orders at a restart. | Asks for seven days after every connect, and keeps its own ledger, written before anything is sent. | `ib/order_reading.py` `_DAYS_BACK`, `orders/ledger.py` |
| F5 | The library adds the commission to the average price. | Average from the fills, commission apart. | `orders/stats.py` |
| F6 | An order was reported as filled, its execution came later, and a restart in between made the program forget that something was missing: it sold the same contracts twice. | The reported total is written to the ledger at once; nothing is sent for that trade until the execution is there, except the cancel of the rest of its entry, without which the stop would not work. | `orders/book.py` `reported` |
| F7 | An execution can come without the reference of its order. | It counts all the same when it has our client id and the number of one of our orders. | `ib/executions.py` `_may_be_ours` |
| F8 | In the list of finished orders the size is what was left: 0 of a filled order, and 1 with 1 filled of an entry for 2 that was cancelled after the first contract. Read as the whole size, that made a cancelled order a filled one, and a target that had sold a part did not come back with its stop. | Only the word `Filled` makes an order there a filled one. | `ib/order_wire.py` `read_finished` |

## Accounts

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| A1 | `readonly` in ib_async does not stop orders. | The data connection has no order functions at all. | `ib/connection.py` `forbid_orders` |
| A2 | A program changed from real to paper by itself, another mixed both. | Paper at every start; the switch is a held key; every order names its account; a login of the wrong kind is refused. | `accounts.py`, `ib/link.py` `demo_account_only`, `no_demo_account` |
| A3 | Account numbers in logs and pages. | Masked everywhere. | `logs.py` `mask_accounts` |
| A4 | Several programs share the paper account. | Own reference on every order; orders without it are never touched. | `orders/model.py` `parse_ref`, `ib/order_table.py` `_is_ours` |

## The program

| | What goes wrong | What pachart does | Where |
|---|---|---|---|
| S1 | launchd starts a crashed program again, but not one that hangs. | A watchdog ends it. | `watchdog.py` |
| S2 | One slow phone held up all pages. | Every page has its own queue; a slow one gets a fresh picture. | `server/client.py` |
| S3 | A list that is drawn again overwrote what was being typed and moved buttons under the finger. | Rows are changed in place; nothing that can be clicked moves. | `web/src/panel/`, `web/src/orders/` |
| S4 | After a refresh the running bar was gone. | The server keeps the bars; every page begins with a snapshot of all of them, the running one included. | `market/tape.py`, `server/composer.py` `snap` |
| S5 | The limit on losing trades was only checked on the page, and it blocked closing too. | Checked by the engine; closing is always allowed. | `orders/risk.py` |
| S6 | An exception in a handler disappeared without a line in the log. | Every handler logs; the alarm for a position without stop looks at the result, not at the steps. | `supervision.py`, `ib/orders.py` `_tell`, `orders/alerts.py` |
| S7 | Functions that browsers offer only on secure pages worked on the desk and failed on the phone. | None of them is needed. | `web/src/net/commands.ts`, `web/src/ui/wake.ts` |
