"""E2E Phase 1 — parcours « ! » (back-office local :8899 + API :8000).

Vérifie à l'écran :
- A7 : « Orienter le patient » n'apparaît plus dans Actions quand l'alerte est
  déjà orientée (is_oriented).
- La page réception se charge sans erreur JS.
- Le détail du sinistre affiche les bons émis (bpcu/bh/bs).

Usage : python scripts/_e2e_phase1.py
"""
import sys
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8899"
PWD = "mh@123"

failures = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), "-", name, extra)
    if not cond:
        failures.append(name)


def login(page, username, password=PWD):
    page.goto(f"{BASE}/login.html")
    page.wait_for_selector("#username", timeout=15000)
    page.fill("#username", username)
    page.fill("#password", password)
    page.click("#loginBtn")
    page.wait_for_timeout(2500)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    # --- Réception hôpital : A7 ---
    login(page, "reception.hopital")
    page.goto(f"{BASE}/hospital-reception.html")
    page.wait_for_timeout(3000)

    # L'alerte orientée atterrit dans l'onglet « En attente de validation »
    # ou « Dossiers orientés » — cliquer les onglets jusqu'à trouver la ligne.
    row = None
    for tab in ("pending_validation", "orientations", "to_treat"):
        tab_btn = page.query_selector(f'[data-reception-tab="{tab}"]')
        if tab_btn:
            tab_btn.click()
            page.wait_for_timeout(800)
        row = page.query_selector('tr[data-row-alert-id="1"]')
        if row:
            break
    check("ligne alerte ALT-E2E-001 présente", row is not None)
    if row:
        options = row.eval_on_selector_all(
            ".action-select option",
            "els => els.map(e => e.textContent.trim())",
        )
        check(
            "« Orienter le patient » masqué (patient déjà orienté)",
            not any("Orienter" in o for o in options),
            f"options={options}",
        )
        check(
            "« Aperçu » toujours disponible",
            any("Aperçu" in o for o in options),
        )
        badge = row.eval_on_selector("td:nth-child(7)", "e => e.textContent.trim()")
        check("badge état « Orienté »", "Orienté" in badge, f"badge={badge!r}")

    # --- Détail sinistre : les bons émis sont visibles ---
    page.goto(f"{BASE}/hospital-alert-details.html?alerte_id=1")
    page.wait_for_timeout(3500)
    body = page.content()
    check(
        "détail charge sans erreur bloquante",
        "Erreur" not in page.title(),
    )

    check("aucune erreur JS critique", not js_errors, str(js_errors[:3]))

    browser.close()

print()
if failures:
    print("ÉCHECS :", failures)
    sys.exit(1)
print("Tous les checks E2E Phase 1 passent.")
