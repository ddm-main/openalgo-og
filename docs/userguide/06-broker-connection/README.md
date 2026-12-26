# Broker connections

Open **Broker Configuration**, select the broker and enter its required credentials. For redirect-based logins, copy the exact redirect URL shown into the broker app settings. Save the configuration and return to **Select Broker**.

You can save several profiles. Only one broker session can be active at a time. Confirm the broker name before starting a strategy. Live data, broker sign-in and live orders require network access.

| Broker | ID |
| --- | --- |
| Kotak Securities | `kotak` |
| Angel One | `angel` |
| Dhan | `dhan` |
| Dhan Sandbox | `dhan_sandbox` |
| Fyers | `fyers` |
| HDFC Securities | `hdfcsecurities` |
| HDFC Sky | `hdfcsky` |
| Shoonya | `shoonya` |
| Upstox | `upstox` |
| Zerodha | `zerodha` |

Dhan Sandbox uses separate credentials and simulated WebSocket ticks. OpenAlgo Analyzer is a separate local paper trading mode.

Use **Edit keys** to change a saved profile. Credentials supplied in `.env` take precedence over saved credentials for that broker.
