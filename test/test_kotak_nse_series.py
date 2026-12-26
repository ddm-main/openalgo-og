"""Every NSE share series reaches the Kotak symbol list, under a symbol of its own."""

import pandas as pd
import pytest

from broker.kotak.database.master_contract_db import process_kotak_nse_csv

ROWS = [
    # token, symbol, trading symbol, group, ISIN
    (1, "SBIN", "SBIN-EQ", "EQ", "INE1"),
    (2, "HFCL", "HFCL-BE", "BE", "INE2"),
    (3, "GOLDSTAR", "GOLDSTAR-ST", "ST", "INE3"),
    (4, "MAKS", "MAKS-SM", "SM", "INE4"),
    (5, "EMBASSY", "EMBASSY-RR", "RR", "INE5"),
    (6, "SBIN", "SBIN-BZ", "BZ", "INE1"),
    (7, "TWIN", "TWIN-SM", "SM", "INE7"),
    (8, "TWIN", "TWIN-BZ", "BZ", "INE7"),
    (9, "755GS2034", "755GS2034-GS", "GS", "INE9"),
    (10, "Nifty 50", "Nifty 50", None, None),
]


@pytest.fixture
def symbols(tmp_path):
    pd.DataFrame(
        [
            {
                "pSymbol": token,
                "pDesc": name,
                "pExpiryDate": "",
                "dStrikePrice;": -1,
                "lLotSize": 1,
                "dTickSize ": 5,
                "pTrdSymbol": trading,
                "pSymbolName": name,
                "pGroup": group,
                "pISIN": isin,
            }
            for token, name, trading, group, isin in ROWS
        ]
    ).to_csv(tmp_path / "NSE_CM.csv", index=False)
    return process_kotak_nse_csv(tmp_path).set_index("token")


@pytest.mark.parametrize(
    "token,symbol", [(1, "SBIN"), (2, "HFCL"), (3, "GOLDSTAR"), (4, "MAKS"), (5, "EMBASSY")]
)
def test_a_share_is_listed_by_its_nse_name_whatever_its_series(symbols, token, symbol):
    row = symbols.loc[token]
    assert (row["symbol"], row["exchange"], row["instrumenttype"]) == (symbol, "NSE", "EQ")


def test_a_second_series_never_takes_the_main_shares_symbol(symbols):
    assert symbols.loc[6, "symbol"] == "SBIN-BZ"
    assert symbols.loc[[7, 8], "symbol"].tolist() == ["TWIN-SM", "TWIN-BZ"]


def test_bonds_stay_out_and_indices_stay_indices(symbols):
    assert 9 not in symbols.index
    assert symbols.loc[10, "exchange"] == "NSE_INDEX"
