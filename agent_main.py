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
OUTPUT_FILE = os.getenv("OUTPUT_FILE", "formations.json")
MAX_PAGES = 86  # nombre total de pages

CATEGORIES = {
    "filieres": ["fili", "licence", "master", "bts"],
    "ecole": ["Université", "Ecole", "Groupe", "Institut"],
    "frais": ["payante", "tarif", "coût", "prix"],
    "contact": ["contact", "email", "téléphone", "adresse"],
    "diplome": ["diplôme", "certificat", "bachelor", "licence", "master", "BTS"],
}

def classify_block(text):
    text_lower = text.lower()
    for cat, keywords in CATEGORIES.items():
        if any(k in text_lower for k in keywords):
            return cat
    return "autre"

def classify_blocks(blocks):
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
        INSERT INTO etablissements (source, nom, url, ville, adresse, frais, domaines, diplome, raw)
        VALUES %s
        ON CONFLICT (url) DO UPDATE SET raw = EXCLUDED.raw, nom = EXCLUDED.nom;
        """
        values = [(
            r.get('source'), r.get('nom'), r.get('url'), r.get('ville'), r.get('adresse'),
            r.get('frais'), r.get('diplome'), json.dumps(r.get('domaines') or []), json.dumps(r)
        ) for r in rows]
        execute_values(cur, sql, values)

def extract_anaq_sup(page, base_url):
    results = []
    cards = page.query_selector_all(".formation-card")  # Sélecteur corrigé
    print(f"Nombre de cartes extraites : {len(cards)}")

    for card in cards:
        data = {
            'ecole': None,
            'filiere': None,
            'diplome': None,
            'type': None,
            'etat_cours': None,
            'localisation': None,
            'mode_paiment': None,
        }

        filiere = card.query_selector(".formation-card-title a")
        if filiere:
            data['filiere'] = filiere.inner_text().strip()

        ecole = card.query_selector(".formation-card-info-item span.small")
        if ecole:
            data['ecole'] = ecole.inner_text().strip()

        infos = card.query_selector_all(".formation-card-info-item span")
        if len(infos) >= 1:
            data['type'] = infos[0].inner_text().strip()
        if len(infos) >= 2:
            data['localisation'] = infos[1].inner_text().strip()
        if len(infos) >= 3:
            data['etat_cours'] = infos[2].inner_text().strip()

        badges = card.query_selector_all(".formation-card-footer span")
        if len(badges) >= 1:
            data['diplome'] = badges[0].inner_text().strip()
        if len(badges) >= 3:
            data['mode_paiment'] = badges[2].inner_text().strip()

        results.append(data)

    return results

def crawl_site_with_pagination(playwright, seed, max_pages=MAX_PAGES):
    browser = playwright.chromium.launch(
        headless=True,  # headless en Docker
        args=["--no-sandbox", "--disable-setuid-sandbox"],  # important pour éviter TargetClosedError
    )
    page = browser.new_page()
    results = []

    for page_num in range(1, max_pages + 1):
        url = f"{seed}?page={page_num}"
        try:
            print(f"[visit] {url}")
            page.goto(url, timeout=60000)
            page.wait_for_load_state("networkidle")
            page.wait_for_selector(".formation-card", timeout=15000)
            info = extract_anaq_sup(page, seed)
            results.extend(info)
        except Exception as e:
            print(f"[error] {url} -> {e}")
            if page.is_closed():
                page = browser.new_page()
            continue

    browser.close()
    return results


if __name__ == '__main__':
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
            rows = crawl_site_with_pagination(p, url)
            for r in rows:
                r['source'] = s.get('name')
            all_results.extend(rows)
            if conn:
                try:
                    save_to_db(conn, rows)
                except Exception as e:
                    print('DB save error', e)

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)

    print(f"Done. {len(all_results)} records saved to {OUTPUT_FILE}")


#Accreditation


# import os
# import json
# import time
# import re
# from urllib.parse import urljoin, urlparse
# from playwright.sync_api import sync_playwright
# import psycopg2
# from psycopg2.extras import execute_values

# # Config via env
# POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://postgres:pgsql33@db:5432/etablissements")
# SEEDS_FILE = os.getenv("SEEDS_FILE", "seeds.json")
# OUTPUT_FILE = os.getenv("OUTPUT_FILE", "formations.json")
# MAX_PAGES_PER_SITE = int(os.getenv("MAX_PAGES_PER_SITE", "100"))

# CATEGORIES = {
#     "filieres": ["fili", "licence", "master", "bts"],
#     "ecole": ["Université", "Ecole", "Groupe", "Institut"],
#     "frais": ["payante", "tarif", "coût", "prix"],
#     "contact": ["contact", "email", "téléphone", "adresse"],
#     "diplome": ["diplôme", "certificat", "bachelor", "licence", "master", "BTS"],
# }

# def classify_block(text):
#     """Retourne la catégorie du texte selon les mots-clés"""
#     text_lower = text.lower()
#     for cat, keywords in CATEGORIES.items():
#         if any(k in text_lower for k in keywords):
#             return cat
#     return "autre"

# def classify_blocks(blocks):
#     results = {cat: [] for cat in CATEGORIES.keys()}
#     results["autre"] = []
#     for block in blocks:
#         cat = classify_block(block)
#         results[cat].append(block)
#     return results

# def connect_db(dsn=POSTGRES_DSN):
#     conn = psycopg2.connect(dsn)
#     conn.autocommit = True
#     return conn

# def save_to_db(conn, rows):
#     if not rows:
#         return
#     with conn.cursor() as cur:
#         sql = """
#         INSERT INTO etablissements (source, nom, url, ville, adresse, frais, domaines, diplome, raw)
#         VALUES %s
#         ON CONFLICT (url) DO UPDATE SET raw = EXCLUDED.raw, nom = EXCLUDED.nom;
#         """
#         values = [(
#             r.get('source'), r.get('nom'), r.get('url'), r.get('ville'), r.get('adresse'),
#             r.get('frais'), r.get('diplome'), json.dumps(r.get('domaines') or []), json.dumps(r)
#         ) for r in rows]
#         execute_values(cur, sql, values)

# def extract_anaq_sup(page, base_url):

#     results = []

#     cards = page.query_selector_all(".formation-card")
#     print(f"Nombre de cartes extraites : {len(cards)}")

#     for card in cards:
#         data = {
#             'ecole': None,
#             'filiere': None,
#             'diplome': None,
#             'type': None,
#             'etat_cours': None,
#             'localisation': None,
#             'mode_paiment': None,
#         }

#         filiere = card.query_selector(".formation-card-title h3.formation-card-title")
#         if filiere:
#             data['filiere'] = filiere.inner_text().strip()

#         ecole = card.query_selector(".formation-card-info-item span.small")
#         if ecole:
#             data['ecole'] = ecole.inner_text().strip()

#         type = card.query_selector(".formation-card-info-item span")
#         if type:
#             data['type'] = type.inner_text().strip()

#         localisation_el = card.query_selector(".formation-card-info-item span")
#         if localisation_el:
#             data['localisation'] = localisation_el.inner_text().strip()

#         etat = card.query_selector("..formation-card-info-item span")
#         if etat:
#             data['etat_cours'] = etat.inner_text().strip()

#         diplome = card.query_selector(".formation-card-footer span.badge-custom")
#         if diplome:
#             data['diplome'] = diplome.inner_text().strip()


#         payment = card.query_selector(".formation-card-footer span.badge-custom")
#         if payment:
#             data['mode_paiment'] = payment.inner_text().strip()

#         results.append(data)

#     return results

# def scroll_to_bottom(page, pause_time=1.5, max_scrolls=50):
#     previous_height = 0
#     stable_scrolls = 0  # compteur pour s'assurer que le scroll est stable (pas de nouveau contenu)
#     for i in range(max_scrolls):
#         page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
#         time.sleep(pause_time)

#         current_height = page.evaluate("document.body.scrollHeight")
#         print(f"Scroll {i+1}/{max_scrolls} - hauteur page: {current_height}")

#         if current_height == previous_height:
#             stable_scrolls += 1
#             if stable_scrolls >= 3:  # 3 scrolls consécutifs sans changement = fin
#                 print(f"Scroll infini terminé après {i+1} scrolls")
#                 break
#         else:
#             stable_scrolls = 0
#             previous_height = current_height



# def crawl_site(playwright, seed, max_pages=MAX_PAGES_PER_SITE):
#     browser = playwright.chromium.launch(headless=True)
#     page = browser.new_page()
#     results = []
#     visited = set()
#     to_visit = [seed]
#     domain = urlparse(seed).netloc

#     while to_visit and len(visited) < max_pages:
#         url = to_visit.pop(0)
#         if url in visited:
#             continue
#         try:
#             page.goto(url, timeout=30000)
#             page.wait_for_selector(".formation-card", timeout=5000)
#             scroll_to_bottom(page, pause_time=1.5, max_scrolls=50) 
#             time.sleep(1)
#             visited.add(url)
#             print(f"[visit] {url}")

            
#             info = extract_anaq_sup(page, seed)
#             results.extend(info)


#             anchors = page.query_selector_all('a')
#             for a in anchors:
#                 try:
#                     href = a.get_attribute('href') or ''
#                     text = (a.inner_text() or '').lower()
#                     if not href or href.startswith('mailto:'):
#                         continue
#                     full = urljoin(url, href)
#                     p = urlparse(full)
#                     if p.netloc != domain:
#                         continue
#                     if full in visited or full in to_visit:
#                         continue
#                     if any(k in href.lower() or k in text for k in ['formation', 'fili', 'admission', 'programme', 'frais']):
#                         to_visit.append(full)
#                 except Exception:
#                     continue

#         except Exception as e:
#             print(f"[error] {url} -> {e}")
#             continue

#     browser.close()
#     return results

# if __name__ == '__main__':
#     with open(SEEDS_FILE, 'r', encoding='utf-8') as f:
#         seeds = json.load(f)

#     all_results = []
#     conn = None
#     try:
#         conn = connect_db()
#     except Exception as e:
#         print('DB connection failed, continuing without DB:', e)

#     with sync_playwright() as p:
#         for s in seeds:
#             url = s.get('url')
#             print('\n[seed] ', url)
#             rows = crawl_site(p, url)
#             for r in rows:
#                 r['source'] = s.get('name')
#             all_results.extend(rows)
#             if conn:
#                 try:
#                     save_to_db(conn, rows)
#                 except Exception as e:
#                     print('DB save error', e)

#     with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
#         json.dump(all_results, f, ensure_ascii=False, indent=2)

#     print(f"Done. {len(all_results)} records saved to {OUTPUT_FILE}")
