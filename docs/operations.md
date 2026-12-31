# Running pachart

## Every day

`run` serves the page at port 8777 and stays in the foreground; Ctrl-C ends it. Stopping or restarting never touches orders at the broker: entries, stops and targets
live there and keep working. After the next start pachart finds its own orders and fills again and goes on. Ctrl-C, `launchctl`
and closing the window of the terminal let it finish what is just under way, a close or a stop that is being replaced; that takes up to eight seconds.
A crash or `kill -9` does not: look into TWS then.

A restart drops two things. Armed entries ("At close") are gone; a page that was open says so. A reversal that was still closing the old position
ends with that: the position is closed and nothing new is opened, and no note tells it.

A start always begins on paper. The real desk connects by itself only when a trade of ours is still open there; the page still shows paper until you
switch.

### As a background job

`launchd/com.chencheng.pachart.plist.sample` is a job for macOS that starts pachart at login and again after a crash. To install it:

```bash
sed "s|__CHECKOUT__|$PWD|g" launchd/com.chencheng.pachart.plist.sample > launchd/com.chencheng.pachart.plist
ln -sf "$PWD/launchd/com.chencheng.pachart.plist" ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.chencheng.pachart.plist
```

Restart it after a change of code or configuration, or stop it:

```bash
launchctl kickstart -k gui/$(id -u)/com.chencheng.pachart
launchctl bootout gui/$(id -u)/com.chencheng.pachart
```

### After a change of the page

`npm run build` in `web/`. The server needs no restart for it: it notices the new build within two seconds, and every open page reloads itself
once, in the middle of a trade as well. So build when you can do without the page for a moment.

## On the phone and other computers

The page is served to the local network. Open `http://<address of this computer>:8777`. A phone shows the five-minute chart with the price, the clock
and the state of the connection in one line above it. A tap on that line opens the symbols and the switches.

Only this computer may trade. To trade from another one or from a phone, add its address to `server.trading_clients` in `config/app.json` and restart
pachart. A page that may only look names the address to add, on a phone behind the line at the top.

```json
"trading_clients": ["127.0.0.1", "::1", "192.168.1.20"],
```

There is no login: everyone who holds that device can then trade, on the real account too. So the address has to stay with it. A router gives
addresses away again unless it is told to keep one for the device; an address in a private network such as ZeroTier or Tailscale stays.

**Trading on the phone.** The line below the chart shows the account, the position and the worst warning, or an entry that is armed for the close of the
bar. "Trade" opens the panel, "Hide" closes it, and a tap on the position opens it at the keys of the position. One tap on the key of an order sends it,
as on the desk. While the panel is open an order on the chart can be pulled by its chip at the left edge; while it is closed nothing on the chart changes
an order.

The page opens by address, and on this computer as `localhost`. A computer that may only look can also use a local name such as `my-mac.local`.
Any other name, and a local one on a computer that may trade, has to be in `server.allowed_hosts`.

**Keep the phone's screen on.** Browsers allow it only for secure addresses. In Chrome or Brave on Android open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`,
enter `http://<address of this computer>:8777`, choose Enabled and restart the browser. The screen then stays on after the first tap on the chart.

## Where things are

| | |
|---|---|
| `data/live/market.db` | five-minute bars of 90 days, rolls. Can be deleted: the history is fetched again |
| `data/live/paper.db`, `data/live/real.db` | every group, order and fill of ours. **Do not delete while a trade is open**: pachart would not recognise its own orders any more |
| `data/live/drawings/` | the drawings, one file for ES and MES, one for NQ and MNQ |
| `data/sim/` | the same for the simulation |
| `~/Library/Logs/pachart/` | the log and the five before it, 5 MB each: also what the desks have told you, and when each warning came and went. Account numbers are masked |
| `http://127.0.0.1:8777/health` | state of the links, age of the last price, connected pages |

## The state light

| It says | What it means | What to do |
|---|---|---|
| Live | prices arrive and orders can be sent. In yellow: they do, but something is missing, such as a data farm of IBKR or the newest bars of the history | point at it, it says what |
| Market closed | nothing is wrong, the clock counts to the opening | |
| Not connected | the page has lost the server | nothing; check that the program runs when it lasts |
| Gateway not connected | the port of the market data does not answer | start the gateway, check the tunnel to it |
| IBKR not connected | the gateway runs but has lost IBKR | usually over in one or two minutes, see below |
| Orders not connected | prices arrive, but the gateway of the active account does not answer | as for the other gateway; orders at the broker go on working |
| No new prices | the market is open, but no price has come for a while | wait; check whether the market data login is used elsewhere |
| Wrong version | the page is of another build than the program and does not understand it | build the page, restart the program, load the page again |

Outages that happen by themselves (Stockholm time): 00:45 for a minute or two, 06:25 to 06:32, and Sunday around 01:00. Missing bars are filled in afterwards.
Stops and targets go on working when this program has lost its connection. On the real account they rest at the exchange. On paper IBKR simulates them, so during its own reset at night a
stop may trigger late.

## When something is wrong

**"... open without a stop".** The stop has vanished or was refused. Press "Protect now": a stop and a target go in as chosen in the ticket; when the bars would put the stop right at the price, it goes in at the fixed distance. When a new stop is on its way already, the key only says so. If the broker refuses the new one too, press Close.

**"The account holds ..., this desk ..."** Another program or you yourself traded the same contract on this account, or a fill happened that pachart did not
hear of. Nothing is corrected by itself. Look at the account in TWS or the IBKR app. If the difference is an order of pachart, settle it as below, else ignore the message.
When it says that the ledger does not know all trades, the difference may be a position that pachart has opened before its data folder was lost. Nobody looks after that one: close it in TWS or the IBKR app.

**You have closed a trade of pachart in TWS or the app**, because that was faster or because this program was down. A few seconds later the page says in red "the account holds 0 MESH7, this desk 1: the stop and
the target still work and would open a new position". Press "It was closed elsewhere", give the price at which you have closed, and press "Book it and cancel its orders". The trade ends at that price and
counts for the day, without its commission, which pachart does not hear. Of several trades the one ends whose orders you have cancelled over there, else the oldest; when you have closed a part, the orders of
the rest get smaller. When it says "what the account holds has just changed", press again after 5 seconds.

- Do it soon. Until then the stop and the target go on working, and each of them opens a position the other way when the market gets there.
- Do not press "Close" for it: that sells or buys the same contracts once more. pachart itself neither closes nor protects what the account does not hold, not before the break either.
- When you have pressed "Close" here first and nothing has happened because IBKR was away, close the trade over there all the same: pachart does not send its close again for what the account has lost.
  Look at the account when IBKR is back, because an order that was on its way already may still arrive.
- When pachart is not running, cancel the stop and the target of the trade over there too, because nobody else does it. Start pachart when you can, and answer the red message then. When the page says
  before that the broker does not know an order of the trade any more, press "It is gone" for it first.
- When nobody has closed the trade, wait a minute: pachart asks IBKR whether one of its own orders was filled. If the message stays, another program holds the same contract the other way round in this
  account. Then do not answer it. The stop and the target work, but as long as that lasts pachart does not close the trade before the break, and it does not replace a stop that got lost. The message says
  when no stop is left; "Exit at stop" gives the trade a new one.

**"The broker does not know ... any more".** After a long outage an order was neither among the open ones nor among the finished ones. Look it up at the broker, then press "It was filled" and give the price, or "It is gone". When a part of it is known as filled, the warning says how much, and both keys are about the rest. Until then
that trade is left alone; new entries are possible. An entry whose day is over settles itself after three minutes, when IBKR has told no fill of it.

**"... alive at the broker, but the ledger does not know them".** Orders of pachart from a time that its data folder does not know, for example after a new installation. They work like all others and may still
be filled, but pachart does nothing with them by itself. Press "Cancel them", unless they protect a position that the account still holds.

**An entry was refused.** The note shows IBKR's own words. Frequent ones: the price is outside of the limits, not enough margin, the contract expires soon.

**The price on the button has changed.** The bar has ended between your look and your click. Nothing was sent; look at the new price.

**The program does not start.** It says why in one line. `check-config` finds mistakes in the configuration. "another pachart already uses ..." names the process that has the same
client id or data folder. An address that is in use is another program on that port. When the market database cannot be used, delete `data/live/market.db`.

**The log says "the clock of this computer is ... s behind the exchange", or ahead of it.** Nothing to do for the moment: pachart goes by the time of the trades. Two seconds
behind are a fault of macOS: when an answer of the time server is lost, it sets the clock back and puts it right after 15 to 30 minutes. `sntp time.apple.com` shows how far it
is off. When that lasts, look whether the system sets the clock by itself (System Settings, General, Date & Time): with more than ten seconds the prices are no longer believed.

**A login of the wrong kind.** The port in `config/paper.json` answers with a real account or the other way round. pachart keeps that desk closed until the port is right.

## The roll

Four times a year, on the Monday of the week in which the contract expires (the session that opens on Sunday, 18:00 New York), the next contract takes over: the chart, the levels, the orders and the
drawings. The page announces it ten days ahead.

If a position or an order of the old contract is still there, that symbol stays on the old contract and the header offers "Roll to ... now". Close the position first; the key works
as soon as nothing is left. Two business days before the last trade date the old contract accepts only orders that reduce the position.

pachart never rolls a position by itself. One that is still open when its contract expires is settled by IBKR in cash, at a price that pachart does not hear. So its trade
ends here at 18:00 New York that day without a result, and with a note that says so; the result is in the statement of IBKR.

## Limits and the end of the day

After two losing trades of a day (`max_losing_trades`) or the daily loss no new entries are accepted until the next trade date, which begins at 18:00 New York. On paper
"Trade on today" lifts the limit for the day, and the panel says so above the result of the day. A trade lasts from flat to flat and is lost when its prices lost money; one that was closed where it began, or at "Break even", costs its commission
but does not count as lost. The dollars of the day are always after commission.

Five minutes before the daily break pachart cancels entries and closes the position, ten minutes before it says so. "Keep position" leaves it open over this one break; its stop and target stay at the
broker. What the account does not hold any more is not closed once more, and the page says so. A position that could not be closed in time, because there was no connection to IBKR for example, stays open with its stop and is told in red during the break. When pachart had begun to close
it, it goes on as soon as the market opens; when it had not, because it was not running, you have to close it.
