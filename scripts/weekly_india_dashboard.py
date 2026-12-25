"""Build weekly.csv and triggers.csv for the India weekly signal artifact (skill: weekly-india-signal).

Usage: uv run python scripts/weekly_india_dashboard.py <out-dir> [DATE:USDINR ...]
"""
import sqlite3,subprocess,os,csv,io,sys,pathlib,json,datetime as dt
sys.path.append(str(pathlib.Path(__file__).resolve().parent.parent))
from stock_tracker.utils.settled_close import daily_closes  # noqa: E402
END=(dt.date.today()+dt.timedelta(1)).isoformat()
os.chdir(sys.argv[1]); os.makedirs('nse',exist_ok=True)
def hist(t):
    return {str(i.date()):float(c) for i,c in daily_closes(t,start='2026-07-27',end=END).items()}
Y={k:hist(t) for k,t in [('nifty','^NSEI'),('brent','BZ=F'),('sox','^SOX'),('spx','^GSPC'),('kospi','^KS11'),('us10y','^TNX')]}
def fred(s):
    o=subprocess.run(['curl','-s','-m','40',f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}'],capture_output=True,text=True).stdout
    return {r[0]:float(r[1]) for r in list(csv.reader(io.StringIO(o)))[1:] if len(r)>1 and r[0]>='2026-07-27' and r[1] not in('','.')}
hy=fred('BAMLH0A0HYM2'); inr=fred('DEXINUS')
# FRED posts a week late: pass the newest close as YYYY-MM-DD:rate arguments
for a in sys.argv[2:]:
    d,v=a.split(':'); inr[d]=float(v)
weeks={}
db=sqlite3.connect(os.path.expanduser('~/project-companion/data/fii_dii.db'))
# Yahoo can post ^NSEI a day late: NSE flow dates after its last bar count as sessions too
flow={r[0] for r in db.execute("select date_iso from fii_dii_daily where date_iso>?",(max(Y['nifty']),))}
for d in sorted(set(Y['nifty'])|flow):
    x=dt.date.fromisoformat(d); weeks.setdefault(str(x-dt.timedelta(x.weekday())),[]).append(d)
def last(m,d,lo):
    k=[x for x in m if lo<=x<=d]; return round(m[max(k)],2) if k else ''
rows=[]
for mon,ds in sorted(weeks.items()):
    if mon<'2026-07-27': continue
    end=ds[-1]; f='nse/%s.csv'%end
    if not os.path.exists(f):
        dd=dt.date.fromisoformat(end).strftime('%d%m%Y')
        subprocess.run(['curl','-s','-m','30','-A','Mozilla/5.0','-o',f,f'https://nsearchives.nseindia.com/content/indices/ind_close_all_{dd}.csv'])
    ix={}
    if os.path.exists(f):
        for r in csv.reader(open(f,errors='replace')):
            if len(r)>5: ix[r[0].lower()]=r[5]
    n,fi,di=db.execute('select count(*),sum(fii_net),sum(dii_net) from fii_dii_daily where date_iso between ? and ?',(mon,end)).fetchone()
    oi=db.execute("select date_iso,fut_idx_long-fut_idx_short from participant_oi where client_type='FII' and date_iso between ? and ? order by 1 desc limit 1",(mon,end)).fetchone()
    g=lambda k:ix.get(k,'')
    full=n==len(ds)
    rows.append(dict(week=mon,end=end,sessions=len(ds),
      nifty=g('nifty 50'),bank=g('nifty bank'),it=g('nifty it'),midcap=g('nifty midcap 100'),smallcap=g('nifty smallcap 100'),vix=g('india vix'),
      fii=round(fi) if full else '',dii=round(di) if full else '',fii_days=n,fut_net=oi[1] if oi and oi[0]==end else '',
      brent=last(Y['brent'],end,mon),usdinr=last(inr,end,mon),sox=last(Y['sox'],end,mon),spx=last(Y['spx'],end,mon),kospi=last(Y['kospi'],end,mon),us10y=last(Y['us10y'],end,mon),hy=last(hy,end,mon)))
with open('weekly.csv','w') as out:
    w=csv.DictWriter(out,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(rows[-1])

# next-week tests from the latest saved run
repo=pathlib.Path(__file__).resolve().parent.parent
o=subprocess.run([sys.executable,'-m','stock_tracker.utils.watch_next_store','show','weekly-india-signal-domain.json'],cwd=repo,capture_output=True,text=True,check=True).stdout
row=json.loads(o)
with open('triggers.csv','w') as out:
    t=csv.writer(out); t.writerow(['node','watch','trigger'])
    for r in row.get('triggers',[]): t.writerow([r['node'],r['watch'],r['trigger']])
