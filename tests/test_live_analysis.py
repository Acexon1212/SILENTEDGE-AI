from datetime import UTC, datetime, timedelta
import pytest
from silent_edge_ai.biquote_market_data import BiQuoteCandle
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.live_analysis import closed_candles_by_timeframe
from silent_edge_ai.models import Candle

class StubProvider:
    def __init__(self, count=220): self.count=count
    def candles(self, symbol, interval, limit):
        step={"4h":240,"1h":60,"15m":15,"5m":5}[interval]
        start=datetime(2025,1,1,tzinfo=UTC)
        return [BiQuoteCandle(symbol,interval,Candle(start+timedelta(minutes=i*step),100+i*.01,101+i*.01,99+i*.01,100.5+i*.01,0),i==self.count-1,0) for i in range(self.count)]

def test_live_loader_uses_only_closed_candles_for_all_four_timeframes():
    result=closed_candles_by_timeframe(StubProvider(),"EUR/USD")
    assert set(result)=={"4h","1h","15m","5m"}
    assert all(len(rows)==219 for rows in result.values())
    assert all(rows[-1].timestamp < datetime(2025,1,1,tzinfo=UTC)+timedelta(minutes=219*step) for rows,step in zip(result.values(),(240,60,15,5)))

def test_live_loader_rejects_insufficient_history():
    with pytest.raises(ValueError,match="at least 200 closed"):
        closed_candles_by_timeframe(StubProvider(100),"EUR/USD")

def test_live_loader_rejects_unknown_index_symbol():
    with pytest.raises(ValueError,match="Unknown research instrument"):
        closed_candles_by_timeframe(StubProvider(),"US100")
