"""Connect official snapshots to the existing Material Active map/dashboard shell."""
import html
import json
import re
from pathlib import Path
from collections import Counter
from datetime import datetime, timedelta, timezone

import pandas as pd
from bs4 import BeautifulSoup
from data.official_sources import load_snapshot
from data.reviewed_facts import MAP_CATEGORIES
from data.unreviewed import load_unreviewed
from data.update_monitor import load_report
from dashboard_shell import apply_dashboard_shell
from ui_builder import generate_material_active_html

FACILITIES = Path(__file__).resolve().parent/'data/official/stations.json'


def load_facilities():
    try:
        payload = json.loads(FACILITIES.read_text())
        rows = payload['records']
        for row in rows:
            if not (22.8 < row['lat'] < 24 and 76.8 < row['lon'] < 78):
                raise ValueError('Invalid official facility coordinate')
        return rows
    except (OSError, ValueError, KeyError, TypeError):
        return []


def load_map_references():
    try:
        data=json.loads((FACILITIES.parent/'map_references.json').read_text())
        if data.get('coordinate_kind')!='locality_reference_not_incident':return {}
        rows=data['records']
        for row in rows.values():
            if row['precision']!='locality_reference' or not (23 < row['latitude'] < 23.5 and 77.1 < row['longitude'] < 77.7):
                raise ValueError('Invalid reviewed locality reference')
        return rows
    except (OSError,ValueError,TypeError,KeyError):return {}


def press_html():
    """Reviewed press-reported police figures; entries are hand-verified, never auto-parsed."""
    try:
        rows = ''
        for e in json.loads((FACILITIES.parent/'press_stats.json').read_text())['entries']:
            figs = '; '.join(f"{html.escape(k)} {a:,} to {b:,}" for k, (a, b) in e['figures'].items())
            rows += (f"<li>{html.escape(e['period'])}: {figs}. {html.escape(e['basis'])}: "
                     f"<a class=\"text-primary underline\" href=\"{html.escape(e['link'])}\" target=\"_blank\" rel=\"noopener\">{html.escape(e['outlet'])}, {html.escape(e['published'])}</a>.</li>")
        return f"<p>Press-reported police figures (secondary source, reviewed by hand):</p><ul>{rows}</ul>" if rows else ''
    except (OSError, KeyError, ValueError, TypeError):
        return ''


def load_ncrb():
    try:
        return json.loads((FACILITIES.parent/'ncrb_context.json').read_text())
    except (OSError, ValueError):
        return {}


def ncrb_html():
    """Annual NCRB city totals: the independent fallback when the police feed is stale."""
    try:
        n = json.loads((FACILITIES.parent/'ncrb_context.json').read_text())
        y = n['cases']
        return (f"<p>Annual context, not incidents: NCRB recorded {y['2024']:,} IPC/BNS crimes in Bhopal city in 2024 ({y['2023']:,} in 2023, {y['2022']:,} in 2022), "
                f"a rate of {n['crime_rate_2024']} per lakh and a {n['chargesheeting_rate_2024']}% chargesheeting rate. "
                f"Source: <a class=\"text-primary underline\" href=\"{html.escape(n['source_url'])}\" target=\"_blank\" rel=\"noopener\">{html.escape(n['source'])}</a>.</p>")
    except (OSError, KeyError, ValueError):
        return ''


def human_time(value):
    """Format an ISO timestamp for readers, in Bhopal's time zone."""
    try:
        moment = datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=5, minutes=30)))
    except (TypeError, ValueError):
        return 'Unavailable'
    return f"{moment.day} {moment:%b %Y}, {moment:%I:%M %p} IST".replace(', 0', ', ', 1)


# Tailwind's Material role names resolve to the DESIGN.md tokens, so existing utilities follow the theme.
DESIGN_TOKEN_MAP = {
    'background':'canvas','surface':'canvas','surface-dim':'canvas','surface-container-lowest':'canvas',
    'surface-container-low':'surface','surface-container':'surface-2','surface-variant':'surface-2',
    'surface-container-high':'surface-3','surface-container-highest':'surface-3','surface-bright':'surface-3',
    'on-background':'ink','on-surface':'ink','on-surface-variant':'ink-2','outline':'ink-3','outline-variant':'hairline',
    'primary':'accent','primary-container':'accent','surface-tint':'accent','on-primary':'on-accent','on-primary-container':'on-accent',
    'tertiary':'positive','tertiary-fixed-dim':'positive',
    'secondary':'ink-2','secondary-fixed-dim':'ink-2','secondary-container':'surface-2','on-secondary-container':'ink','on-secondary':'ink',
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')


def generate_dashboard(payload=None):
    payload = load_snapshot() if payload is None else payload
    rows = payload['records']
    map_references = load_map_references()
    facilities = load_facilities()
    # The legacy engines receive no fabricated incident rows, and none of the AI engines run.
    empty = pd.DataFrame(columns=['neighborhood','category','offense_type','severity'])
    page = generate_material_active_html(empty, pd.DataFrame(),
        refresh_date=human_time(payload.get('retrieved_at')),
        ingestion_metadata={'status':'Official Bhopal Police publications · historical snapshot' if rows else 'Data unavailable · no synthetic fallback','is_live':False},
        validation_report={'quality_score':100 if rows else 0,'valid_records':len(rows),'dropped_records':0},
        temporal_metrics={}, model_results={'metrics':{'r2':0},'sector_predictions':[], 'feature_importances':{}},
        anomalies=[], hotspots=[], xai_insights={'executive_summary':{'title':'Official source coverage','key_factors':[], 'recommendation':'Coverage is selected; publication counts are not incident counts.','confidence_pct':0}},
        police_stations=facilities, safe_corridors=[])
    records = []
    for r in rows:
        facts = r['reviewed_facts']
        reference = map_references.get(facts['locality'])
        occurrence = facts['occurrence']
        kind = occurrence['kind'] if occurrence['kind'] in ('exact','window','conflicting') else 'unknown'
        records.append(dict(id=f"BHP-PUB-{r['source_post_id']}", lat=None, lon=None,
            neighborhood=facts['locality'] or '', map_reference=reference, map_categories=MAP_CATEGORIES[r['source_post_id']], reporting_unit=r['reporting_unit'],
            category=r['category'], subtype=r['summary'], time_of_day=kind,
            date=r['publication_date'], incident_date=occurrence['date'],
            occurrence_time=occurrence['time'], occurrence_start=occurrence['start'],
            occurrence_end=occurrence['end'], occurrence_label=occurrence['label'],
            legal_basis=facts['legal_basis'] or 'Not specified in this publication',
            source_notes=facts['notes'], severity=None, status='Official publication',
            nearest_ps='', dist_km=None, source_url=r['source_url'], source_sha256=r['source_sha256'],
            related_case_group=r['related_case_group']))
    for r in (load_unreviewed() if rows else []):  # a failed reviewed snapshot still shows the empty state
        # No coordinates, locality or time: these appear in lists and filters, never as map pins.
        records.append(dict(id=f"BHP-PUB-{r['source_post_id']}", lat=None, lon=None, neighborhood='', map_reference=None,
            map_categories=r['map_categories'], reporting_unit=r['reporting_unit'], category=r['category'], subtype=r['title'],
            time_of_day='unknown', date=r['publication_date'], incident_date=None, occurrence_time=None, occurrence_start=None,
            occurrence_end=None, occurrence_label='Not reviewed', legal_basis='Not reviewed',
            source_notes='NOT REVIEWED: category was assigned automatically from the post text and may be wrong. Open the source to verify.',
            severity=None, status='Not reviewed', nearest_ps='', dist_km=None, source_url=r['source_url'],
            source_sha256=None, related_case_group=None))
    page = page.replace('const ALL_CRIMES = [];', 'const ALL_CRIMES = '+_json(records)+';')
    # Graph coordinates are layout positions, explicitly not geographic locations.
    units = sorted({r['neighborhood'] for r in records if r['neighborhood']})
    colors = ['#fca5a5','#c084fc','#f43f5e','#34d399','#fbbf24','#fb7185']
    nodes = [dict(name=name,lat=45-i*16,lon=-55+i*24,color=colors[i%6],count=0,dominant='Unknown',avgSev='Unknown') for i,name in enumerate(units)]
    page = re.sub(r'const SPHERE_SECTORS = \[.*?\];', lambda m:'const SPHERE_SECTORS = '+_json(nodes)+';', page, flags=re.S)
    page = re.sub(r'const SPHERE_CHORDS = \[.*?\];', 'const SPHERE_CHORDS = [];', page, flags=re.S)
    page = page.replace('`${found.count} Cases (${pct}% of selection)`','`${found.count} publications (${pct}% of selection)`')
    page = page.replace('`${sec.count} cases`','`${sec.count} publications`')
    page = page.replace('`Avg Severity: Lv ${found.avgSev}/5`', "'Numeric severity is not published; see source evidence below'")
    page = page.replace("document.getElementById('telemetry-node-count').innerText = currentFiltered.length;", "document.getElementById('telemetry-node-count').innerText = currentFiltered.filter(c => Number.isFinite(c.lat) && Number.isFinite(c.lon)).length;")
    page = page.replace("'Zone: All Bhopal' : ('Zone: ' + zone)", "'Area: All Bhopal' : ('Area: ' + zone)")
    particle_start = page.index('  const AMBIENT_PARTICLES =')
    particle_end = page.index('  function initSphericalGraph', particle_start)
    page = page[:particle_start] + '  const AMBIENT_PARTICLES = [];\n' + page[particle_end:]
    page = page.replace('maxClusterRadius: 45,', 'maxClusterRadius: 30, disableClusteringAtZoom: 1,')
    page = page.replace("let currentDateRange = '90';", "let currentDateRange = 'ALL';")
    # Station markers are not incidents; start with them hidden so report pins in the chosen categories stand out.
    for old, repl in (("let showPolice = true;", "let showPolice = false;"), ('<input checked id="overlay-police-chk"', '<input id="overlay-police-chk"')):
        assert page.count(old) == 1, old
        page = page.replace(old, repl)
    # "Last N days" counts back from today, not from the newest record, so stale data cannot pass as recent.
    for old, repl in (
        ("cutoffTime = maxTime - (days", "cutoffTime = Date.now() - (days"),
        ("currentDateRange = val;\n    const sub = document.getElementById('card1-range-subtitle');",
         "currentDateRange = val;\n    const note = document.getElementById('range-pending-note'); if (note) note.textContent = pendingNote(val);\n    const sub = document.getElementById('card1-range-subtitle');")):
        assert page.count(old) == 1, old
        page = page.replace(old, repl)
    page = page.replace("let currentDateRange = 'ALL';", "let currentDateRange = 'ALL';\n  const NCRB_SERIES = " + _json(load_ncrb().get('series', {})) + ";", 1)
    page = page.replace("let currentDateRange = 'ALL';", "let currentDateRange = 'ALL';\n"
        "  function pendingNote(val) {\n    const from = val === 'ALL' ? 0 : Date.now() - parseInt(val, 10) * 864e5;\n"
        "    const inWindow = ALL_CRIMES.filter(c => c.date && new Date(c.date).getTime() >= from);\n"
        "    const n = inWindow.filter(c => c.status === 'Not reviewed').length;\n"
        "    return `${inWindow.length} posts in this window; ${n} not reviewed (category assigned automatically).`;\n  }", 1)
    page = page.replace("const matchCat = currentCategory === 'ALL' || c.category === currentCategory;", "const matchCat = currentCategory === 'ALL' || c.category === currentCategory || c.map_categories.includes(currentCategory.replace('map:', ''));")
    soup = BeautifulSoup(page,'html.parser')
    def fragment(markup): return BeautifulSoup(markup,'html.parser')
    def set_content(node, markup):
        if node:
            node.clear()
            node.append(fragment(markup))
    def text_replace(old,new):
        for text in list(soup.find_all(string=lambda s: s and s.strip()==old)):
            if text.parent.name not in ('script','style'): text.replace_with(new)
    for old,new in {
        '3D City Safety Distribution':'3D Publication Distribution',
        'Interactive 3D view showing crime levels and safety across 9 areas in Bhopal. Drag to rotate the globe.':'Reviewed posts by the locality they name; unreviewed posts name no locality. Police units are left out. Drag to rotate. Positions are chart layout only, not places on a map.',
        'Highest Crime Area':'Most represented source locality',
        'Crime Breakdown by Type':'Publication categories','4 IPC Categories':'Source categories · unreviewed posts are auto-categorised',
        'Area Safety Balance Index':'Coverage limitations', 'Spread score across 9 Bhopal areas':'Selected publications; not a measure of safety',
        'Balanced Distribution':'Not a count of all crime in the city',
        'Crime Trends & Area Breakdown':'Source Trends & Locality Breakdown',
        'Crime counts by area, time of day, and severity — all charts update automatically when you change filters.':'Counts include every published police post; posts marked Not reviewed were categorised automatically. Exact times, time windows and unknown times are counted separately. No severity score is assigned.',
        'Crime Records':'Records',
        'Sector / Locality':'Reporting unit','Date':'Published date',
        'Automated 24h rolling cache':'Reviewed official snapshot; explicit refresh',
        '80% Accurate':'Not yet validated',
        '10 PS':f'{len(facilities)} facilities', '3 Routes':'Awaiting source', '9 Areas':'Awaiting data',
        '0 alerts':'Awaiting data','0 areas':'Awaiting data',
        '10 PS • 3 Corridors • 9 AI Halos • 0 Hotspots':f'{len(facilities)} published facilities · incident layers await data',
        'Bhopal Area Safety Ratings':'Locality coverage · risk scores unavailable',
        'Crime Incident Records':'Official source reports',
        'Reported crime incidents across Bhopal. Tap any row to see it on the map.':'Reviewed police posts. Open the official source for details. Coordinates the source does not give are left blank.',
        'Tap any record to see its exact location on the map':'Links open the official post. The police unit that reported a case is not its location.',
        'Quality: 100% Validated':'Schema checked · coverage incomplete',
        'Area':'Source locality', 'Date Range':'Publication date range', 'Time of Day':'Occurrence-time evidence',
        'Safe Corridor':'Unverified corridor layer',
        'Loading crime data...':'Loading official sources and map...',
        'Marker Cluster':'Reported locality pins',
        'Incidents Rendered':'Locality reference pins',

    }.items(): text_replace(old,new)
    update_report = load_report()
    checked_at = payload.get('retrieved_at') or ''
    pending = len(update_report['pending_review']) if update_report else None
    try:
        age_days = (datetime.now(timezone.utc) - datetime.fromisoformat(checked_at)).days
    except ValueError:
        age_days = None
    stale = age_days is None or age_days > 3
    freshness = (f'Live police feed last refreshed {html.escape(human_time(checked_at))}; showing the last verified snapshot and NCRB annual statistics.'
                 if stale else f'Official source checked daily. Last refresh: {html.escape(human_time(checked_at))}.')
    status = fragment(f'<div id="official-update-status" role="status" data-checked-at="{html.escape(checked_at,quote=True)}" class="px-4 py-3 rounded-2xl bg-surface-container border border-white/10 text-xs">{freshness} '+(f'{pending} public posts are waiting for review.' if pending is not None else 'Discovery status unavailable.')+'</div>')
    soup.find('header').insert_after(status)
    range_select = soup.find(id='date-range-filter-select')
    for option in range_select.find_all('option'):
        option.attrs.pop('selected', None)
    range_select.find('option', value='ALL')['selected'] = 'selected'
    range_select.insert_after(fragment('<p id="range-pending-note" class="text-[10px] text-on-surface-variant mt-1"></p>'))
    for badge in soup.find_all('span',string='M3 AI'): badge.decompose()
    subtitle = soup.find(string='Bhopal Crime & Safety Intelligence Portal')
    if subtitle: subtitle.replace_with('Reviewed official publications')
    for chip in soup.find_all('span',string=lambda s:s and s.startswith('Bhopal Grid:')): chip.decompose()
    soup.title.string = 'Bhopal Safety Intelligence'
    soup.find('meta',attrs={'name':'viewport'})['content'] = 'width=device-width, initial-scale=1.0'
    icons = soup.find('link',href=lambda h:h and 'Material+Symbols' in h)
    icons['href'] = icons['href'].replace('display=swap','display=block')
    roboto = soup.find('link',href=lambda h:h and 'Roboto+Flex' in h)
    if roboto: roboto.decompose()
    tokens = soup.new_tag('script',id='design-tokens')
    tokens.string = 'Object.assign(tailwind.config.theme.extend.colors,'+_json({k:f'rgb(var(--{v}) / <alpha-value>)' for k,v in DESIGN_TOKEN_MAP.items()})+');'
    soup.find(id='tailwind-config').insert_after(tokens)
    graph=soup.find(id='spherical-distribution-card')
    located=sum(bool(r['neighborhood']) for r in records)
    if graph: graph.insert(0,fragment(f'<p id="source-locality-coverage" class="text-xs text-on-surface-variant mb-2">{located} of {len(records)} publications have a source-named locality; {len(records)-located} unlocated publication(s) are excluded from area nodes. Percentages use all selected publications.</p>'))
    # Keep the original five panes and navigation; unsupported analytics explain exactly what is missing.
    for ident,title,detail,target in [
        ('ai-risk','AI Risk Signals','Two views: the nine-year official trend (NCRB), and recent police posts compared window against window. Windows are at least one month. These are signals from counts, not predictions. No production model or accuracy claim is available. Unreviewed posts are categorised by keywords.','risk-signals'),
        ('hotspots','Hotspots','Police units that published the most crime-related posts in the current selection. This shows where police reported acting, not where crimes happened; no incident coordinates are published.','unit-hotspots')]:
        pane=soup.find(id='tab-pane-'+ident)
        set_content(pane, f'<h2 class="text-xl font-bold">{title}</h2><div class="p-5 rounded-2xl bg-surface-container border border-white/10"><p class="text-sm mb-3 text-on-surface-variant">{detail}</p><div id="{target}"></div></div>')
        if ident == 'ai-risk':
            pane.find(id='risk-signals').insert_before(fragment('<div><h3 class="font-bold mb-2">Nine-year trend · NCRB</h3><div id="risk-annual" class="mb-4"></div>'
                '<h3 class="font-bold mb-2">Recent police posts</h3><label class="text-xs text-on-surface-variant">Compare the last <select id="risk-window" aria-label="Comparison window in days" onchange="officialRiskSignals()" class="rounded-lg bg-surface-container text-on-surface text-xs px-2 py-1 border border-white/10"><option value="30">30 days</option><option value="60">60 days</option><option value="90" selected>90 days</option><option value="180">180 days</option></select> with the same length before.</label></div>'))
    sources=soup.find(id='tab-pane-sources')
    def src_card(title, body):
        return ('<section class="src-card p-4 rounded-2xl bg-surface-container border border-white/10 mb-3">'
                f'<h3 class="font-bold mb-2">{title}</h3><div class="text-sm leading-relaxed">{body}</div></section>')
    def src_link(url, text):
        return f'<a class="text-primary underline" target="_blank" rel="noopener noreferrer" href="{html.escape(url,quote=True)}">{html.escape(text)}</a>'
    unreviewed = load_unreviewed() if rows else []
    reviewed_items = ''.join(
        f"<li>{src_link(r['source_url'], '#%s · %s · %s' % (r['source_post_id'], r['publication_date'], r['reporting_unit']))}</li>" for r in rows)
    unreviewed_items = ''.join(
        f"<li>{src_link(r['source_url'], '%s · %s' % (r['publication_date'], r['title'][:90]))}</li>" for r in unreviewed)
    ncrb, press = ncrb_html(), press_html()
    set_content(sources, '<h2 class="text-xl font-bold mb-3">Data Sources &amp; Quality</h2>'
        + src_card('Police posts', f"<p>{len(rows) + len(unreviewed)} posts from the {src_link('https://bhopal.mppolice.gov.in/', 'Bhopal Police site')}: "
            f"{len(rows)} reviewed by hand and {len(unreviewed)} not reviewed (category assigned automatically from the post text). "
            f"Last refresh: {html.escape(human_time(payload.get('retrieved_at')))}.</p>"
            "<p>Posts are historical records, not a complete crime register. Missing data never means zero crime.</p>")
        + (src_card('Annual official statistics', ncrb) if ncrb else '')
        + (src_card('Press-reported figures', press) if press else '')
        + src_card('Police facilities', f"<p>{len(facilities)} public police facilities from the map embedded by {src_link('https://bhopal.mppolice.gov.in/', 'Bhopal Police')}. "
            "Markers are not incident locations, and some facilities lie outside the urban commissionerate.</p>"
            f"<p>Contacts: {src_link('https://bhopal.mppolice.gov.in/contact/', 'official directory')}. Safe-corridor claims have no verified source and are not drawn.</p>")
        + src_card(f'Reviewed posts ({len(rows)})', f'<ul>{reviewed_items}</ul>')
        + src_card(f'Not-reviewed posts ({len(unreviewed)})',
            '<details><summary class="cursor-pointer">Show list</summary><p class="my-2 text-xs">Shown in lists and charts but never as map pins. Locality, category and occurrence facts are unverified.</p>'
            f'<ul class="src-scroll">{unreviewed_items}</ul></details>'))
    # Replace the four existing analytical card contents, retaining their layout and shapes.
    charts=soup.find(id='sector-bar-container')
    if charts:
        card=charts.find_parent(class_=lambda v:v and 'rounded-[24px]' in v)
        set_content(card,'<h3 class="font-bold mb-3">Publications by source-named locality</h3><div id="sector-bar-container"></div>')
    for marker,title,detail in [
        ('chart2-day-pct','Time of occurrence · source evidence','Event times are in IST. Publication dates do not determine event times, so unknown and conflicting times stay listed.'),
        ('sev-count-2','Incident severity · source evidence','Police reports give no severity score. The legal sections they cite are listed below and are not turned into a rating.'),
        ('modalities-container','Publication categories','')]:
        node=soup.find(id=marker)
        if node:
            card=node.find_parent(class_=lambda v:v and 'rounded-[24px]' in v)
            content_id = {'chart2-day-pct':'occurrence-evidence','sev-count-2':'severity-evidence','modalities-container':'modalities-container'}[marker]
            set_content(card,f'<h3 class="font-bold mb-3">{title}</h3><p class="text-sm text-on-surface-variant">{detail}</p><div id="{content_id}" class="mt-3"></div>')
    # Source cards have unequal content lengths; never stretch/distribute their children.
    chart_card = soup.find(id='sector-bar-container').parent
    chart_grid = chart_card.parent
    chart_grid['class'].append('official-analytics-grid')
    # Keep the compact summaries together, followed by the detailed source evidence.
    category_card = soup.find(id='modalities-container').parent.extract()
    chart_card.insert_after(category_card)
    monthly_card = fragment('<div><h3 class="font-bold mb-3">Posts per month</h3><p class="text-sm text-on-surface-variant">By publication date, last 12 months in the current selection. Counts include posts marked Not reviewed.</p><div id="monthly-container" class="mt-3"></div></div>').div
    monthly_card['class'] = category_card.get('class', [])
    category_card.insert_after(monthly_card)
    for ident in ['sector-bar-container','occurrence-evidence','severity-evidence','modalities-container']:
        card = soup.find(id=ident).parent
        card['class'] = [c for c in card.get('class',[]) if c != 'justify-between'] + ['official-analytics-card']
    style = soup.new_tag('style')
    style.string = """
    .official-analytics-grid{align-items:start}
    .official-analytics-card{justify-content:flex-start;min-width:0}
    .official-bar-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(48px,1fr) 2ch;gap:10px;align-items:center;padding:7px 0;font-size:12px}
    .src-card p{margin:0 0 8px}.src-card p:last-child{margin:0}.src-card ul{list-style:none;padding:0;margin:0;font-size:12px}.src-card li{padding:4px 0;overflow-wrap:anywhere}.src-scroll{max-height:320px;overflow:auto}
    .official-bar-label{text-align:left;overflow-wrap:anywhere;line-height:1.4}
    .official-bar-track{height:8px;border-radius:999px;background:rgba(125,150,180,.18);overflow:hidden}
    .official-bar-fill{height:100%;border-radius:999px;background:#0284c7;min-width:4px}
    .official-report-pin{background:transparent;border:0}
    .official-report-pin span{display:flex;align-items:center;justify-content:center;width:30px;height:30px;background:var(--pin-color);color:#fff;border:3px solid white;border-radius:50% 50% 50% 0;transform:rotate(-45deg);box-shadow:0 2px 7px #0008}
    .official-report-pin b{transform:rotate(45deg);font:700 12px sans-serif}
    .official-report-tooltip{font-size:11px;font-weight:600}
    """
    soup.head.append(style)
    design_style = soup.new_tag('style',id='design-system')
    design_style.string = (Path(__file__).resolve().parent/'static/design-system.css').read_text()
    soup.head.append(design_style)
    # The sector risk table stays in place as a coverage table, with no invented score.
    heading=soup.find(string=lambda s:s and 'Sector Safety' in s)
    if heading: heading.replace_with('Locality coverage · risk scores unavailable')
    risk_table=soup.find(id='tab-pane-analytics').find('table')
    if risk_table:
        set_content(risk_table,'<thead><tr><th class="p-3 text-left">Source locality</th><th class="p-3">Source publications</th><th class="p-3">Risk score</th></tr></thead><tbody id="official-coverage-body"></tbody>')
    table=soup.find(id='records-table-body').find_parent('table')
    set_content(table.find('thead'),'<tr>'+''.join('<th class="py-2 px-3 text-left">'+x+'</th>' for x in ['Publication ID','Published date','Source locality','Reporting police unit','Category','Occurrence / action time (IST)','Reported legal basis','Official source'])+'</tr>')
    notice=fragment('<div id="official-map-coverage" class="px-4 py-3 rounded-2xl bg-surface-container border border-white/10 text-xs">Real police facilities are mapped below. These are not crime locations. Crime/report pins use published locality reference points and link to official evidence. They are approximate area references, not incident GPS. Related reports share one pin. Women’s safety includes an unlocated source report; vandalism has no verified records loaded. Coverage is incomplete.</div>')
    soup.find(id='map-frame-container').append(notice)
    legend=soup.find(id='leaflet-map').find_parent(class_=lambda v:v and 'rounded-[24px]' in v)
    legend.insert(0,fragment('<div id="map-category-controls" class="flex flex-wrap gap-2 text-xs mb-3">'+''.join(f'<label class="px-2 py-1 rounded-full border border-white/10"><input type="checkbox" checked id="map-category-{key}" onchange="toggleMapCategory(\'{key}\',this.checked)"> {label} <span id="map-count-{key}"></span></label>' for key,label in [('property','Property'),('assault','Assault'),('women','Women’s safety'),('vandalism','Vandalism'),('other','Other official reports')])+'</div>'))
    date_select=soup.find(id='date-range-filter-select')
    for option in date_select.find_all('option'):
        option.attrs.pop('selected',None)
        if option.get('value')=='ALL': option['selected']=''
    for ident in ['overlay-corridors-chk','overlay-aizones-chk','overlay-anomalies-chk','overlay-hotspots-chk']:
        node=soup.find(id=ident)
        if node: node.attrs.pop('checked',None)
    for selector in ['#sev-slider']:
        node=soup.select_one(selector)
        if node:
            node['disabled']='';node['title']='The source publishes no numeric severity score; reported legal sections are shown in the severity panel'
    set_content(soup.find(id='sev-slider-val'),'No official score')
    time_button=soup.find(id='time-btn-all')
    if time_button:
        set_content(time_button.parent, ''.join(f'<button type="button" data-time-kind="{key}" id="time-btn-{key.lower()}" onclick="setTimeFilter(\'{key}\')" class="py-1 px-2 rounded-full text-xs">{label}</button>' for key,label in [('ALL','All'),('exact','Exact time'),('window','Window'),('unknown','Not stated'),('conflicting','Conflicting')]))

    search=soup.find(id='global-search-input')
    if search: search['placeholder']='Search publications, localities or categories...'
    # Publication filters use the actual source vocabulary, not the old four generated categories.
    for ident,options in [('cat-filter-select',sorted({r['category'] for r in records})),('zone-filter-select',units)]:
        select=soup.find(id=ident)
        set_content(select,'<option value="ALL">All '+('categories' if ident.startswith('cat') else 'source localities')+'</option>'+''.join(f'<option value="{html.escape(v,quote=True)}">{html.escape(v)}</option>' for v in options))
    categories=soup.find(id='cat-filter-select')
    for key,label in [('property','Property (all source tags)'),('assault','Assault'),('women','Women’s / girls’ safety'),('vandalism','Vandalism — 0 loaded')]:
        categories.append(fragment(f'<option value="map:{key}">{label}</option>'))
    for ident in ['sphere-entropy-score','metric-avg-sev']:
        set_content(soup.find(id=ident),'Unavailable')
    map_header=soup.find(id='map-frame-container').find('button',attrs={'title':'Center on Bhopal'}).parent
    center_icon=soup.find('button',attrs={'title':'Center on Bhopal'}).find('span')
    center_icon.string='center_focus_strong'
    map_header.insert(0,fragment('<button id="fit-report-pins" type="button" onclick="fitReportPins()" class="rounded-full bg-primary-container text-on-primary-container text-xs px-3 py-1">Show all report pins</button>'))
    # Keep legacy JS and the map engine. Replace only the data-specific render functions.
    script=soup.new_tag('script')
    script.string=(Path(__file__).resolve().parent/'static/official-dashboard.js').read_text()
    soup.body.append(script)
    apply_dashboard_shell(soup,len(records),len(facilities),pending)
    motion = soup.new_tag('script',id='design-motion')
    motion.string = (Path(__file__).resolve().parent/'static/design-motion.js').read_text()
    soup.body.append(motion)
    for legacy_script in soup.find_all('script'):
        if legacy_script.string and '// Nightly Auto-Refresh:' in legacy_script.string:
            legacy_script.string = legacy_script.string[:legacy_script.string.index('// Nightly Auto-Refresh:')]
    return str(soup)
