# pachart

A light live chart and order tool for the CME index futures ES, MES, NQ and MNQ, on top of IB Gateway. Made for one trader who
trades five-minute price action. MES and the paper account are the defaults.

![The page on a wide screen: 15-minute and 1-hour chart, five-minute chart with a trade, trading panel](docs/images/dashboard.png)

A trade in the simulated market, bought after a pullback to the EMA20: its stop and its target are lines on the chart, the triangles mark
what was bought and sold that day, and the clock at the top right counts down the running bar.

- Five-minute candles that move with every trade. A refresh, a lost connection or a restart of the server does not lose the bar in progress.
- EMA20 always, EMA20 of 15 minutes and 1 hour on top, the high, low and close of yesterday and the high, low and open of today
  as you like. No volume.
- The bars of the regular hours are counted from the open: every second one has its number below it, if you like.
- Wide screen: 15-minute chart above 1-hour chart in the left third, five-minute chart, trading panel. Phone: the five-minute
  chart, and below it the trading panel when you open it.
- A clock that counts down the five minutes, in the size it deserves.
- A signal pad: buy above or sell below the bar that is running or the one that has just ended, always with a stop, usually with a target.
  Orders are lines on the chart that can be dragged.
- The quarterly roll happens by itself on CME's roll date, for chart and orders at the same moment.

The same trade on the phone, with the trading panel closed and open:

<p>
  <img src="docs/images/phone-chart.png" width="300" alt="The five-minute chart on the phone, with the position in the line below it">&nbsp;&nbsp;
  <img src="docs/images/phone-panel.png" width="300" alt="The phone with the trading panel open below the chart">
</p>

## Start

Needs Python 3.13, Node 22.12 or newer, and an IB Gateway for each login (10.51 or newer, "Read-Only API" switched off for
the logins that shall trade).

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
(cd web && npm ci && npm run build)
for name in app paper real; do cp -n config/$name.json.sample config/$name.json; done
```

The last line makes your own configuration out of the samples and leaves files alone that are already there. git ignores the
three files, so what you change in them stays on this computer.

Try it without a gateway. Market and broker are simulated, the data goes to a folder of its own, the page says so. That market never
closes: there is no daily break in it and no closing before one.

```bash
.venv/bin/python -m pachart run --sim
```

The page is at <http://127.0.0.1:8778>. The real thing:

```bash
.venv/bin/python -m pachart check-config
.venv/bin/python -m pachart run
```

The page is at <http://127.0.0.1:8777>. How to run it all the time, open it on the phone, read the logs and what to do when something is
wrong is in [docs/operations.md](docs/operations.md).

## Gateways and accounts

| Use | Port | Client id | File |
|---|---|---|---|
| market data, cannot send orders | 4001 | 8771 | `config/app.json` |
| paper account, active at every start | 4002 | 8772 | `config/paper.json` |
| real account, connected only when it is switched on | 4001 | 8773 | `config/real.json` |

The switch to the real account is a key in the header with a dialog behind it. The page then has a red frame. The program refuses to trade when the
login behind a port is not of the expected kind, so a swapped port cannot send paper orders to the real account.

pachart only knows its own orders. Other programs and manual trades on the same account are never touched, and the position shown
is the one that comes from its own fills; when the broker reports another one in a contract in which pachart has a trade, or has
had one today or on the trading day before, the page says so.

## Settings

Everything has a default; unknown keys and impossible values stop the start with one clear line.

| `config/app.json` | Default | |
|---|---|---|
| `gateway.host`, `gateway.port`, `gateway.client_id` | 127.0.0.1, 4001, 8771 | where the prices come from |
| `instruments.symbols`, `instruments.default` | MES, ES, MNQ, NQ; MES | which symbols are streamed all the time |
| `history.sessions` | 40 | trade dates of five-minute bars on the chart |
| `session.rth_open`, `session.rth_close` | 09:30, 16:15 | regular hours in New York time, for the choice "Regular hours" and the bar numbers |
| `roll.deadline_business_days` | 2 | so many business days before the last trade date the old contract accepts only orders that reduce |
| `server.host`, `server.port` | 0.0.0.0, 8777 | with 127.0.0.1 no other device reaches the page |
| `server.trading_clients` | this computer | addresses whose pages may trade; all others can only look |
| `server.allowed_hosts` | none | extra host names the page may be opened with |
| `paths.data_dir`, `paths.log_dir` | `data/live`, `~/Library/Logs/pachart` | the folders of the data and of the log |
| `paths.lock_dir` | `~/Library/Application Support/pachart/locks` | where a running pachart keeps its client ids for itself |

| `config/paper.json`, `config/real.json` | Paper | Real | |
|---|---|---|---|
| `account.kind` | paper | real | what the login has to be |
| `gateway.host`, `gateway.port`, `gateway.client_id` | 127.0.0.1, 4002, 8772 | 127.0.0.1, 4001, 8773 | where the orders go |
| `risk.max_contracts` | 5 | 2 | positions and waiting entries of all symbols together, of each symbol the larger side |
| `risk.max_losing_trades` | 2 | 2 | so many lost trades in a day stop new entries; 0 is off |
| `risk.max_daily_loss_usd` | 0 | 300 | the same in dollars; 0 is off |
| `risk.allow_override` | yes | no | whether "Trade on today" may lift the two limits |
| `orders.quantity` | 1 | 1 | contracts of an entry until you choose another number on the page, which counts for this account only |
| `orders.stop_mode` | swing | swing | `swing` beyond the swing leg, `bar` beyond the signal bar, `ticks` a fixed distance |
| `orders.stop_ticks` | ES 20, NQ 80 | ES 20, NQ 80 | the fixed distance, also for the other two modes where the bars are too near |
| `orders.target_r` | 2 | 2 | target in multiples of the risk, 0 for none |
| `orders.max_chase_ticks` | ES 4, NQ 16 | ES 4, NQ 16 | a stop entry is still sent when the market is at most this far beyond it and half of the way to its target is left; a limit entry may lie so far beyond the market |
| `orders.trail_swing_ticks` | ES 3, NQ 10 | ES 3, NQ 10 | room behind the swing for the trailing stop |
| `orders.manual_indicator` | no | no | whether every order tells CME that a person has sent it; IBKR takes orders without that |
| `flatten.enabled`, `flatten.minutes_before_close`, `flatten.warn_minutes` | yes, 5, 5 | yes, 5, 5 | close positions before the daily break |

NQ moves four to five times as many ticks as ES, so the three distances are written by family: `{"ES": 20, "NQ": 80}`. MES goes with ES
and MNQ with NQ; a family that is not named has the number of ES. A number alone counts for all of them.

Closing, cancelling and moving a stop closer are never blocked by a limit.

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
cd web && npm test && npm run lint && npm run build && npm run e2e
```

`tests/integration` plays whole trades, outages and the roll through all parts and takes two to three minutes; leave it out while you work on
one part (`--ignore=tests/integration`). `npm run e2e` drives the built page in the installed Chrome against the simulated market.
All tests take their configuration from the samples, never from your own files.

- [docs/design.md](docs/design.md): the parts, the rules they follow and the reasons
- [docs/protocol.md](docs/protocol.md): the messages between server and page
- [docs/ibkr-pitfalls.md](docs/ibkr-pitfalls.md): what goes wrong with IBKR, and where the code deals with it
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): licences of the libraries in the page

This is a private tool, not investment advice, and it can lose money. Try every change on paper.
