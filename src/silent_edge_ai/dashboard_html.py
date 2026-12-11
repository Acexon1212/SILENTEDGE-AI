"""Export a self-contained, browser-viewable HTML experiment dashboard."""
from __future__ import annotations

import json
from pathlib import Path

from silent_edge_ai.experiment_registry import ExperimentRegistry


def export_experiment_dashboard(
    registry: ExperimentRegistry,
    output_path: str | Path,
    *,
    limit: int = 50,
) -> Path:
    """Write a self-contained responsive HTML report from saved experiments."""
    records = registry.list_recent(limit=limit)
    rows = []
    for record in records:
        for variant in record.payload["report"]["variants"]:
            rows.append({
                "date": record.created_at.isoformat(timespec="seconds"),
                "symbol": record.symbol,
                "category": record.category,
                "id": record.experiment_id,
                "variant": variant["name"],
                "status": variant["sample_status"],
                "trades": variant["total_trades"],
                "pnl": variant["total_net_pnl"],
                "win_rate": variant["aggregate_win_rate"],
                "profit_factor": variant["profit_factor"],
                "positive_folds": variant["positive_folds"],
                "folds": variant["fold_count"],
                "max_drawdown": max((fold["max_drawdown"] for fold in variant["folds"]), default=0.0),
                "equity_curves": [
                    {
                        "fold": fold["fold_number"],
                        "points": [
                            fold["initial_equity"] + sum(t["net_pnl"] for t in fold["trades"][:index + 1])
                            for index in range(len(fold["trades"]))
                        ],
                        "initial": fold["initial_equity"],
                    }
                    for fold in variant["folds"] if fold["trades"]
                ],
                "r_multiples": [
                    trade["r_multiple"]
                    for fold in variant["folds"] for trade in fold["trades"]
                ],
            })

    payload = json.dumps(rows, allow_nan=False).replace("<", "\\u003c")
    document = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SILENT EDGE AI — Research Dashboard</title>
<style>
:root{color-scheme:dark;--bg:#0b1018;--panel:#121c29;--line:#263548;--muted:#9aabc0;--text:#e9f0f8;--accent:#8eb8ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,sans-serif}
main{max-width:1200px;margin:auto;padding:24px}header{display:flex;justify-content:space-between;gap:16px;align-items:end;flex-wrap:wrap}
h1{font-size:24px;letter-spacing:.08em;margin:0}p{color:var(--muted);margin:6px 0 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:18px 0}
.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}
.k{color:var(--muted);font-size:12px}.v{font-size:24px;font-weight:650;margin-top:4px}
.panel{margin:14px 0;overflow:hidden}.panel h2{font-size:15px;margin:0 0 12px}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
input,select{background:#0b1420;color:var(--text);border:1px solid var(--line);border-radius:8px;padding:10px;min-width:150px}
table{width:100%;border-collapse:collapse;white-space:nowrap}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:600;font-size:12px}td.num{text-align:right;font-variant-numeric:tabular-nums}
.tablewrap{overflow:auto}.tag{padding:3px 7px;border:1px solid var(--line);border-radius:20px;font-size:11px}
svg{width:100%;height:220px;display:block}.barlabel{fill:var(--muted);font-size:11px}
.note{font-size:12px;color:var(--muted);margin-top:18px}
.empty{color:var(--muted);padding:24px;text-align:center}
@media(max-width:600px){main{padding:14px}h1{font-size:19px}.v{font-size:20px}}
</style>
</head>
<body><main>
<header><div><h1>SILENT EDGE AI</h1><p>RESEARCH TERMINAL / SAVED EXPERIMENTS</p></div><span class="tag">READ-ONLY · PAPER RESEARCH</span></header>
<section class="grid" id="metrics"></section>
<section class="panel"><h2>Net P&amp;L by experiment variant</h2><div id="chart"></div></section>\n<section class="panel"><h2>Out-of-sample equity paths</h2><div id="equity"></div><p class="note">Each line is one independent test fold; folds restart at configured initial equity and are not compounded.</p></section>\n<section class="grid"><div class="panel"><h2>Maximum fold drawdown</h2><div id="drawdown"></div></div><div class="panel"><h2>Trade R-multiple distribution</h2><div id="distribution"></div></div></section>
<section class="panel"><h2>Experiment records</h2>
<div class="controls"><input id="search" placeholder="Filter symbol or strategy"><select id="status"><option value="">All sample statuses</option><option>INSUFFICIENT_SAMPLE</option><option>POSITIVE_ACROSS_ALL_FOLDS</option><option>NEGATIVE_ACROSS_ALL_FOLDS</option><option>MIXED_FOLD_RESULTS</option></select></div>
<div class="tablewrap"><table><thead><tr><th>Date</th><th>Symbol</th><th>Variant</th><th>Status</th><th>Trades</th><th>Net P&amp;L</th><th>Win rate</th><th>Profit factor</th><th>Positive folds</th></tr></thead><tbody id="records"></tbody></table></div>
<div class="empty" id="empty" hidden>No saved experiment records match this filter.</div></section>
<p class="note">Research only. Historical results do not predict future performance. Sample-status labels are review thresholds, not statistical proof. Cost assumptions and source-data provenance remain in the local SQLite registry. This report contains only records saved in that registry; it does not fetch live prices or submit orders.</p>
</main>
<script>
const DATA = __DATA__;
const money = n => Number(n).toLocaleString(undefined,{maximumFractionDigits:2});
const pct = n => (Number(n)*100).toFixed(1)+'%';
const metrics = document.getElementById('metrics');
const records = document.getElementById('records');
const search = document.getElementById('search');
const status = document.getElementById('status');
function render(){
 const q=search.value.toLowerCase(), st=status.value;
 const filtered=DATA.filter(x=>(!q||(x.symbol+' '+x.variant+' '+x.category).toLowerCase().includes(q))&&(!st||x.status===st));
 const trades=filtered.reduce((a,x)=>a+x.trades,0);
 const pnl=filtered.reduce((a,x)=>a+x.pnl,0);
 const avg=filtered.length?filtered.reduce((a,x)=>a+x.win_rate,0)/filtered.length:0;
 metrics.innerHTML='';
 [['Saved variants',filtered.length],['Trades',trades],['Combined net P&L',money(pnl)],['Mean variant win rate',pct(avg)]].forEach(([k,v])=>{
  const c=document.createElement('div');c.className='card';
  const a=document.createElement('div');a.className='k';a.textContent=k;
  const b=document.createElement('div');b.className='v';b.textContent=v;c.append(a,b);metrics.append(c);
 });
 records.innerHTML='';
 filtered.forEach(x=>{
  const tr=document.createElement('tr');
  [new Date(x.date).toLocaleString(),x.symbol,x.variant,x.status,x.trades,money(x.pnl),pct(x.win_rate),x.profit_factor===null?'—':money(x.profit_factor),x.positive_folds+'/'+x.folds].forEach((v,i)=>{
   const td=document.createElement('td');td.textContent=v;if(i>=4)td.className='num';tr.append(td);
  });records.append(tr);
 });
 document.getElementById('empty').hidden=filtered.length!==0;
 draw(filtered);
}

function drawEquity(rows){
 const el=document.getElementById('equity');el.innerHTML='';
 const paths=rows.flatMap(x=>x.equity_curves.map(c=>({label:x.symbol+' '+x.variant+' F'+c.fold,points:[c.initial,...c.points]}))).slice(0,12);
 if(!paths.length){el.textContent='No saved trade paths yet.';return;}
 const all=paths.flatMap(p=>p.points),lo=Math.min(...all),hi=Math.max(...all),span=hi-lo||1;
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 900 220');
 paths.forEach((p,i)=>{const pts=p.points.map((v,k)=>((k/Math.max(1,p.points.length-1))*850+35)+','+(190-(v-lo)/span*165)).join(' ');
 const line=document.createElementNS('http://www.w3.org/2000/svg','polyline');line.setAttribute('points',pts);line.setAttribute('fill','none');line.setAttribute('stroke',['#8eb8ff','#4b9b82','#c18a55','#b28ad8'][i%4]);line.setAttribute('stroke-width','2');svg.append(line);});
 el.append(svg);
}
function drawDrawdown(rows){
 const el=document.getElementById('drawdown');el.innerHTML='';
 if(!rows.length){el.textContent='No saved drawdown data.';return;}
 const max=Math.max(0,...rows.map(x=>x.max_drawdown));
 rows.slice(0,8).forEach(x=>{const p=document.createElement('p');p.textContent=x.symbol+' / '+x.variant+': '+pct(x.max_drawdown);el.append(p);});
}
function drawDistribution(rows){
 const el=document.getElementById('distribution');el.innerHTML='';
 const values=rows.flatMap(x=>x.r_multiples).filter(Number.isFinite);
 if(!values.length){el.textContent='No saved trade outcomes yet.';return;}
 const bins=[0,0,0,0,0,0],labels=['≤ -1R','-1 to 0R','0 to 1R','1 to 2R','2 to 3R','> 3R'];
 values.forEach(v=>{const i=v<=-1?0:v<0?1:v<1?2:v<2?3:v<3?4:5;bins[i]++;});
 bins.forEach((n,i)=>{const p=document.createElement('p');p.textContent=labels[i]+': '+n+' trades';el.append(p);});
}
\nfunction draw(rows){
 const el=document.getElementById('chart');el.innerHTML='';
 if(!rows.length){el.textContent='No saved results to chart.';return;}
 const width=900,rowH=34,height=Math.max(90,rows.length*rowH+20);
 const max=Math.max(1,...rows.map(x=>Math.abs(x.pnl)));
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox', '0 0 '+width+' '+height);
 rows.slice(0,30).forEach((x,i)=>{
  const y=i*rowH+10,zero=340,w=Math.abs(x.pnl)/max*470;
  const label=document.createElementNS(ns,'text');label.setAttribute('x','4');label.setAttribute('y',y+14);label.setAttribute('class','barlabel');label.textContent=(x.symbol+' / '+x.variant).slice(0,42);svg.append(label);
  const line=document.createElementNS(ns,'line');line.setAttribute('x1',zero);line.setAttribute('x2',zero);line.setAttribute('y1',0);line.setAttribute('y2',height);line.setAttribute('stroke','#53657b');svg.append(line);
  const bar=document.createElementNS(ns,'rect');bar.setAttribute('x',x.pnl>=0?zero:zero-w);bar.setAttribute('y',y);bar.setAttribute('width',w);bar.setAttribute('height',17);bar.setAttribute('rx',3);bar.setAttribute('fill',x.pnl>=0?'#4b9b82':'#c16d75');svg.append(bar);
  const val=document.createElementNS(ns,'text');val.setAttribute('x',Math.min(width-80,zero+w+7));val.setAttribute('y',y+13);val.setAttribute('class','barlabel');val.textContent=money(x.pnl);svg.append(val);
 });el.append(svg);
}
search.addEventListener('input',render);status.addEventListener('change',render);render();
</script></body></html>"""
    document = document.replace("__DATA__", payload)
    destination = Path(output_path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(document, encoding="utf-8")
    return destination
