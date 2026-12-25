"""E2E Phase 4 — TPA : admin-tpas.html (CRUD + rattachements) et
tpa-dossiers.html (portail lecture seule scopé par rôle).
Usage: python scripts/_e2e_phase4_tpa.py  (stack :8899 frontend + :8000 API)
"""
import sys
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:8899'
failures = []


def check(name, ok, extra=''):
    print(('PASS' if ok else 'FAIL'), '-', name, extra)
    if not ok:
        failures.append(name)


def login(page, username, password):
    page.goto(f'{BASE}/login.html')
    page.wait_for_selector('#username', timeout=15000)
    page.fill('#username', username)
    page.fill('#password', password)
    page.click('#loginBtn')
    page.wait_for_url(lambda url: 'login' not in url, timeout=120000)


def logout(page):
    page.evaluate("localStorage.clear()")


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    js_errors = []
    page.on('pageerror', lambda e: js_errors.append(str(e)))

    # ---- Admin : page admin-tpas ----
    login(page, 'admin@mobilityhealth.com', 'admin123')
    page.goto(f'{BASE}/admin-tpas.html')
    page.wait_for_timeout(4000)
    body = page.content()
    check('admin-tpas : TPA Demo Santé listé', 'TPA Demo Santé' in body)
    check('admin-tpas : compteur réseau', 'hôpital' in body)

    page.click('#newTpaBtn')
    page.wait_for_selector('#tpaForm', state='visible', timeout=8000)
    page.wait_for_timeout(1500)
    page.click('#tpaModalCancel')
    page.wait_for_timeout(500)
    # Édition : l'hôpital rattaché et les agents du TPA doivent être (pré)sélectionnés
    page.click('[data-edit]')
    page.wait_for_timeout(3000)
    hosp_opts = page.eval_on_selector_all('#hospitalIds option', 'els => els.length')
    check('select hôpitaux peuplé (édition)', hosp_opts > 0, f'{hosp_opts} options')
    hosp_sel = page.eval_on_selector_all('#hospitalIds option:checked', 'els => els.length')
    check('hôpital du réseau présélectionné', hosp_sel > 0, f'{hosp_sel} cochés')
    sin_opts = page.eval_on_selector_all('#agentsSinistreIds option', 'els => els.length')
    check('select agents sinistre TPA peuplé (édition)', sin_opts > 0, f'{sin_opts} options')
    sin_sel = page.eval_on_selector_all('#agentsSinistreIds option:checked', 'els => els.length')
    check('agent sinistre TPA présélectionné', sin_sel > 0, f'{sin_sel} cochés')
    page.click('#tpaModalCancel')

    # admin-users : rôles TPA + select TPA
    page.goto(f'{BASE}/admin-users.html')
    page.wait_for_timeout(4000)
    page.click('#newUserBtn')
    page.wait_for_timeout(1500)
    page.select_option('#userRole', 'agent_sinistre_tpa')
    page.wait_for_timeout(1500)
    check('admin-users : select TPA visible pour agent TPA', page.is_visible('#tpaGroup'))
    logout(page)

    # ---- Portail TPA : agent sinistre ----
    login(page, 'tpa_sinistre', 'TpaPassw0rd')
    check('agent sinistre TPA → tpa-dossiers.html', 'tpa-dossiers' in page.url, page.url)
    page.wait_for_timeout(4000)
    body = page.content()
    check('titre réseau TPA', 'TPA Demo Santé' in body)
    check('dossiers réseau listés', 'SIN-E2E' in body)
    page.click('[data-open]')
    page.wait_for_timeout(2500)
    body = page.content()
    check('détail : section Alerte (rôle sinistre)', 'Alerte ' in body or '>Alerte<' in body)
    check('détail : pas de section Factures', '<h4>Factures</h4>' not in body)
    check('détail : frise circuit présente', 'Circuit de traitement' in body)
    page.click('#dossierModalClose')
    logout(page)

    # ---- Portail TPA : agent comptable ----
    login(page, 'tpa_compta', 'TpaPassw0rd')
    page.wait_for_timeout(4000)
    page.click('[data-open="1"]')
    page.wait_for_timeout(2500)
    body = page.content()
    check('détail : section Factures (rôle comptable)', '<h4>Factures</h4>' in body)
    check('détail : section Décisions', 'Décisions' in body)
    check('détail : pas de section Alerte', '>Alerte AL-' not in body)
    logout(page)

    # ---- Portail TPA : agent médical ----
    login(page, 'tpa_medical', 'TpaPassw0rd')
    page.wait_for_timeout(4000)
    page.click('[data-open="1"]')
    page.wait_for_timeout(2500)
    body = page.content()
    check('détail : section Prise en charge (rôle médical)', 'Prise en charge' in body or 'Bons / documents' in body)
    logout(page)

    browser.close()

if js_errors:
    print('JS errors:', js_errors[:5])

print()
if failures:
    print('ÉCHECS:', failures)
    sys.exit(1)
print('Tous les checks E2E TPA sont verts.')
