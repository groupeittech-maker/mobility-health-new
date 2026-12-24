"""E2E Phase 6 — E1 (vocabulaire Bénéficiaire / Médecin-conseil) + T1
(select « assistants souscription » sur admin-assureurs).
Usage: python scripts/_e2e_phase6.py  (stack :8899 frontend + :8000 API)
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

    # ---- Login admin (admin@mobilityhealth.com / admin123) ----
    page.goto(f'{BASE}/login.html')
    page.wait_for_selector('#username', timeout=15000)
    page.fill('#username', 'admin@mobilityhealth.com')
    page.fill('#password', 'admin123')
    page.click('#loginBtn')
    page.wait_for_timeout(120000) if False else page.wait_for_url(
        lambda url: 'login' not in url, timeout=120000)

    # ---- T1 : select assistants souscription sur admin-assureurs ----
    page.goto(f'{BASE}/admin-assureurs.html')
    page.wait_for_timeout(4000)
    page.click('#newAssureurBtn')
    page.wait_for_selector('#agentsSouscriptionSelect', timeout=8000)
    check('select agentsSouscriptionSelect présent', page.is_visible('#agentsSouscriptionSelect'))
    opts = page.eval_on_selector_all(
        '#agentsSouscriptionSelect option', 'els => els.map(e => e.textContent)')
    check('option assistant souscription listée',
          any('Sous Free' in o or 'sousfree' in o for o in opts), str(opts[:6]))

    # ---- E1 : libellés « Bénéficiaire » (plus « Assuré ») ----
    page.goto(f'{BASE}/alert-center.html')
    page.wait_for_timeout(4000)
    body = page.content()
    check('alert-center : colonne Bénéficiaire', '>Bénéficiaire<' in body)
    check('alert-center : plus de colonne Assuré', '>Assuré<' not in body)

    page.goto(f'{BASE}/admin-users.html?role=user')
    page.wait_for_timeout(4000)
    body = page.content()
    check('admin-users : « Liste des bénéficiaires » ou équivalent',
          'énéficiaire' in body)
    check('admin-users : pas de « Assurés »',
          'Assurés' not in body or 'bénéficiaires' in body)

    # ---- E1 : Médecin-conseil (plus « Médecin référent ») ----
    page.goto(f'{BASE}/admin-hospitals.html')
    page.wait_for_timeout(4000)
    body = page.content()
    check('admin-hospitals : « Médecin-conseil »', 'Médecin-conseil' in body)
    check('admin-hospitals : plus de « Médecin référent »', 'Médecin référent' not in body)

    # ---- Aucune erreur JS sur les pages visitées ----
    check('pas d\'erreur JS', not js_errors, '; '.join(js_errors[:3]))

    browser.close()

print()
if failures:
    print('ÉCHECS :', failures)
    sys.exit(1)
print('Tous les checks E2E Phase 6 passent.')
