import os

from flask import Blueprint, g, jsonify, redirect, request, session, url_for
from flask import current_app as app

from database.saved_sign_in_db import get_sign_in, save_sign_in
from limiter import limiter  # Import the limiter instance
from utils.auth_utils import (
    begin_broker_login,
    end_broker_login,
    handle_auth_failure,
    handle_auth_success,
    is_ajax_request,
    login_error_address,
)
from utils.broker_keys import BrokerKeysRefused, enabled_brokers
from utils.broker_login import (
    SAVED_SIGN_IN_FIELDS,
    BrokerLoginRefused,
    has_pending_login,
    verify_broker_return,
)
from utils.config import (
    get_login_rate_limit_hour,
    get_login_rate_limit_min,
)
from utils.logging import get_logger

# Initialize logger
logger = get_logger(__name__)

LOGIN_RATE_LIMIT_MIN = get_login_rate_limit_min()
LOGIN_RATE_LIMIT_HOUR = get_login_rate_limit_hour()

brlogin_bp = Blueprint("brlogin", __name__, url_prefix="/")


@brlogin_bp.errorhandler(429)
def ratelimit_handler(e):
    return jsonify(error="Rate limit exceeded"), 429


#: Codes the broker login page turns into a message (frontend BrokerSelect).
#: A code rather than the text, so nobody can put words of their own on the page.
LOGIN_NOT_STARTED = "login_not_started"
FORM_EXPIRED = "form_expired"


def _refuse_login(code, message, status=403):
    """Answer a refused broker login: JSON for our pages, the login page otherwise."""
    from_our_form = request.method == "POST"
    if is_ajax_request() or from_our_form:
        return jsonify({"status": "error", "code": code, "message": message}), status
    return redirect(login_error_address(code))


def _form_csrf_ok():
    """Whether a POST from OpenAlgo's broker login form carries a valid CSRF token.

    Validate all local form submissions here.
    """
    if not app.config.get("WTF_CSRF_ENABLED", True):
        return True
    from flask_wtf.csrf import validate_csrf
    from wtforms.validators import ValidationError

    token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    try:
        validate_csrf(token)
        return True
    except ValidationError:
        return False


def _dhan_account_mismatch(keys, reported):
    """Refuse a Dhan token unless Dhan confirmed it is for the configured client id.

    The Dhan key is saved as ``client_id:::api_key``. A token that works but
    belongs to a different account must not be stored: orders would reach an
    account the trader did not configure. With a client id configured, an
    account Dhan did not report (a failed or incomplete read) is not a match
    either: the login is refused and can be tried again.
    """
    configured = (keys.api_key or "").split(":::")[0].strip() if ":::" in (keys.api_key or "") else ""
    if not configured:
        return None
    if not reported:
        logger.warning("Refused a Dhan login: Dhan did not confirm which account it is for")
        return _refuse_login(
            "account_unverified",
            "Dhan did not confirm which account this login is for, so it was not stored. "
            "Log in again.",
            status=409,
        )
    if str(reported).strip() == configured:
        return None
    logger.warning("Refused a Dhan login for another account than the configured client id")
    return _refuse_login(
        "account_mismatch",
        "This Dhan login is for a different account than the client ID saved for Dhan. "
        "Log in with that account, or change the client ID under Broker Configuration.",
        status=409,
    )


@brlogin_bp.route("/<broker>/callback", methods=["POST", "GET"])
@limiter.limit(LOGIN_RATE_LIMIT_MIN)
@limiter.limit(LOGIN_RATE_LIMIT_HOUR)
def broker_callback(broker, para=None):
    """Complete a broker login, refusing one this browser did not start.

    The endpoint name is what app.py exempts from the app-wide CSRF check, so
    the work lives in _broker_callback and this wrapper turns a refusal into an
    answer the trader can act on.
    """
    if broker not in enabled_brokers():
        return jsonify(error="Unsupported broker"), 404
    had_user = "user" in session
    try:
        return _broker_callback(broker, para)
    except BrokerKeysRefused as exc:
        logger.info(f"Broker login for {broker} refused: {exc}")
        return _refuse_login("broker_unavailable", str(exc), status=409)
    except BrokerLoginRefused:
        logger.warning(f"Refused a {broker} login answer that no login started from this browser")
        return _refuse_login(
            LOGIN_NOT_STARTED,
            "This broker login was not started from OpenAlgo, or it took longer than "
            "10 minutes. Start the broker login again.",
        )
    finally:
        if not _end_login_request() and not had_user:
            session.pop("user", None)


def _begin_login_request(broker):
    """This broker's keys, staged for this request under the broker slot."""
    return begin_broker_login(broker)


def _end_login_request():
    """Drop the staged keys and give the slot back, however the request ended.

    Returns:
        bool: Whether the login completed.
    """
    return end_broker_login()


def _claim_login(broker):
    """Use up the pending login this answer completes, once per request.

    Every completion goes through here, the broker's answer and OpenAlgo's own
    login form alike: the login must have been started from Select Broker,
    within ten minutes, and is used once. When it started is kept, so a
    sign-out since then stops it from being stored.
    """
    if g.get("broker_login_started_at") is None:
        g.broker_login_started_at = verify_broker_return(broker, state=request.args.get("state"))


def _complete_login(auth_token, username, broker, feed_token=None, user_id=None):
    """Store a broker login, once it is matched to the login it completes."""
    _claim_login(broker)
    answer = handle_auth_success(
        auth_token, username, broker, feed_token=feed_token, user_id=user_id
    )
    # Only details the broker has just accepted are worth keeping.
    if g.get("broker_login_completed") and request.form.get("remember") == "1":
        details = _sign_in_details(broker)
        if all(details.values()):
            save_sign_in(broker, details)
    return answer


def _sign_in_details(broker):
    """The unchanging part of a broker's form: as typed, or as saved when the page asks for that."""
    fields = SAVED_SIGN_IN_FIELDS[broker]
    if request.form.get("use_saved") == "1":
        saved = get_sign_in(broker) or {}
        return {name: saved.get(name, "") for name in fields}
    return {name: request.form.get(name, "") for name in fields}


def _missing_details():
    """The answer when a detail or the code is not there."""
    if request.form.get("use_saved") == "1" and request.form.get("totp"):
        message = "Your saved details could not be read. Enter them again."
    else:
        message = "Fill in every field, then try again."
    return jsonify({"status": "error", "message": message}), 400


def _broker_callback(broker, para=None):
    logger.info(f"Broker callback initiated for: {broker}")
    logger.debug("Session keys: %s", sorted(session.keys()))
    logger.info(f"Session has user key: {'user' in session}")

    if "user" not in session:
        return redirect(url_for("auth.login"))

    if session.get("logged_in") and session.get("broker") == broker:
        # Already logged in to this broker: nothing to do here. A login to
        # another broker goes on: it is the switch the trader confirmed on
        # Select Broker, and it needs a login started there like any other.
        return redirect(url_for("dashboard_bp.dashboard"))

    # A POST from OpenAlgo's own login form (PIN, password, TOTP) must carry
    # the page CSRF token.
    if request.method == "POST":
        if not _form_csrf_ok():
            return _refuse_login(
                FORM_EXPIRED, "This login form has expired. Reload the page and try again.", 400
            )

    # Everything arriving here (a broker's answer, our own login form, or a
    # sign-in that starts at the callback) must belong to a login started from
    # Select Broker, checked before any code is exchanged or OTP requested. It
    # is used up only when the login completes (_claim_login).
    if not has_pending_login(broker, state=request.args.get("state")):
        raise BrokerLoginRefused(broker)

    # This broker's keys (.env first, then the keys saved in OpenAlgo), for
    # this request only, under the slot that keeps another broker's login
    # from committing in the middle of this one.
    keys = _begin_login_request(broker)

    broker_auth_functions = app.broker_auth_functions
    auth_function = broker_auth_functions.get(f"{broker}_auth")

    if not auth_function:
        return jsonify(error="Broker authentication function not found."), 404

    # Initialize optional outputs used by different broker auth flows
    feed_token = None
    user_id = None

    if broker == "angel":
        if request.method == "GET":
            # Redirect to React TOTP page
            return redirect("/broker/angel/totp")

        elif request.method == "POST":
            details = _sign_in_details(broker)
            clientcode = details["userid"] or request.form.get("clientid")
            broker_pin = details["pin"]
            totp_code = request.form.get("totp")
            if not clientcode or not broker_pin or not totp_code:
                return _missing_details()
            # to store user_id in the DB
            user_id = clientcode
            auth_token, feed_token, error_message = auth_function(clientcode, broker_pin, totp_code)
            forward_url = "broker.html"

    elif broker == "fyers":
        code = request.args.get("auth_code")
        logger.debug("Fyers broker - auth_code present: %s", bool(code))
        auth_token, error_message = auth_function(code)
        forward_url = "broker.html"

    elif broker == "dhan":
        auth_token = None
        error_message = None
        forward_url = "broker.html"

        if request.method == "GET":
            # Handle OAuth callback with tokenId
            from utils.url_redaction import redact_url_credentials

            logger.info(
                "Dhan callback received with parameters: %s",
                sorted(request.args.keys()),
            )
            logger.info(
                f"Dhan callback - Full URL: {redact_url_credentials(request.url)}"
            )

            # Log if we're coming from a redirect
            referrer = request.headers.get("Referer", "No referrer")
            logger.info(
                "Dhan callback - Referrer: %s",
                redact_url_credentials(referrer),
            )

            # Check for tokenId in various possible parameter names
            token_id = (
                request.args.get("tokenId")
                or request.args.get("token_id")
                or request.args.get("token")
            )

            if token_id:
                # Step 3: Consume consent with tokenId. The redirect carries only
                # Dhan's consent token: a ready access token is accepted from
                # OpenAlgo's own form (the POST below), never from an address.
                # The consent must be one this browser asked Dhan for.
                logger.debug("Dhan broker - tokenId present: %s", bool(token_id))
                consent_app_id = session.pop("consent_app_id", None)
                if not consent_app_id or len(token_id) > 100:
                    raise BrokerLoginRefused(broker)
                from broker.dhan.api.auth_api import consume_consent

                auth_token, details = consume_consent(token_id)
                if not auth_token or not isinstance(details, dict):
                    return handle_auth_failure(
                        details if isinstance(details, str) else "Authentication failed",
                        forward_url="broker.html",
                    )
                user_id = details.get("dhan_client_id")
                mismatch = _dhan_account_mismatch(keys, user_id)
                if mismatch:
                    return mismatch

                # Validate authentication by testing funds API before proceeding
                from broker.dhan.api.funds import test_auth_token

                is_valid, validation_error = test_auth_token(auth_token)
                if not is_valid:
                    logger.error(f"Dhan authentication validation failed: {validation_error}")
                    return handle_auth_failure(
                        f"Authentication validation failed: {validation_error}",
                        forward_url="broker.html",
                    )
                logger.info("Dhan authentication validation successful")
                # The auth_token will be handled by the common success flow below
            else:
                # First time coming from broker.html - redirect to initiate OAuth
                # This avoids showing the form and directly starts OAuth if we have a stored client ID
                return redirect("/dhan/initiate-oauth")

        elif request.method == "POST":
            # This should only handle direct access token submission now
            # OAuth flow is handled by /dhan/initiate-oauth
            access_token = request.form.get("access_token")

            if access_token:
                # Direct token authentication
                logger.info("Processing direct access token for Dhan")
                auth_token, error_message = auth_function(access_token)

                if auth_token:
                    # Validate authentication by testing funds API
                    from broker.dhan.api.funds import test_auth_token

                    is_valid, validation_error = test_auth_token(auth_token)

                    if is_valid:
                        from broker.dhan.api.funds import get_client_id

                        user_id = get_client_id(auth_token)
                        mismatch = _dhan_account_mismatch(keys, user_id)
                        if mismatch:
                            return mismatch
                        logger.info("Dhan direct token authentication successful")
                        forward_url = "broker.html"
                        # The auth_token will be handled by the common success flow below
                    else:
                        logger.error(f"Dhan direct token validation failed: {validation_error}")
                        return jsonify(
                            {
                                "status": "error",
                                "message": f"Token validation failed: {validation_error}",
                            }
                        ), 401
                else:
                    return jsonify(
                        {"status": "error", "message": error_message or "Invalid access token"}
                    ), 401
            else:
                # If no access token provided, return error
                return jsonify(
                    {
                        "status": "error",
                        "message": "Please provide either Client ID for OAuth or Access Token for direct login",
                    }
                ), 400
    elif broker == "dhan_sandbox":
        code = "dhan_sandbox"
        logger.debug("Dhan Sandbox broker - authentication initiated")
        auth_token, error_message = auth_function(code)
        forward_url = "broker.html"

    elif broker == "shoonya":
        code = request.args.get("code")
        if code:
            logger.debug("Shoonya broker - OAuth callback received")
            auth_token, error_message = auth_function(code)
            forward_url = "broker.html"
        else:
            # Initial visit — redirect to Shoonya OAuth login page
            logger.info("Redirecting to Shoonya OAuth login page")
            # BROKER_API_KEY format: userid:::client_id
            full_api_key = os.getenv("BROKER_API_KEY")
            if not full_api_key:
                return handle_auth_failure(
                    "BROKER_API_KEY not configured in environment",
                    forward_url="broker.html",
                )
            parts = full_api_key.split(":::", 1)
            if len(parts) != 2 or not parts[1]:
                return handle_auth_failure(
                    "BROKER_API_KEY must be in format userid:::client_id",
                    forward_url="broker.html",
                )
            client_id = parts[1]  # OAuth client_id
            shoonya_login_url = f"https://api.shoonya.com/OAuthlogin/authorize/oauth?client_id={client_id}"
            return redirect(shoonya_login_url)

    elif broker == "kotak":
        logger.debug(f"Kotak broker - The Broker is {broker}")
        if request.method == "GET":
            # Redirect to React TOTP page
            return redirect("/broker/kotak/totp")

        elif request.method == "POST":
            # New TOTP authentication flow
            details = _sign_in_details(broker)
            mobile_number = details["mobile"] or request.form.get("mobilenumber")
            totp = request.form.get("totp")
            mpin = details["mpin"]

            # Validate inputs
            if not mobile_number or not totp or not mpin:
                return _missing_details()

            logger.info(f"Kotak TOTP authentication initiated for mobile: {mobile_number[:5]}***")

            # Call the new authenticate_broker function
            auth_token, error_message = auth_function(mobile_number, totp, mpin)
            forward_url = "broker.html"

            if auth_token:
                logger.info("Kotak authentication successful, auth_token received")
            else:
                logger.error(f"Kotak authentication failed: {error_message}")

    elif broker == "hdfcsky":
        # HDFC Sky's docs describe the redirect only as carrying "a Request
        # Token" without naming the query parameter, so accept every plausible
        # spelling rather than silently dropping the token.
        code = (
            request.args.get("request_token")
            or request.args.get("requestToken")
            or request.args.get("request-token")
            or request.args.get("code")
        )
        logger.debug(f"HDFC Sky broker - request token present: {bool(code)}")
        auth_token, error_message = auth_function(code)
        forward_url = "broker.html"

    elif broker == "hdfcsecurities":
        # InvestRight's docs describe the redirect only as carrying "a Request
        # Token" without naming the query parameter, so accept every plausible
        # spelling rather than silently dropping the token.
        code = (
            request.args.get("request_token")
            or request.args.get("requestToken")
            or request.args.get("request-token")
            or request.args.get("code")
        )
        logger.debug(f"HDFC Securities broker - request token present: {bool(code)}")
        auth_token, error_message = auth_function(code)
        forward_url = "broker.html"

    else:
        code = request.args.get("code") or request.args.get("request_token")
        logger.debug("Generic broker - callback code present: %s", bool(code))
        auth_token, error_message = auth_function(code)
        forward_url = "broker.html"

    if auth_token:
        # A broker's answer (a GET, or a post from the broker's own site)
        # completes a login only when this browser started it from OpenAlgo.
        # Before session["user"] is set for the brokers that answer without it.
        _claim_login(broker)
        # Store broker in session
        session["broker"] = broker
        logger.info(f"Successfully connected broker: {broker}")
        if broker == "zerodha":
            auth_token = f"{keys.api_key}:{auth_token}"
        if broker == "dhan":
            auth_token = f"{auth_token}"

        if broker in {"angel", "dhan"}:
            return _complete_login(
                auth_token, session["user"], broker, feed_token=feed_token, user_id=user_id
            )
        else:
            # Pass just the feed token to handle_auth_success (other brokers don't have feed_token or user_id)
            return _complete_login(auth_token, session["user"], broker, feed_token=feed_token)
    else:
        return handle_auth_failure(error_message, forward_url=forward_url)


@brlogin_bp.route("/dhan/initiate-oauth", methods=["GET", "POST"])
@limiter.limit(LOGIN_RATE_LIMIT_MIN)
@limiter.limit(LOGIN_RATE_LIMIT_HOUR)
def dhan_initiate_oauth():
    """Handle Dhan OAuth initiation"""
    try:
        return _dhan_initiate_oauth()
    finally:
        _end_login_request()


def _dhan_initiate_oauth():
    # Check if user is not in session first
    if "user" not in session:
        return redirect(url_for("auth.login"))

    # Only for a login started from the broker login page: a link from another
    # site must not make OpenAlgo ask Dhan for a consent.
    if not has_pending_login("dhan"):
        return _refuse_login(
            LOGIN_NOT_STARTED,
            "This broker login was not started from OpenAlgo, or it took longer than "
            "10 minutes. Start the broker login again.",
        )
    try:
        _begin_login_request("dhan")
    except BrokerKeysRefused as exc:
        return _refuse_login("broker_unavailable", str(exc), status=409)

    # Get client_id from BROKER_API_KEY (format: client_id:::api_key)
    BROKER_API_KEY = os.getenv("BROKER_API_KEY") or ""
    client_id = None

    if ":::" in BROKER_API_KEY:
        client_id, _ = BROKER_API_KEY.split(":::")

    if not client_id:
        error_message = (
            "Client ID not found in the Dhan API key. Save it as 'client_id:::api_key' "
            "on Broker Configuration (or in .env when .env sets Dhan)."
        )
        logger.error(error_message)
        return handle_auth_failure(error_message, forward_url="broker.html")

    logger.info("Initiating Dhan OAuth flow with the configured client ID")

    # Import the required functions
    from broker.dhan.api.auth_api import generate_consent, get_login_url

    # Generate consent with the client ID
    consent_app_id, error = generate_consent(client_id)

    if consent_app_id:
        # Store consent_app_id in session
        session["consent_app_id"] = consent_app_id

        # Get the login URL
        login_url = get_login_url(consent_app_id)
        if login_url:
            # ``consentAppId`` in the URL is a single-use OAuth credential.
            # The browser needs the URL below, but application logs do not.
            logger.info("Redirecting to Dhan OAuth login URL (consent credential redacted)")
            # Return a page that will redirect via JavaScript
            # This ensures the browser properly redirects to the external URL
            return f'''
            <html>
            <head>
                <title>Redirecting to Dhan...</title>
            </head>
            <body>
                <p>Redirecting to Dhan login page...</p>
                <script>
                    window.location.href = "{login_url}";
                </script>
            </body>
            </html>
            '''
        else:
            error_message = "Failed to generate login URL"
            logger.error(error_message)
            return handle_auth_failure(error_message, forward_url="broker.html")
    else:
        error_message = (
            error or "Failed to generate consent. Please check your API credentials and Client ID."
        )
        logger.error(error_message)
        return handle_auth_failure(error_message, forward_url="broker.html")


# Old Kotak SMS OTP flow - deprecated in favor of TOTP authentication
# Keeping this commented for reference if needed
# @brlogin_bp.route('/<broker>/loginflow', methods=['POST','GET'])
# @limiter.limit(LOGIN_RATE_LIMIT_MIN)
# @limiter.limit(LOGIN_RATE_LIMIT_HOUR)
# def broker_loginflow(broker):
#     # This function is no longer used for Kotak TOTP authentication
#     pass
