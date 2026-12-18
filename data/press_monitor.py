"""Flags Dainik Bhaskar Bhopal stories about crime statistics for human review. Never publishes numbers itself."""
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import requests
from .official_sources import ROOT
from .update_monitor import write_json

PENDING = ROOT / 'press_pending.json'
STATS = ROOT / 'press_stats.json'
# Bhopal city feed (carries the City Bhaskar pages); one feed failing must not block the others.
FEEDS = {'Dainik Bhaskar': 'https://www.bhaskar.com/rss-feed/1700/'}
KEYWORDS = ('अपराध', 'आंकड़', 'क्राइम ग्राफ', 'crime data', 'crime graph', 'crime rate')
UA = {'User-Agent': 'bhopal-safety-dashboard-feedcheck (headline and link check, once a day)'}


def parse_feed(xml_text, outlet):
    rows = []
    for item in ET.fromstring(xml_text).findall('.//item'):
        title = ' '.join((item.findtext('title') or '').split())
        link = (item.findtext('link') or '').strip()
        if link.startswith('https://') and any(k in title.lower() for k in KEYWORDS):
            published = parsedate_to_datetime(item.findtext('pubDate')).astimezone(timezone.utc).date().isoformat()
            rows.append({'outlet': outlet, 'title': title, 'link': link, 'published': published})
    return rows


def check_press(path=PENDING, get=requests.get):
    try:
        known = json.loads(path.read_text())['candidates']
    except (OSError, ValueError, KeyError):
        known = []
    seen = {r['link'] for r in known}
    failed = []
    for outlet, url in FEEDS.items():
        try:
            response = get(url, headers=UA, timeout=20)
            response.raise_for_status()
            for row in parse_feed(response.content, outlet):
                if row['link'] not in seen:
                    seen.add(row['link'])
                    known.append(row)
        except (requests.RequestException, ET.ParseError, ValueError):
            failed.append(outlet)
    known.sort(key=lambda r: r['published'], reverse=True)
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'failed_feeds': failed, 'candidates': known[:200]}
    write_json(path, report)
    return report
