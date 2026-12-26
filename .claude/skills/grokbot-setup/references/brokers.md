# Broker credentials and login types

Sources, checked Oct 17, 2026:

- docs.openalgo.in broker pages, `https://docs.openalgo.in/connect-brokers/brokers/<page>.md`
  (index: `https://docs.openalgo.in/connect-brokers/brokers.md`)
- `VALID_BROKERS` in `.sample.env` (10 codes)
- Login behaviour from the code: `utils/broker_login.py` (`login_url`, where
  **Login with <Broker name>** on `/broker` goes), `utils/broker_setup_guide.py`
  (`sign_in` per broker: `redirect`, `form` or `saved_keys`),
  `blueprints/brlogin.py` (`broker_callback`), `frontend/src/pages/BrokerTOTP.tsx`
  (fields on OpenAlgo's own login forms)

Re-check the broker page before every new setup: brokers change their portals.
Where the docs are silent the table says **not documented**; do not guess.

## Legend

- **Redirect**: `REDIRECT_URL = 'http://127.0.0.1:5000/<code>/callback'` unless the
  row says otherwise. Register the same URL in the broker's developer portal when
  it asks. `REDIRECT_URL` names the broker whose keys are in `.env`, so the code
  must match exactly. The `.env` broker lines are optional: leave
  `BROKER_API_KEY`, `BROKER_API_SECRET` and `REDIRECT_URL` empty and enter the
  keys at Broker Configuration (`/broker/config`) in the box browser instead,
  typed from the secure form values and never echoed. Keys saved there are stored
  encrypted (`database/broker_keys_db.py`) and can be kept for more than one
  broker; one broker is logged in at a time, and a broker set in `.env` is always
  used first.
- **Login in OpenAlgo** (what happens after **Login with <Broker name>** on
  `/broker`; the server picks the destination in `utils/broker_login.py`):
  - *OAuth redirect*: OpenAlgo sends the browser to the broker's own login page,
    which redirects back to the callback.
  - *OpenAlgo form*: OpenAlgo shows its own form at `/broker/<code>/totp`.
  - *Key and secret*: no login screen; OpenAlgo creates the session from the
    saved keys.
  - *OTP form*: OpenAlgo triggers an SMS or email OTP and shows a form for it.

  The broker step must finish within 10 minutes of the click; the callback
  refuses an answer to a login that OpenAlgo did not start or that took longer.
- **Daily login needed**: Indian sessions expire at about 3:00 AM IST, so every
  Indian broker needs a connect each day.
- **TOTP automation** (for the 7:00 AM routine):
  - *Yes*: the daily inputs are static values plus a TOTP the bot can generate
    from the TOTP secret with pyotp.
  - *Not needed*: **Login with <Broker name>** alone works; the routine only
    clicks it.
  - *No*: needs an OTP delivered to the user's phone or email.
  - *Unverified*: broker-hosted page; the docs do not describe its fields. Try it
    in manual mode first; automate only if the page is a plain user ID, password
    and TOTP form.
- **IP**: the page says the broker whitelists a static IP. See the IP section
  at the end for what that means on the box.

## Table

| Code | Broker | Market | `.env` fields | Login in OpenAlgo | Daily inputs | Daily login needed | TOTP automation | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `angel` | AngelOne | Indian | KEY SmartAPI key; SECRET unused (leave placeholder) | OpenAlgo form | Client ID, PIN, TOTP | Yes | Yes (TOTP enabled at smartapi.angelbroking.com/enable-totp, which shows a QR and a token) | |
| `dhan` | Dhan | Indian | KEY `client_id:::api_key`; SECRET API Secret | OAuth redirect (via `/dhan/initiate-oauth`) | Broker page; TOTP mandatory on the account | Yes | Unverified | IP (up to two); docs: daily login mandatory |
| `dhan_sandbox` | Dhan (Sandbox) | Indian (sandbox broker) | KEY client ID (or `client_id:::api_key`); SECRET sandbox access token | Key and secret | None | Yes (Indian plugin, same expiry; not documented separately) | Not needed | Separate plugin; switching to live Dhan changes `REDIRECT_URL` too. Simulated, not exchange orders |
| `fyers` | Fyers | Indian | KEY App ID; SECRET Secret ID | OAuth redirect | Broker page, not documented | Yes | Unverified | |
| `hdfcsecurities` | HDFC Securities (InvestRight) | Indian | KEY API Key; SECRET API Secret | OAuth redirect (`developer.hdfcsec.com`) | Broker page, not documented | Yes | Unverified | Docs use `REDIRECT_URL = 'https://openalgo.local/hdfcsecurities/callback'`; how that reaches the box is not documented. IP mandatory |
| `hdfcsky` | HDFC Sky | Indian | KEY API Key; SECRET API Secret | OAuth redirect (`developer.hdfcsky.com`) | Broker page, not documented | Yes | Unverified | Docs use `https://openalgo.local/hdfcsky/callback`; same open question. IP mandatory |
| `kotak` | Kotak Securities (Neo) | Indian | KEY 5-character UCC; SECRET Neo token | OpenAlgo form | Mobile number, MPIN, TOTP | Yes | Yes (TOTP registered by QR; extracting the secret is not documented) | |
| `shoonya` | Shoonya (Finvasia) | Indian | KEY `userid:::client_id`; SECRET secret code | OAuth redirect (`api.shoonya.com`) | Broker page, not documented | Yes | Unverified | Docs use `https://openalgo.local/shoonya/callback`. `BrokerTOTP.tsx` still has an unused form entry; the server redirects |
| `upstox` | Upstox | Indian | KEY API Key; SECRET API Secret | OAuth redirect (`api.upstox.com`) | Broker page, not documented | Yes | Unverified | |
| `zerodha` | Zerodha (Kite) | Indian | KEY API Key; SECRET API Secret | OAuth redirect (`kite.zerodha.com/connect/login?v=3`; the return carries the state the callback checks) | Kite user ID, password, External TOTP | Yes | Yes, verified on the box Oct 17, 2026 | Kite page may not auto-submit; click Continue |

10 codes, including the Dhan Sandbox plugin.

## Where the docs are unclear

- **HDFC Securities, HDFC Sky, Shoonya**: the pages give an `https://openalgo.local/...`
  redirect instead of `http://127.0.0.1:5000/...`. Not documented how that host
  reaches a local install. Ask the user what they registered and use exactly that.
- **Every OAuth redirect broker except Zerodha**: the docs do not describe the
  broker-hosted login fields, so TOTP automation is unverified.
- **TOTP secret**: most pages describe scanning a QR code, not copying the base32
  key.
- **Dhan Sandbox**: daily expiry is not documented separately; treated as an
  Indian plugin.

## Static IP on the box

The box has no static IP (shared rotating Cloudflare egress). Under the SEBI
mandate effective April 1, 2026, Live API orders need the broker-registered IP,
so Live orders from the box will be rejected for every broker. Data, charts and
Sandbox mode still work for brokers that whitelist only orders. For Live trading, run OpenAlgo on a VPS with a
static IP and register that IP with the broker.
