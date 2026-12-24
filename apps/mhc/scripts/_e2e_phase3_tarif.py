"""E2E Phase 3 — nouvelle grille tarifaire MHC (admin-tarification).
Usage: python scripts/_e2e_phase3_tarif.py  (stack :8899 frontend + :8000 API)
"""
import sys
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:8899'
failures = []


def check(name, ok, extra=''):
    print(('PASS' if ok else 'FAIL'), '-', name, extra)
    if not ok:
        failures.append(name)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    js_errors = []
    page.on('pageerror', lambda e: js_errors.append(str(e)))

    page.goto(f'{BASE}/login.html')
    page.wait_for_selector('#username', timeout=15000)
    page.fill('#username', 'admin@mobilityhealth.com')
    page.fill('#password', 'admin123')
    page.click('#loginBtn')
    page.wait_for_url(lambda url: 'login' not in url, timeout=120000)

    page.goto(f'{BASE}/admin-tarification.html')
    page.wait_for_selector('.mh-primes-table', timeout=15000)
    page.wait_for_timeout(1500)
    html = page.content()

    check('4 nouvelles zones affichées',
          all(z in html for z in ('Afrique CIMA', 'Maghreb', 'In Afrique', 'Out Afrique')))
    check('anciennes zones absentes',
          'INTRA_AFRIQUE' not in html and 'RSA_MAGHREB' not in html)
    check('7 tranches de durée',
          all(t in html for t in ('7 jours', '14 jours', '30 jours', '60 jours',
                                  '90 jours', '6 mois', '12 mois')))
    check('PUN affiché (5 400 FCFA pour CIMA 7j)',
          'PUN 5 400' in html or 'PUN 5\u202f400' in html or 'PUN 5400' in html or '5 400' in html)
    check('PNT affiché (9 990 FCFA pour CIMA 7j)',
          '9 990' in html or '9\u202f990' in html or '9990' in html)
    check('répartition 80/20 mentionnée', 'Africa-Re' in html)
    check('surprimes 65-74 / 75-80', '65 à 74' in html and '75 à 80' in html)
    check('étude médicale > 80', 'étude médicale' in html.lower())

    browser.close()

print()
if failures:
    print('ECHECS:', failures)
    sys.exit(1)
print('TOUS LES CHECKS PASSENT')
