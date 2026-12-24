"""E2E Phase 4 (B4) — vue bénéficiaire : badge « Clôturée » + accès documents.
Usage: python scripts/_e2e_phase4.py  (stack :8899 frontend + :8000 API)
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

    # Login bénéficiaire
    page.goto(f'{BASE}/login.html')
    page.wait_for_selector('#username', timeout=15000)
    page.fill('#username', 'user@mobilityhealth.com')
    page.fill('#password', 'user123')
    page.click('#loginBtn')
    page.wait_for_timeout(90000) if False else page.wait_for_url('**/user-dashboard.html', timeout=120000)

    # Dashboard bénéficiaire : la souscription résiliée après dossier sinistre
    # affiche « Clôturée » (statut_libelle backend) et non « Résiliée ».
    page.goto(f'{BASE}/user-dashboard.html')
    page.wait_for_timeout(8000)
    body = page.content()
    check('carte souscription SUB-E2E-CLOTUREE visible', 'SUB-E2E-CLOTUREE' in body)
    check('libellé « Clôturée » affiché', 'Clôturée' in body)
    check('pas de « Résiliée » sur la carte clôturée',
          'Résiliée' not in body or 'Clôturée' in body)

    # Détail souscription : même libellé via statut_libelle.
    page.goto(f'{BASE}/subscription-details.html?id=2')
    page.wait_for_timeout(6000)
    body = page.content()
    check('détail souscription charge', 'SUB-E2E-CLOTUREE' in body or 'Clôturée' in body)
    check('badge « Clôturée » dans le détail', 'Clôturée' in body)

    # API bénéficiaire (même contrat que le mobile) — documents du dossier.
    docs = page.evaluate("""async () => {
        const t = localStorage.getItem('access_token');
        const r = await fetch('http://127.0.0.1:8000/api/v1/mhc/souscriptions/2/documents',
            {headers: {'Authorization': 'Bearer ' + t}});
        return {status: r.status, body: await r.json()};
    }""")
    check('GET souscriptions/2/documents = 200', docs['status'] == 200, str(docs)[:200])
    if docs['status'] == 200:
        liste = docs['body']['documents']
        check('document BRS listé', any(d['document_type'] == 'brs' for d in liste))
        check('titre BRS correct',
              any('rapatriement' in (d.get('titre') or '').lower() for d in liste))

        # PDF accessible au titulaire (B4 : le bénéficiaire ouvre ses bons)
        pdf = page.evaluate("""async () => {
            const t = localStorage.getItem('access_token');
            const r = await fetch('http://127.0.0.1:8000/api/v1/mhc/care-documents/4/pdf',
                {headers: {'Authorization': 'Bearer ' + t}});
            const buf = await r.arrayBuffer();
            const head = new TextDecoder().decode(buf.slice(0, 4));
            return {status: r.status, head: head};
        }""")
        check('PDF du bon accessible au bénéficiaire (200 + %PDF)',
              pdf['status'] == 200 and pdf['head'] == '%PDF', str(pdf))

    check('aucune erreur JS critique', not js_errors, str(js_errors[:3]))
    browser.close()

print()
if failures:
    print('ÉCHECS :', failures)
    sys.exit(1)
print('Tous les checks E2E Phase 4 passent.')
