# agent_main.py
import os
import json
import time
import re
from urllib.parse import urljoin, urlparse
from playwright.sync_api import sync_playwright
import psycopg2
from psycopg2.extras import execute_values

# Config via env
POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://postgres:pgsql33@db:5432/etablissements")
SEEDS_FILE = os.getenv("SEEDS_FILE", "seeds.json")
OUTPUT_FILE = os.getenv("OUTPUT_FILE", "datas.json")
MAX_PAGES_PER_SITE = int(os.getenv("MAX_PAGES_PER_SITE", "10"))

CATEGORIES = {
    "filieres": ["fili", "licence", "master", "programme", "parcours", "bts"],
    "admission": ["admission", "inscription", "prérequis", "dossier", "conditions"],
    "frais": ["frais", "tarif", "coût", "prix"],
    "contact": ["contact", "email", "téléphone", "adresse"],
    "diplome": ["diplôme", "certificat", "bachelor", "licence", "master"],
}

def classify_block(text):
    """Retourne la catégorie du texte selon les mots-clés"""
    text_lower = text.lower()
    for cat, keywords in CATEGORIES.items():
        if any(k in text_lower for k in keywords):
            return cat
    return "autre"

def classify_blocks(blocks):
    """
    Prend une liste de textes (blocs extraits) et retourne un dict
    classé par catégorie.
    """
    results = {cat: [] for cat in CATEGORIES.keys()}
    results["autre"] = []

    for block in blocks:
        cat = classify_block(block)
        results[cat].append(block)

    return results

def connect_db(dsn=POSTGRES_DSN):
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    return conn


def save_to_db(conn, rows):
    if not rows:
        return
    with conn.cursor() as cur:
        sql = """
        INSERT INTO etablissements (source, nom, url, ville,adresse, frais, domaines, diplome, raw)
        VALUES %s
        ON CONFLICT (url) DO UPDATE SET raw = EXCLUDED.raw, nom = EXCLUDED.nom;
        """
        values = [(
            r.get('source'), r.get('nom'), r.get('url'), r.get('ville'), r.get('adresse'), r.get('frais'), r.get('diplome'), json.dumps(r.get('domaines') or []), json.dumps(r)
        ) for r in rows]
        execute_values(cur, sql, values)


def heuristic_extract(page, base_url):
    data = {
        'nom': None,
        'url': page.url,
        'source': base_url,
        'ville': None,
        'adresse': None,
        'frais': None,
        'diplome': None,
        'domaines': [],
        'filieres': [],
        'campus': [],
        'contact': {}
    }
    html = page.content()
    text_content = html.lower()

    # Nom heuristique
    try:
        title = page.query_selector('h1')
        if title:
            data['nom'] = title.inner_text().strip()
        else:
            data['nom'] = page.title()
    except Exception:
        data['nom'] = page.title()

    # Téléphones et emails
    try:
        phones = re.findall(r"\+?\d{1,3}[\s.-]?\d{1,3}[\s.-]?\d{2,3}[\s.-]?\d{2,3}[\s.-]?\d{2,3}", html)
        if phones:
            data['contact']['telephone'] = list(set(phones))
        emails = re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", html)
        if emails:
            data['contact']['emails'] = list(set(emails))
    except:
        pass

    # Adresse (mots-clés + BP)
    adresse_match = re.search(r"(bp\s?\d+|avenue\s.+|rue\s.+|quartier\s.+|zone\s.+)", text_content)
    if adresse_match:
        data['adresse'] = adresse_match.group(0).strip()

    # Frais (ex: 1000000 FCFA ou 500 €)
    frais_match = re.search(r"(\d{3,9}\s?(fcfa|€|\$))", text_content)
    if frais_match:
        data['frais'] = frais_match.group(0).strip()

    # Extraction filières, domaines et campus
    TAGS = ['ul', 'ol', 'div', 'section', 'li', 'p', 'h1', 'h2', 'h3', 'h4', 'span', 'table', 'tr', 'td']
    for selector in TAGS:
        try:
            nodes = page.query_selector_all(selector)
            for n in nodes:
                block_text = n.inner_text().strip()
                lower_text = block_text.lower()
                
                # Domaines/départements
                if any(k in lower_text for k in ['domaine', 'département', 'faculté', 'école']):
                    items = [l.strip() for l in block_text.split('\n') if len(l.strip()) > 3]
                    data['domaines'].extend(items[:50])
                
                # Filières
                elif any(k in lower_text for k in ['fili', 'licence', 'master', 'formation', 'programme']):
                    items = [l.strip() for l in block_text.split('\n') if len(l.strip()) > 3]
                    data['filieres'].extend(items[:50])
                
                # Campus
                elif any(k in lower_text for k in ['campus', 'site', 'annexe']):
                    items = [l.strip() for l in block_text.split('\n') if len(l.strip()) > 3]
                    data['campus'].extend(items[:20])
        except:
            continue

    # Dédoublonnage
    data['filieres'] = list(dict.fromkeys(data['filieres']))
    data['domaines'] = list(dict.fromkeys(data['domaines']))
    data['campus'] = list(dict.fromkeys(data['campus']))

    return data



def crawl_site(playwright, seed, max_pages=MAX_PAGES_PER_SITE):
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page()
    results = []
    visited = set()
    to_visit = [seed]
    domain = urlparse(seed).netloc

    while to_visit and len(visited) < max_pages:
        url = to_visit.pop(0)
        if url in visited:
            continue
        try:
            page.goto(url, timeout=30000)
            time.sleep(0.5)
            visited.add(url)
            print(f"[visit] {url}")
            # extract heuristically
            info = heuristic_extract(page, seed)

            # classifier sur filières + autres textes détectés
            all_texts = []
            for v in info.get("filieres", []):
                all_texts.append(v)
            if "nom" in info and info["nom"]:
                all_texts.append(info["nom"])
            if "adresse" in info and info["adresse"]:
                all_texts.append(info["adresse"])

            classified = classify_blocks(all_texts)

            # on enrichit info avec les catégories trouvées
            info.update(classified)
            results.append(info)

            # find internal links that might contain 'formation' or 'fili' in href or text
            anchors = page.query_selector_all('a')
            for a in anchors:
                try:
                    href = a.get_attribute('href') or ''
                    text = (a.inner_text() or '').lower()
                    if not href:
                        continue
                    if href.startswith('mailto:'):
                        continue
                    full = urljoin(url, href)
                    p = urlparse(full)
                    if p.netloc != domain:
                        continue
                    if full in visited or full in to_visit:
                        continue
                    if any(k in href.lower() or k in text for k in ['formation', 'fili', 'admission', 'programme', 'frais']):
                        to_visit.append(full)
                except Exception:
                    continue

        except Exception as e:
            print(f"[error] {url} -> {e}")
            continue

    browser.close()
    return results


if __name__ == '__main__':
    # load seeds
    with open(SEEDS_FILE, 'r', encoding='utf-8') as f:
        seeds = json.load(f)

    all_results = []
    conn = None
    try:
        conn = connect_db()
    except Exception as e:
        print('DB connection failed, continuing without DB:', e)

    with sync_playwright() as p:
        for s in seeds:
            url = s.get('url')
            print('\n[seed] ', url)
            rows = crawl_site(p, url)
            # enrich with source label
            for r in rows:
                r['source'] = s.get('name')
            all_results.extend(rows)

            # save periodically
            if conn:
                try:
                    save_to_db(conn, rows)
                except Exception as e:
                    print('DB save error', e)

    # dump json
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)

    print(f"Done. {len(all_results)} records saved to {OUTPUT_FILE}")