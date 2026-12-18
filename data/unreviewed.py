"""Every public police post not yet hand-reviewed, auto-categorised from its text and always labelled 'Not reviewed'."""
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from .official_sources import API, REVIEWED, ROOT, official_get
from .update_monitor import write_json

PATH = ROOT / 'unreviewed_posts.json'
# First match wins, most serious first. shortcut: keyword rules misfile some posts, hence the label; upgrade by reviewing the post.
RULES = (
    ('Women Safety Concerns', ['women'], r'दुष्कर्म|बलात्कार|छेड़छाड़|छेड़खानी|अपहरण|दहेज|घरेलू हिंसा|नाबालिग'),
    ('Violent Assault', ['assault'], r'हत्या|मारपीट|चाकू|जानलेवा|हमला|गोली'),
    ('Property crime', ['property'], r'चोरी|लूट|नकबजनी|धोखाधड़ी|ठगी|स्नैचिंग|वाहन चोर|साइबर'),
    ('Vandalism', ['vandalism'], r'तोड़फोड़|आगजनी|क्षतिग्रस्त'),
    ('Narcotics enforcement', ['other'], r'ड्रग|गांजा|एमडी|मादक|नशा|अफीम|स्मैक|चरस'),
    ('Excise enforcement', ['other'], r'आबकारी|शराब'),
    ('Weapons enforcement', ['other'], r'कट्टा|हथियार|पिस्टल|कारतूस'),
    ('Other police action', ['other'], r'गिरफ्तार|आरोपी|कार्यवाही|कार्रवाई|कार्रवाही|बरामद|जुआ|सट्टा|फरार|वारदात'),
)
NON_CRIME = 'Non-crime police update'


def classify(title, body=''):
    # Title decides first; body only breaks ties for headlines that name no offence.
    for text in (title, body):
        for category, map_categories, pattern in RULES:
            if re.search(pattern, text):
                return category, map_categories
    return NON_CRIME, []


# Hindi spellings (nasal dots, nukta and spaces ignored) -> one English name, so the dashboard shows a single language.
THANAS = {
    'Nishatpura': ['निशातपुरा'], 'Shahjahanabad': ['शाहजहाँनाबाद', 'शाहजहानाबाद', 'शाहजहांनाबाद'], 'Aishbagh': ['ऐशबाग'],
    'Kotwali': ['कोतवाली'], 'Kohefiza': ['कोहेफिजा'], 'Bagsewaniya': ['बागसेवनिया'], 'Kajlikheda': ['कजलीखेड़ा', 'कजलीखेडा'],
    'Gautam Nagar': ['गौतम नगर'], 'Ayodhya Nagar': ['अयोध्या नगर', 'अयोध्यानगर'], 'Govindpura': ['गोविंदपुरा', 'गोविन्दपुरा'],
    'Kamla Nagar': ['कमला नगर', 'कमलानगर'], 'Ratibad': ['रातीबड़', 'रातीबड', 'रातीबढ़'], 'Piplani': ['पिपलानी'],
    'Hanumanganj': ['हनुमानगंज'], 'Chhola': ['छोला'], 'Arera Hills': ['अरेरा हिल्स', 'अरेराहिल्स'], 'Kolar Road': ['कोलार रोड', 'कोलाररोड'],
    'Gandhi Nagar': ['गाँधी नगर'], 'Berasia': ['बैरसिया'], 'Arya Nagar': ['आर्य नगर'], 'MP Nagar': ['एम.पी. नगर', 'एमपी नगर'],
    'Ashoka Garden': ['अशोकागार्डन', 'अशोका'], 'Jahangirabad': ['जहाँगीराबाद'], 'Sukhi Sewaniya': ['सुखीसेवनिया'],
    'Misrod': ['मिसरोद'], 'Shahpura': ['शाहपुरा'], 'Chunabhatti': ['चूनाभट्टी'], 'Habibganj': ['हबीबगंज'], 'Kantaphod': ['काँटाफोड़'],
    'TT Nagar': ['टीटी नगर'], 'Mangalwara': ['मंगलवारा'], 'Katara Hills': ['कटाराहिल्स'], 'Bhopal Crime Branch': ['क्राइम ब्रांच'],
}


def _key(text):
    return re.sub(r'[ंँ़\s.]', '', text)


LOOKUP = {_key(hindi): english for english, variants in THANAS.items() for hindi in variants}


def unit_from(*texts):
    """First 'थाना X' in the title, then the body, as an English name; unknown words (not a known thana) count as city-level."""
    for text in texts:
        for match in re.finditer(r'थाना\s+([^\s,:;–\-()]+(?:\s+(?:नगर|हिल्स|रोड|कला))?)', text):
            name = LOOKUP.get(_key(match.group(1)))
            if name:
                return name
    return 'Bhopal Police'


def build_records(posts):
    records = []
    for post in posts:
        post_id, link = post['id'], post['link']
        if type(post_id) is not int or post_id in REVIEWED or post.get('status') != 'publish':
            continue
        if urlparse(link).scheme != 'https' or urlparse(link).hostname != 'bhopal.mppolice.gov.in':
            continue
        title = ' '.join(BeautifulSoup(post['title']['rendered'], 'html.parser').get_text().split())
        body = BeautifulSoup(post['content']['rendered'], 'html.parser').get_text(' ')
        category, map_categories = classify(title, body)
        records.append({'source_post_id': post_id, 'publication_date': post['date'][:10], 'source_url': link,
                        'title': title[:200], 'category': category, 'map_categories': map_categories,
                        'reporting_unit': unit_from(title, body)})
    return records


def refresh_unreviewed(path=PATH, get=official_get):
    posts = []
    for page in range(1, 6):
        response = get(API, params={'per_page': 100, 'page': page, 'orderby': 'date', 'order': 'desc',
                                    '_fields': 'id,date,link,status,title,content'}, timeout=30, allow_redirects=False)
        response.raise_for_status()
        posts += response.json()
        if page >= int(response.headers.get('X-WP-TotalPages', '0')):
            payload = {'checked_at': datetime.now(timezone.utc).isoformat(), 'records': build_records(posts)}
            write_json(path, payload)
            return payload
    raise ValueError('Incomplete public index')


def load_unreviewed(path=PATH):
    import json
    try:
        return [r for r in json.loads(path.read_text())['records']
                if type(r['source_post_id']) is int and r['source_post_id'] not in REVIEWED
                and urlparse(r['source_url']).hostname == 'bhopal.mppolice.gov.in']
    except (OSError, ValueError, KeyError, TypeError):
        return []
