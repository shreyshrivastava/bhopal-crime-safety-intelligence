"""Refresh validated publications and discover public posts awaiting review."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data.press_monitor import check_press
from data.unreviewed import refresh_unreviewed
from data.update_monitor import refresh_all

if __name__ == '__main__':
    # Press check first and never fatal, so a police-site outage cannot hide it (and vice versa).
    press = check_press()
    print(f"Press feeds: {len(press['candidates'])} stories flagged, failed: {press['failed_feeds'] or 'none'}.")
    report = refresh_all()
    print(f"Official source checked at {report['checked_at']}; "
          f"{report['indexed_publications']} indexed, {len(report['pending_review'])} awaiting review.")
    print(f"{len(refresh_unreviewed()['records'])} unreviewed posts categorised.")
