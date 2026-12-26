"""Credential fields, sign-in methods and redirect settings for local brokers."""

#: The .env name each field is saved as.
FIELD_ENV_VARS = {
    "api_key": "BROKER_API_KEY",
    "api_secret": "BROKER_API_SECRET",
    "api_key_market": "BROKER_API_KEY_MARKET",
    "api_secret_market": "BROKER_API_SECRET_MARKET",
}

REDIRECT_REGISTER = "Register this exact address as the redirect URL in your broker app."

#: How a broker reads the values of a key given in parts, in their order.
KEY_PART_SEPARATOR = ":::"

_GENERIC_FIELDS = (
    {
        "key": "api_key",
        "label": "API Key",
        "hint": "From your broker's developer portal.",
        "secret": False,
        "required": True,
    },
    {
        "key": "api_secret",
        "label": "API Secret",
        "hint": "From your broker's developer portal.",
        "secret": True,
        "required": True,
    },
)

GUIDES = {
    "angel": {
        "name": "Angel One",
        "sign_in": "form",
        "fields": (
            {
                "hint": "The API key of your SmartAPI app at smartapi.angelbroking.com. "
                "Angel One needs no secret.",
                "key": "api_key",
                "label": "SmartAPI Key",
                "required": True,
                "secret": False,
            },
        ),
        "redirect_hint": "",
    },
    "dhan": {
        "name": "Dhan",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "Your Dhan Client ID and the API key of your Dhan app.",
                "key": "api_key",
                "label": "Client ID and API Key",
                "parts": (
                    {
                        "label": "Client ID",
                        "hint": "Your Dhan Client ID, under Profile Details on web.dhan.co.",
                    },
                    {"label": "API Key", "hint": "The API key of your Dhan app."},
                ),
                "required": True,
                "secret": False,
            },
            {
                "hint": "The API secret of your Dhan app.",
                "key": "api_secret",
                "label": "API Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
    },
    "dhan_sandbox": {
        "name": "Dhan (Sandbox)",
        "sign_in": "saved_keys",
        "fields": (
            {
                "hint": "Your Dhan Client ID.",
                "key": "api_key",
                "label": "Client ID",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The access token of your Dhan sandbox account.",
                "key": "api_secret",
                "label": "Sandbox Access Token",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "",
    },
    "fyers": {
        "name": "Fyers",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "The App ID of your app at myapi.fyers.in.",
                "key": "api_key",
                "label": "App ID",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The secret of that app.",
                "key": "api_secret",
                "label": "App Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
        "rate_plans": (
            {
                "id": "standard",
                "label": "Standard",
                "hint": "Market data: 5 requests a second, 50 a minute, 5,000 a day. Orders "
                "and account: 10 a second, 200 a minute, 100,000 a day.",
            },
            {
                "id": "prime",
                "label": "Prime",
                "hint": "Market data: 10 requests a second, 500 a minute, 500,000 a day. "
                "Orders and account: 10 a second, 500 a minute, 500,000 a day. Choose it "
                "only if your Fyers API subscription is Prime.",
            },
        ),
    },
    "hdfcsecurities": {
        "name": "HDFC Securities",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "The API key of your HDFC Securities InvestRight app.",
                "key": "api_key",
                "label": "API Key",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The API secret of that app.",
                "key": "api_secret",
                "label": "API Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
    },
    "hdfcsky": {
        "name": "HDFC Sky",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "The API key of your HDFC Sky app.",
                "key": "api_key",
                "label": "API Key",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The API secret of that app.",
                "key": "api_secret",
                "label": "API Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
    },
    "kotak": {
        "name": "Kotak Securities",
        "sign_in": "form",
        "fields": (
            {
                "hint": "Your Kotak Neo Unique Client Code.",
                "key": "api_key",
                "label": "UCC",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The Neo API access token from Kotak's developer portal.",
                "key": "api_secret",
                "label": "Access Token",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "",
    },
    "shoonya": {
        "name": "Shoonya",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "Your Shoonya user ID and the client ID of your Shoonya app.",
                "key": "api_key",
                "label": "User ID and Client ID",
                "parts": (
                    {"label": "User ID", "hint": "Your Shoonya user ID."},
                    {
                        "label": "Client ID",
                        "hint": "The client ID of your Shoonya app, under API Key in your "
                        "profile menu.",
                    },
                ),
                "required": True,
                "secret": False,
            },
            {
                "hint": "The secret key of your Shoonya app.",
                "key": "api_secret",
                "label": "Secret Key",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
    },
    "upstox": {
        "name": "Upstox",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "The API key of your Upstox app.",
                "key": "api_key",
                "label": "API Key",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The API secret of that app.",
                "key": "api_secret",
                "label": "API Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your Upstox "
        "app; it must match character for character (localhost is not "
        "127.0.0.1).",
    },
    "zerodha": {
        "name": "Zerodha",
        "sign_in": "redirect",
        "fields": (
            {
                "hint": "The API key of your Kite Connect app at developers.kite.trade.",
                "key": "api_key",
                "label": "API Key",
                "required": True,
                "secret": False,
            },
            {
                "hint": "The API secret of that app.",
                "key": "api_secret",
                "label": "API Secret",
                "required": True,
                "secret": True,
            },
        ),
        "redirect_hint": "Register this exact address as the redirect URL in your broker app.",
    },
}


def guide(broker):
    """The Broker Configuration entry for a broker, the generic one if unknown."""
    entry = GUIDES.get(broker)
    if entry is not None:
        return entry
    from utils.broker_keys import broker_title
    from utils.broker_login import CALLBACK_START_BROKERS

    sign_in = "form" if broker in CALLBACK_START_BROKERS else "redirect"
    return {
        "name": broker_title(broker),
        "sign_in": sign_in,
        "fields": _GENERIC_FIELDS,
        "redirect_hint": REDIRECT_REGISTER if sign_in == "redirect" else "",
    }


def rate_plans(broker):
    """The API plans a broker offers, the default first; empty for most brokers."""
    return GUIDES.get(broker, {}).get("rate_plans", ())


def uses_redirect_url(broker):
    """Whether the broker sends the trader back to a redirect URL."""
    return guide(broker)["sign_in"] == "redirect"
