from unittest.mock import MagicMock, patch

import pytest

import data_provider
from data_provider import DataProviderError, fetch_stock

REAL_FETCH_PEERS = data_provider._fetch_peers  # the autouse fixture below stubs it


@pytest.fixture(autouse=True)
def offline_market_lookups():
    """Peer screening and the index series call Yahoo directly; keep this offline suite off the network."""
    empty_peers={"pe":None,"pb":None,"forward_pe":None,"ev_ebitda":None,"roe":None,"growth":None,"symbols":()}
    with patch.object(data_provider,"_fetch_peers",return_value=empty_peers),patch.object(data_provider,"_index_monthly",return_value={}),patch.object(data_provider,"_live_us_risk_free",return_value=None),patch.object(data_provider,"_damodaran_country_premiums",return_value=None):
        yield

def test_fetch_stock_success():
    with patch('yfinance.Ticker') as mock_ticker:
        ticker_instance = mock_ticker.return_value
        # Mock history
        import pandas as pd
        mock_history = pd.DataFrame({
            'Close': [150.0],
            'Adj Close': [150.0],
            'Low': [140.0],
            'High': [160.0]
        }, index=pd.to_datetime(['2023-01-01']))
        ticker_instance.history.return_value = mock_history

        # Mock info
        ticker_instance.info = {
            'longName': 'Apple Inc.',
            'symbol': 'AAPL',
            'sharesOutstanding': 1000000,
            'marketCap': 150000000,
            'sector': 'Technology',
            'industry': 'Consumer Electronics',
            'currency': 'USD'
        }

        # Mock other calls
        ticker_instance.cashflow = None
        ticker_instance.income_stmt = None
        ticker_instance.balance_sheet = None

        data = fetch_stock('AAPL', 'US', force_refresh=True)
        assert data.symbol == 'AAPL'
        assert data.company == 'Apple Inc.'
        assert data.price == 150.0

def test_fetch_stock_not_found():
    with patch('yfinance.Ticker') as mock_ticker:
        ticker_instance = mock_ticker.return_value
        import pandas as pd
        ticker_instance.history.return_value = pd.DataFrame() # Empty

        with pytest.raises(DataProviderError, match="No market data found"):
            fetch_stock('INVALID', 'US', force_refresh=True)

def _frame(close, days):
    import pandas as pd
    index = pd.date_range("2016-01-01", periods=days, freq="B")
    return pd.DataFrame({"Close": [close] * days, "Adj Close": [close] * days, "Low": [close] * days, "High": [close] * days}, index=index)

def test_share_classes_use_all_class_total_and_matching_book_value():
    """BRK-B: Yahoo counts one class in sharesOutstanding and quotes book value per class-A share; per-share values must use the all-class total."""
    import pandas as pd
    with patch("yfinance.Ticker") as mock_ticker:
        ticker = mock_ticker.return_value
        ticker.history.return_value = _frame(500.0, 3)
        ticker.info = {"longName": "Two Class Co", "sharesOutstanding": 1_000, "impliedSharesOutstanding": 3_000, "marketCap": 1_500_000,
                       "bookValue": 600_000.0, "sector": "Financial Services", "industry": "Insurance - Diversified", "currency": "USD"}
        ticker.cashflow = ticker.income_stmt = None
        ticker.balance_sheet = pd.DataFrame({pd.Timestamp("2025-12-31"): [900_000.0]}, index=["Stockholders Equity"])
        data = fetch_stock("TWOCLS", "US", force_refresh=True)
    assert data.shares == 3_000
    assert data.book_value_per_share == 300.0

def test_short_bse_history_borrows_nse_history_but_keeps_bse_price():
    def ticker_for(symbol):
        ticker = MagicMock()
        ticker.history.return_value = _frame(101.0, 20) if symbol.endswith(".BO") else _frame(100.0, 600)
        ticker.info = {"longName": "Indian Co", "sharesOutstanding": 1_000, "marketCap": 100_000, "sector": "Industrials", "industry": "Conglomerates", "currency": "INR"}
        ticker.cashflow = ticker.income_stmt = ticker.balance_sheet = None
        return ticker
    from india_sources import IndiaSourceResult
    with patch("yfinance.Ticker", side_effect=ticker_for), patch.object(data_provider, "verify_indian_stock", return_value=IndiaSourceResult()), patch.object(data_provider, "screener_profile", return_value={}):
        data = fetch_stock("INDCO", "BSE", force_refresh=True)
    assert data.symbol == "INDCO.BO"
    assert data.price == 101.0
    assert len(data.long_prices) > 24  # monthly history from the NSE listing, so beta and backtests work


def test_peers_skip_other_listings_of_the_same_company():
    fake=MagicMock();fake.EquityQuery.return_value.valid_values={"industry":["Internet"],"sector":[]}
    quotes=[{"symbol":"GOOG","longName":"Alphabet Inc.","trailingPE":25},{"symbol":"TCEHY","longName":"Tencent Holdings Ltd","trailingPE":20},
            {"symbol":"TCTZF","longName":"Tencent Holdings Ltd","trailingPE":20},{"symbol":"META","longName":"Meta Platforms, Inc.","trailingPE":28}]
    fake.screen.return_value={"quotes":quotes}
    with patch.dict("sys.modules",{"yfinance":fake}):peers=REAL_FETCH_PEERS("us","","Internet",int(1e12),"GOOGL",False,"Alphabet Inc.")
    assert peers["symbols"]==("TCEHY","META")
