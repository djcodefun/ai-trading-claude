#!/usr/bin/env python3
"""Sector fund flows, calculated from State Street's daily shares outstanding.

Net flow for a day = change in shares outstanding x that day's NAV, in $ millions.

  python sector_flows.py XLB          one sector
  python sector_flows.py all          all 11
  python sector_flows.py all --json out.json

Uses sector_breadth.py from the same folder. Standard library only.
"""
import datetime as dt, html, io, json, re, sys, zipfile
from concurrent.futures import ThreadPoolExecutor
from sector_breadth import SECTORS, fetch

URL = 'https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-%s.xlsx'


def history(etf):
    """[(date, nav, shares, net assets)], oldest first."""
    z = zipfile.ZipFile(io.BytesIO(fetch(URL % etf.lower())))
    text = lambda x: html.unescape(re.sub('<[^>]+>', '', x or ''))
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        shared = [text(x) for x in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8', 'replace'), re.S)]
    rows = []
    for r in re.findall(r'<row.*?</row>', z.read('xl/worksheets/sheet1.xml').decode('utf-8', 'replace'), re.S):
        vals = []
        for attrs, body in re.findall(r'<c([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            v = re.search(r'<v>(.*?)</v>', body or '')
            vals.append(shared[int(v[1])] if v and 't="s"' in attrs else v[1] if v else text(body))
        rows.append(vals)
    head = next(i for i, r in enumerate(rows) if 'Date' in r and 'NAV' in r and 'Shares Outstanding' in r)
    cols = [rows[head].index(c) for c in ('Date', 'NAV', 'Shares Outstanding', 'Total Net Assets')]
    out = []
    for r in rows[head + 1:]:
        try:
            day = str(dt.datetime.strptime(r[cols[0]], '%d-%b-%Y').date())
            nav, sh, aum = (float(r[c].replace(',', '')) for c in cols[1:])
        except (ValueError, IndexError):
            continue
        if nav > 0 and sh > 0:
            out.append((day, nav, sh, aum))
    return sorted(out)


def flows(hist):
    out = []
    for a, b in zip(hist, hist[1:]):
        prev, k = a[2], a[1] / b[1]
        if k > 1.4 or k < 0.7:  # NAV jumped: a share split, so restate the earlier share count
            prev *= round(k) if k > 1 else 1 / round(1 / k)
        out.append((b[0], (b[2] - prev) * b[1] / 1e6))
    return out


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
    with ThreadPoolExecutor(6) as pool:
        hist = dict(zip(etfs, pool.map(history, etfs)))
    res = {}
    print('Net fund flows, $ millions (shares outstanding x NAV, State Street)')
    print('%-5s %-23s %8s %8s %8s %8s | %6s | %s' % ('Fund', 'Sector', '5 days', '21 days', '63 days', 'YTD', '21d %', 'largest day in the 21'))
    for e in etfs:
        h, fl = hist[e], flows(hist[e])
        s = lambda n: sum(v for _, v in fl[-n:])
        ytd = sum(v for d, v in fl if d[:4] == h[-1][0][:4])
        big = max(fl[-21:], key=lambda x: abs(x[1]))
        res[e] = {'name': SECTORS[e], 'last': h[-1][0], 'd5': round(s(5)), 'd21': round(s(21)), 'd63': round(s(63)), 'ytd': round(ytd),
                  'aum': round(h[-1][3] / 1e6), 'pct21': round(1e8 * s(21) / h[-1][3], 1), 'largest': [big[0], round(big[1])]}
        if out:
            res[e]['daily'] = [[d, round(v, 1)] for d, v in fl[-252:]]
        print('%-5s %-23s %+8.0f %+8.0f %+8.0f %+8.0f | %+5.1f%% | %s %+.0f' % (e, SECTORS[e], s(5), s(21), s(63), ytd, res[e]['pct21'], big[0], big[1]))
    h = hist[etfs[0]]
    print('Data through %s. Windows start after %s (5 days), %s (21), %s (63).' % (h[-1][0], h[-6][0], h[-22][0], h[-64][0]))
    if out:
        json.dump(res, open(out, 'w'), separators=(',', ':'))


if __name__ == '__main__':
    main()
