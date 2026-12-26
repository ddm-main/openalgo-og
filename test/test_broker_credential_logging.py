"""Static regression tests for credential-bearing broker log statements."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_LOG_PATTERNS = {
    "broker/dhan/api/auth_api.py": (
        'f"Generating consent for Dhan Client ID: {dhan_client_id}"',
        "BROKER_API_SECRET[:8]",
        'f"Consent generated successfully: {consent_app_id}"',
        'f"Additional Data: {additional_data}"',
        'f"Exception in generate_consent: {str(e)}"',
        'f"Exception in consume_consent: {str(e)}"',
        'f"Dhan authentication successful, client_id: {dhan_client_id}"',
        'f"Exception in authenticate_broker: {str(e)}"',
    ),
    "broker/kotak/database/master_contract_db.py": (
        "access_token[:10]",
        'f"HTTP {response.status_code} from {base_url_attempt}: {response.text}"',
        'f"Response data: {data_dict}"',
        'f"Unexpected response structure from {base_url_attempt}: {data_dict}"',
        'f"Raw response: {response.text}"',
        'f"HTTP error with {base_url_attempt}: {e}"',
        'f"Error with {base_url_attempt}: {e}"',
    ),
}


def test_listed_broker_logs_do_not_include_credentials():
    """The issue's listed files must not reintroduce known secret dumps."""
    for relative_path, forbidden_patterns in FORBIDDEN_LOG_PATTERNS.items():
        source = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert pattern not in source, f"{relative_path} contains {pattern!r}"
