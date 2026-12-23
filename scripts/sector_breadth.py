#!/usr/bin/env python3
"""Sector breadth: % of a sector's stocks above their 40-day simple moving average.

A sector version of TC2000's T2108 (which covers all NYSE stocks). Members come from
State Street's daily sector-fund holdings; prices are Yahoo daily closes.

  python sector_breadth.py XLC            one sector
  python sector_breadth.py XLC XLK        several
  python sector_breadth.py all            all 11, plus all their stocks combined
  python sector_breadth.py all --json out.json

Standard library only. History applies today's members to past dates.
"""
import datetime as dt, html, io, json, re, sys, time, urllib.parse, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

SECTORS = {'XLK': 'Technology', 'XLV': 'Healthcare', 'XLF': 'Financials', 'XLY': 'Consumer Discretionary',
           'XLP': 'Consumer Staples', 'XLE': 'Energy', 'XLI': 'Industrials', 'XLB': 'Materials',
           'XLU': 'Utilities', 'XLRE': 'Real Estate', 'XLC': 'Communication Services'}
HOLD = 'https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-%s.xlsx'
YAHOO = 'https://query1.finance.yahoo.com/v8/finance/chart/%s?range=2y&interval=1d'


def fetch(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            return urllib.request.urlopen(req, timeout=20).read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def holdings(etf):
    z = zipfile.ZipFile(io.BytesIO(fetch(HOLD % etf.lower())))
    text = lambda x: html.unescape(re.sub('<[^>]+>', '', x))
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        shared = [text(x) for x in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8', 'replace'), re.S)]
    rows = []
    for r in re.findall(r'<row.*?</row>', z.read('xl/worksheets/sheet1.xml').decode('utf-8', 'replace'), re.S):
        vals = []
        for attrs, body in re.findall(r'<c([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            v = re.search(r'<v>(.*?)</v>', body or '')
            vals.append(shared[int(v[1])] if v and 't="s"' in attrs else v[1] if v else text(body or ''))
        rows.append(vals)
    head = next(i for i, r in enumerate(rows) if 'Ticker' in r and 'Weight' in r)  # find it, never assume a row number
    t, w = rows[head].index('Ticker'), rows[head].index('Weight')
    out = {}
    for r in rows[head + 1:]:
        if len(r) > max(t, w) and re.fullmatch(r'[A-Z]{1,5}(\.[A-Z])?', r[t]) and re.fullmatch(r'[\d.]+(E-?\d+)?', r[w]):
            out[r[t]] = float(r[w])
    return out  # cash and futures lines have no plain ticker, so they drop out


def closes(ticker):
    try:
        r = json.loads(fetch(YAHOO % urllib.parse.quote(ticker.replace('.', '-'))))['chart']['result'][0]
        return ticker, {str(dt.datetime.fromtimestamp(s, dt.timezone.utc).date()): c
                        for s, c in zip(r['timestamp'], r['indicators']['quote'][0]['close']) if c}
    except Exception:
        return ticker, {}


def above(series, day, n):
    """True/False if the last close on or before `day` is above its n-day average; None without enough data."""
    dates, vals = series
    i = len(dates)
    while i and dates[i - 1] > day:
        i -= 1
    if i < n or (dt.date.fromisoformat(day) - dt.date.fromisoformat(dates[i - 1])).days > 7:
        return None
    return vals[i - 1] > sum(vals[i - n:i]) / n


def pct(members, data, day, n):
    flags = [f for f in (above(data[t], day, n) for t in members if data[t][0]) if f is not None]
    return (100 * sum(flags) / len(flags), sum(flags), len(flags)) if flags else (float('nan'), 0, 0)


def zone(p):
    return 'overbought' if p >= 70 else 'oversold' if p <= 20 else 'neutral'


def main():
    args = sys.argv[1:]
    out = None
    if '--json' in args:
        i = args.index('--json'); out = args[i + 1]; del args[i:i + 2]
    etfs = [a.upper() for a in args] or ['ALL']
    if 'ALL' in etfs:
        etfs = list(SECTORS)
    bad = [e for e in etfs if e not in SECTORS]
    if bad:
        sys.exit('Unknown sector fund: %s. Use: %s' % (', '.join(bad), ' '.join(SECTORS)))
    with ThreadPoolExecutor(8) as pool:
        members = dict(zip(etfs, pool.map(holdings, etfs)))
        tickers = sorted({t for m in members.values() for t in m})
        raw = dict(pool.map(closes, tickers + ['SPY']))
    data = {t: (sorted(s), [s[d] for d in sorted(s)]) for t, s in raw.items()}
    days = data['SPY'][0]
    missing = [t for t in tickers if not data[t][0]]
    groups = dict(members)
    if len(etfs) == len(SECTORS):
        groups['ALL'] = {t: 0 for t in tickers}
    print('Percent of stocks above their moving average. Last price date: %s' % days[-1])
    print('%-5s %-23s %8s %9s %7s %7s | %6s %6s | %s' % ('Fund', 'Sector', '>40d', 'count', '5d ago', '21d ago', '>50d', '>200d', '40-day zone'))
    res = {}
    for e, m in groups.items():
        now, k, n = pct(m, data, days[-1], 40)
        wk, mo = pct(m, data, days[-6], 40)[0], pct(m, data, days[-22], 40)[0]
        f, l = pct(m, data, days[-1], 50)[0], pct(m, data, days[-1], 200)[0]
        name = SECTORS.get(e, 'All sectors combined')
        res[e] = {'name': name, 'above40': round(now, 1), 'count': k, 'total': n, 'week_ago': round(wk, 1), 'month_ago': round(mo, 1),
                  'above50': round(f, 1), 'above200': round(l, 1), 'zone': zone(now)}
        if out:
            res[e]['history'] = [[d, round(pct(m, data, d, 40)[0], 1)] for d in days[-252:]]
        print('%-5s %-23s %7.0f%% %9s %6.0f%% %6.0f%% | %5.0f%% %5.0f%% | %s' % (e, name, now, '%d/%d' % (k, n), wk, mo, f, l, zone(now)))
    print('5 and 21 trading days ago: %s, %s' % (days[-6], days[-22]))
    if missing:
        print('No price data, left out: ' + ', '.join(missing))
    if out:
        json.dump({'date': days[-1], 'sectors': res}, open(out, 'w'), separators=(',', ':'))


if __name__ == '__main__':
    main()
