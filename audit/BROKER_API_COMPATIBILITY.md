# OpenAlgo Broker API Compatibility Report

> **Generated from the codebase** by
> `scripts/generate_broker_compatibility.py`. Do not edit by hand -
> rerun the script instead. The previous hand-maintained version drifted
> to 29 brokers while the tree carried 35, and never gained a GTT column.
>
> **Brokers**: 10
> **Capabilities checked**: 23

Support is determined the way the application determines it at runtime: by whether the broker module and function exist.

Legend: `Y` supported | `S` stub - defined but raises, returns empty, or answers "not supported" | `-` not implemented

The stub state matters most. A broker whose `get_history` returns an empty frame looks supported to any check that only asks whether the function is defined, and a trader finds out when a backtest quietly returns nothing.

## Order Management

| Broker | Place Order | Smart Order | Modify Order | Cancel Order | Cancel All | Close Position |
|---|---|---|---|---|---|---|
| angel | Y | Y | Y | Y | Y | Y |
| dhan | Y | Y | Y | Y | Y | Y |
| dhan_sandbox | Y | Y | Y | Y | Y | Y |
| fyers | Y | Y | Y | Y | Y | Y |
| hdfcsecurities | Y | Y | Y | Y | Y | Y |
| hdfcsky | Y | Y | Y | Y | Y | Y |
| kotak | Y | Y | Y | Y | Y | Y |
| shoonya | Y | Y | Y | Y | Y | Y |
| upstox | Y | Y | Y | Y | Y | Y |
| zerodha | Y | Y | Y | Y | Y | Y |

## GTT Orders

| Broker | Place GTT | Modify GTT | Cancel GTT | GTT Book |
|---|---|---|---|---|
| angel | Y | Y | Y | Y |
| dhan | Y | Y | Y | Y |
| dhan_sandbox | - | - | - | - |
| fyers | Y | Y | Y | Y |
| hdfcsecurities | - | - | - | - |
| hdfcsky | - | - | - | - |
| kotak | - | - | - | - |
| shoonya | - | - | - | - |
| upstox | Y | Y | Y | Y |
| zerodha | Y | Y | Y | Y |

## Account & Portfolio

| Broker | Orderbook | Tradebook | Positionbook | Holdings | Open Position | Funds | Margin |
|---|---|---|---|---|---|---|---|
| angel | Y | Y | Y | Y | Y | Y | Y |
| dhan | Y | Y | Y | Y | Y | Y | Y |
| dhan_sandbox | Y | Y | Y | Y | Y | Y | Y |
| fyers | Y | Y | Y | Y | Y | Y | Y |
| hdfcsecurities | Y | Y | Y | Y | Y | Y | - |
| hdfcsky | Y | Y | Y | Y | Y | Y | Y |
| kotak | Y | Y | Y | Y | Y | Y | Y |
| shoonya | Y | Y | Y | Y | Y | Y | Y |
| upstox | Y | Y | Y | Y | Y | Y | Y |
| zerodha | Y | Y | Y | Y | Y | Y | Y |

## Market Data

| Broker | Quotes | Depth | History | Intervals |
|---|---|---|---|---|
| angel | Y | Y | S | Y |
| dhan | Y | Y | Y | Y |
| dhan_sandbox | S | Y | Y | Y |
| fyers | Y | Y | S | Y |
| hdfcsecurities | Y | Y | Y | Y |
| hdfcsky | Y | Y | Y | Y |
| kotak | Y | Y | Y | Y |
| shoonya | Y | Y | Y | Y |
| upstox | Y | Y | Y | Y |
| zerodha | Y | Y | Y | Y |

## WebSocket Streaming

Market data and order/trade updates are separate adapters. Plenty of brokers ship the first without the second, so a single "streaming" column would tell a user their order updates work when they do not.

A `-` under Order/Trade Updates means not implemented **yet**. Coverage for the remaining brokers is planned, so read it as a current state rather than a permanent limitation.

| Broker | Market Data | Order/Trade Updates |
|---|---|---|
| angel | Y | Y |
| dhan | Y | Y |
| dhan_sandbox | Y | - |
| fyers | Y | Y |
| hdfcsecurities | Y | - |
| hdfcsky | Y | - |
| kotak | Y | Y |
| shoonya | Y | Y |
| upstox | Y | Y |
| zerodha | Y | Y |

## Exchanges and Broker Type

| Broker | Type | Exchanges |
|---|---|---|
| angel | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX, MCX_INDEX |
| dhan | IN_stock | NSE, BSE, NFO, BFO, CDS, BCD, MCX, NSE_INDEX, BSE_INDEX |
| dhan_sandbox | IN_stock | NSE, BSE, NFO, BFO, CDS, BCD, MCX, NSE_INDEX, BSE_INDEX |
| fyers | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX |
| hdfcsecurities | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX |
| hdfcsky | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX |
| kotak | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX |
| shoonya | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NSE_INDEX, BSE_INDEX |
| upstox | IN_stock | NSE, BSE, NFO, BFO, CDS, BCD, MCX, NSE_INDEX, BSE_INDEX, GLOBAL_INDEX |
| zerodha | IN_stock | NSE, BSE, NFO, BFO, CDS, MCX, NCO, NSE_INDEX, BSE_INDEX, MCX_INDEX, GLOBAL_INDEX |

## Summary

- **Place Order**: 10/10 brokers
- **Smart Order**: 10/10 brokers
- **Modify Order**: 10/10 brokers
- **Cancel Order**: 10/10 brokers
- **Cancel All**: 10/10 brokers
- **Close Position**: 10/10 brokers
- **Place GTT**: 5/10 brokers
- **Modify GTT**: 5/10 brokers
- **Cancel GTT**: 5/10 brokers
- **GTT Book**: 5/10 brokers
- **Orderbook**: 10/10 brokers
- **Tradebook**: 10/10 brokers
- **Positionbook**: 10/10 brokers
- **Holdings**: 10/10 brokers
- **Open Position**: 10/10 brokers
- **Funds**: 10/10 brokers
- **Margin**: 9/10 brokers
- **Quotes**: 9/10 brokers, 1 stub
- **Depth**: 10/10 brokers
- **History**: 8/10 brokers, 2 stub
- **Intervals**: 10/10 brokers
- **Streaming: Market Data**: 10/10 brokers
- **Streaming: Order/Trade Updates**: 7/10 brokers

_Regenerated 26 December 2026._
