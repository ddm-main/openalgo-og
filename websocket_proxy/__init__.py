# websocket_proxy/__init__.py

import logging

from .base_adapter import (
    BaseBrokerWebSocketAdapter,
    ENABLE_CONNECTION_POOLING,
    MAX_SYMBOLS_PER_WEBSOCKET,
    MAX_WEBSOCKET_CONNECTIONS,
)
from .broker_factory import (
    cleanup_all_pools,
    create_broker_adapter,
    get_pool_stats,
    get_resource_health,
    register_adapter,
)
from .connection_manager import (
    ConnectionPool,
    SharedZmqPublisher,
    get_max_symbols_per_websocket,
    get_max_websocket_connections,
)
from .server import WebSocketProxy
from .server import main as websocket_main

# Set up logger
logger = logging.getLogger(__name__)

# Import the angel_adapter directly from the broker directory
from broker.angel.streaming.angel_adapter import AngelWebSocketAdapter
from broker.dhan.streaming.dhan_adapter import DhanWebSocketAdapter
from broker.dhan_sandbox.streaming.dhan_sandbox_adapter import Dhan_sandboxWebSocketAdapter
from broker.fyers.streaming.fyers_websocket_adapter import FyersWebSocketAdapter
from broker.kotak.streaming.kotak_adapter import KotakWebSocketAdapter
from broker.shoonya.streaming.shoonya_adapter import ShoonyaWebSocketAdapter
from broker.upstox.streaming.upstox_adapter import UpstoxWebSocketAdapter
from broker.zerodha.streaming.zerodha_adapter import ZerodhaWebSocketAdapter
from broker.hdfcsky.streaming.hdfcsky_adapter import HDFCSkyWebSocketAdapter
from broker.hdfcsecurities.streaming.hdfcsecurities_adapter import HDFCSecuritiesWebSocketAdapter

register_adapter("angel", AngelWebSocketAdapter)
register_adapter("dhan", DhanWebSocketAdapter)
register_adapter("dhan_sandbox", Dhan_sandboxWebSocketAdapter)
register_adapter("fyers", FyersWebSocketAdapter)
register_adapter("kotak", KotakWebSocketAdapter)
register_adapter("shoonya", ShoonyaWebSocketAdapter)
register_adapter("upstox", UpstoxWebSocketAdapter)
register_adapter("zerodha", ZerodhaWebSocketAdapter)
register_adapter("hdfcsky", HDFCSkyWebSocketAdapter)
register_adapter("hdfcsecurities", HDFCSecuritiesWebSocketAdapter)

__all__ = [
    # Core classes
    "WebSocketProxy",
    "websocket_main",
    "register_adapter",
    "create_broker_adapter",
    # Base adapter (for cleanup utilities)
    "BaseBrokerWebSocketAdapter",
    # Connection pooling (multi-websocket support)
    "ConnectionPool",
    "SharedZmqPublisher",
    "get_pool_stats",
    "get_resource_health",
    "cleanup_all_pools",
    "get_max_symbols_per_websocket",
    "get_max_websocket_connections",
    # Configuration constants
    "MAX_SYMBOLS_PER_WEBSOCKET",
    "MAX_WEBSOCKET_CONNECTIONS",
    "ENABLE_CONNECTION_POOLING",
    # Broker adapters
    "AngelWebSocketAdapter",
    "ZerodhaWebSocketAdapter",
    "DhanWebSocketAdapter",
    "Dhan_sandboxWebSocketAdapter",
    "ShoonyaWebSocketAdapter",
    "UpstoxWebSocketAdapter",
    "KotakWebSocketAdapter",
    "FyersWebSocketAdapter",
    "HDFCSkyWebSocketAdapter",
    "HDFCSecuritiesWebSocketAdapter",
]
