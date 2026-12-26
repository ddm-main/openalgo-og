# OpenAlgo-OG

A personal, self-hosted copy of [OpenAlgo](https://github.com/marketcalls/openalgo) for one trader on Indian markets. It runs on this computer at <http://127.0.0.1:8080> and works with ten brokers. Cryptocurrency brokers and trading are not included.

## Brokers

| Broker | Code |
|---|---|
| Angel One | `angel` |
| Dhan | `dhan` |
| Dhan Sandbox | `dhan_sandbox` |
| Fyers | `fyers` |
| HDFC Securities | `hdfcsecurities` |
| HDFC Sky | `hdfcsky` |
| Kotak | `kotak` |
| Shoonya | `shoonya` |
| Upstox | `upstox` |
| Zerodha | `zerodha` |

One broker is logged in at a time. Add its keys under **Broker Configuration** (`/broker/config`). In the broker's own developer portal, register this address, with the broker's code in it:

```text
http://127.0.0.1:8080/<code>/callback
```

Most Indian broker logins expire every day at about 3:00 AM, so sign in to the broker again each trading day.

## Start

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). In this folder, run:

```bash
uv run app.py
```

Then open <http://127.0.0.1:8080>. Press `Ctrl+C` in the same terminal to stop.

| Service | Port |
|---|---|
| Web pages and API | 8080 |
| Live prices (WebSocket) | 8766 |
| Internal message bus | 5556 |

The ports are set in `.env`. They differ from OpenAlgo's usual 5000, 8765 and 5555 so that another copy can run beside this one. A new `.env` made from `.sample.env` starts on 5002 instead of 8080.

## Trade safely

- **Sandbox mode** uses live prices and simulated money. Try every strategy there first.
- **Live mode** sends real orders to the logged-in broker. Check which mode the top bar shows before you trade.
- Brokers accept API orders only from a registered static IP address. If a live order is refused for its IP address, register yours in the broker's portal.

## Back up

Stop the app first, so that no database is being written. Then copy these to a folder outside this one:

| Copy | What it holds |
|---|---|
| `.env` | Settings, security keys and any broker keys set there |
| `db/` | Account, saved broker keys, trades, sandbox history and market data |
| `strategies/` | Your Python and OpenScript strategies and chart indicators |
| `keys/` | Signing keys for connected apps and remote AI assistants |

Keep `.env` and `db/` together. The passwords and broker keys in `db/` cannot be read without the security keys in `.env`. Never upload either to GitHub or any other public place: this repository is public, and Git is set to ignore both.

## Update

This copy differs from public OpenAlgo, so do not update it from the public repository or reinstall it with the scripts in `install/`. Those fetch the public version, which has the removed brokers. For the same reason, keep `OPENALGO_UPDATE_CHECK = 'False'` in `.env`.

To take changes from this copy's own GitHub repository, stop the app, make a backup, then run each command in this folder:

```bash
git pull
```

```bash
uv sync
```

```bash
(cd upgrade && uv run migrate_all.py)
```

The last command updates the databases and keeps your data. Start the app again afterwards.

## Change the web pages

The app serves the built pages in `frontend/dist/`. After changing anything in `frontend/src/`, build them again with Node.js installed:

```bash
npm --prefix frontend install
```

```bash
npm --prefix frontend run build
```

## Guides

- [All documents](docs/INDEX.md)
- [User guide](docs/userguide/README.md)
- [API reference](docs/api/README.md)
- [Changelog](docs/CHANGELOG.md)
- [Rules for changing the code](CLAUDE.md)

If something goes wrong, look at `log/errors.jsonl` first. It lists the latest errors.

## License

OpenAlgo is created by its [contributors](https://github.com/marketcalls/openalgo/graphs/contributors) and released under the [AGPL-3.0 license](License.md), which also covers this copy.

This software is for education and personal use. Trading involves risk, and you are responsible for your own orders. Nothing here is financial advice.
