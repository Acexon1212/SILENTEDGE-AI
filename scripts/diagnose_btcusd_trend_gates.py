"""Diagnose trend-continuation gate counts on verified Bitfinex BTC/USD candles."""
# ruff: noqa: I001, RUF007
from __future__ import annotations
import argparse, json
from bisect import bisect_right
from collections import Counter
from datetime import timedelta
from pathlib import Path
from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.indicators import ema
from silent_edge_ai.models import Candle
from silent_edge_ai.structure import analyze_market_structure

TFS=("5m","15m","1h","4h")
D={"5m":timedelta(minutes=5),"15m":timedelta(minutes=15),"1h":timedelta(hours=1),"4h":timedelta(hours=4)}
def direction(candles: tuple[Candle,...], periods: tuple[int,...]) -> int|None:
    vals=[ema([c.close for c in candles],p)[-1] for p in periods]
    if any(v is None for v in vals): return None
    if all(a>b for a,b in zip(vals,vals[1:])): return 1
    if all(a<b for a,b in zip(vals,vals[1:])): return -1
    return 0

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--archive-dir",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    p.add_argument("--test-days",type=int,default=30); p.add_argument("--history-candles",type=int,default=500)
    a=p.parse_args()
    if not 1<=a.test_days<=90 or a.history_candles<250: raise SystemExit("test-days 1..90; history-candles >=250")
    ds={tf:combine_archive_reports((import_ohlcvt_csv(a.archive_dir/f"BTCUSD_{tf}.csv",symbol="BTC/USD",timeframe=tf),)) for tf in TFS}
    manifest=json.loads((a.archive_dir/"manifest.json").read_text())
    if manifest.get("provider")!="Bitfinex public REST API" or manifest.get("market")!="BTC/USD spot (tBTCUSD)": raise ValueError("Expected verified Bitfinex BTC/USD archive")
    five=ds["5m"].candles; n=288*a.test_days
    if len(five)<=n+200: raise ValueError("Insufficient archive history")
    close_times={tf:tuple(c.timestamp+D[tf] for c in ds[tf].candles) for tf in TFS}
    pairs=Counter(); latest_events=Counter(); latest_bos=Counter(); ema_states=Counter(); gates=Counter(); finals=Counter(); examples=[]
    for c in five[-n:]:
        t=c.timestamp+D["5m"]; vis={}
        for tf in TFS:
            end=bisect_right(close_times[tf],t); vis[tf]=tuple(ds[tf].candles[max(0,end-a.history_candles):end])
        if any(not vis[tf] for tf in TFS): continue
        d4=direction(vis["4h"],(20,50,200)); d1=direction(vis["1h"],(20,50,200))
        pairs[f"4h={d4},1h={d1}"]+=1
        st=analyze_market_structure(vis["15m"],atr_period=14)
        events=[e for e in st.events if e.kind in {"BOS","CHOCH"}]
        last=events[-1] if events else None
        latest_events[f"{last.kind}:{last.direction}" if last else "NONE"]+=1
        bos=[e for e in st.events if e.kind=="BOS"]; last_bos=bos[-1] if bos else None
        latest_bos[last_bos.direction if last_bos else "NONE"]+=1
        closes=[x.close for x in vis["5m"]]; e20=ema(closes,20)[-1]; e50=ema(closes,50)[-1]
        long_ema=e20 is not None and e50 is not None and e20>e50 and c.close>e20
        short_ema=e20 is not None and e50 is not None and e20<e50 and c.close<e20
        ema_states["BULLISH" if long_ema else "BEARISH" if short_ema else "NO_CONFIRMATION"]+=1
        ctxlong=d4==1 and d1==1; ctxshort=d4==-1 and d1==-1
        gates["context_bullish"]+=int(ctxlong); gates["context_bearish"]+=int(ctxshort)
        passlong=ctxlong and last is not None and last.kind=="BOS" and last.direction=="BULLISH"
        passshort=ctxshort and last is not None and last.kind=="BOS" and last.direction=="BEARISH"
        gates["after_context_latest_BOS_buy"]+=int(passlong); gates["after_context_latest_BOS_sell"]+=int(passshort)
        finals["BUY"]+=int(passlong and long_ema); finals["SELL"]+=int(passshort and short_ema)
        finals["latest_CHOCH"]+=int(last is not None and last.kind=="CHOCH")
        finals["latest_BOS"]+=int(last is not None and last.kind=="BOS")
        if len(examples)<12 and (ctxlong or ctxshort) and last is not None:
            examples.append({"decision_close_utc":t.isoformat(),"4h":d4,"1h":d1,"latest_15m_event":f"{last.kind}:{last.direction}","latest_15m_BOS":last_bos.direction if last_bos else "NONE","5m_EMA":"BULLISH" if long_ema else "BEARISH" if short_ema else "NO_CONFIRMATION"})
    result={"status":"COMPLETED","market":"BTC/USD spot (tBTCUSD)","provider":"Bitfinex public REST API","test_days":a.test_days,"decision_candles_analyzed":sum(pairs.values()),"exact_candidate_gates":{"context":"4h and 1h EMA20/50/200 fully ordered same direction","structure":"latest 15m BOS/CHOCH event must be matching BOS","confirmation":"5m EMA20/EMA50 aligned and close beyond EMA20"},"timeframe_direction_pair_counts":dict(pairs),"latest_15m_BOS_CHOCH_counts":dict(latest_events),"latest_15m_BOS_direction_counts":dict(latest_bos),"five_minute_EMA_confirmation_counts":dict(ema_states),"sequential_gate_counts":dict(gates),"final_candidate_pass_counts":dict(finals),"examples":examples,"limitations":["Historical diagnostics only; no rule changes or orders.","SELL setups are diagnostic; spot-only execution remains long-only.","Counts are not profitability evidence."]}
    a.output.parent.mkdir(parents=True,exist_ok=True); a.output.write_text(json.dumps(result,indent=2,sort_keys=True))
if __name__=="__main__": main()
