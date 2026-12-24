/**
 * Affichage commun du tarifaire voyage (API /admin/tarification/voyage-reference)
 * : tableau PRIMES + FRAIS DE SERVICES + surprimes âge — aligné sur le moteur backend.
 */
(function (global) {
    function escapeHtml(s) {
        if (s == null || s === '') return '';
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function formatFcfa(n) {
        if (n == null || Number.isNaN(Number(n))) return '—';
        return `${new Intl.NumberFormat('fr-FR').format(Number(n))} FCFA`;
    }

    /**
     * @param {HTMLElement} rootEl
     * @param {() => Promise<object>} fetchReference - doit retourner le JSON voyage-reference
     */
    async function renderVoyageTariffReference(rootEl, fetchReference) {
        if (!rootEl) return;
        rootEl.innerHTML =
            '<p class="text-muted small" style="margin:0;">Chargement du tarifaire…</p>';
        try {
            const d = await fetchReference();
            const bands = d.duration_bands || [];
            const zones = d.zones_order || [];
            const labels = d.zone_row_labels_fr || {};
            const pun = d.pun_fcfa_by_zone || {};
            const pnt = d.primes_fcfa_by_zone || {};
            const rep = d.repartition_pct || {};
            const coefPnt = d.pnt_coefficient != null ? String(d.pnt_coefficient) : '1.85';

            let html = '<div class="mh-voyage-ref">';
            html += '<div class="mh-voyage-ref__head">';
            html += '<h3 class="mh-voyage-ref__title">GRILLE TARIFAIRE MHC — PUN &amp; PNT</h3>';
            html +=
                `<p class="mh-voyage-ref__subtitle">Par zone tarifaire (pays de destination) et durée. ` +
                `PNT = PUN × ${escapeHtml(coefPnt)} (courtier ${escapeHtml(rep.courtier || '25')} % + MHC ${escapeHtml(rep.mhc || '50')} % + marketing ${escapeHtml(rep.marketing_fees || '10')} %). ` +
                `PUN répartie : ${escapeHtml(rep.africa_re || '80')} % Africa-Re / ${escapeHtml(rep.cedante || '20')} % cédante. Devise : FCFA.</p>`;
            html += '</div>';

            html += '<div class="mh-primes-table-wrap">';
            html += '<table class="mh-primes-table">';
            html += '<thead><tr><th scope="col">Zone / durée</th>';
            bands.forEach((b) => {
                html += `<th scope="col">${escapeHtml(b.label_fr)}</th>`;
            });
            html += '</tr></thead><tbody>';
            zones.forEach((zc) => {
                const label = labels[zc] || zc;
                html += '<tr>';
                html += `<th scope="row"><span class="mh-primes-zone-label">${escapeHtml(label)}</span><span class="mh-primes-zone-code">${escapeHtml(zc)}</span></th>`;
                bands.forEach((b) => {
                    const rowU = pun[zc] || {};
                    const rowT = pnt[zc] || {};
                    const vu = rowU[b.code];
                    const vt = rowT[b.code];
                    let cell = '—';
                    if (vt != null && vu != null) {
                        cell = `<span class="mh-primes-amount">${formatFcfa(vt)}</span>`;
                        cell += `<br><span class="mh-primes-frais">PUN ${formatFcfa(vu)}</span>`;
                    } else if (vt != null) {
                        cell = `<span class="mh-primes-amount">${formatFcfa(vt)}</span>`;
                    }
                    html += `<td class="mh-primes-cell">${cell}</td>`;
                });
                html += '</tr>';
            });
            html += '</tbody></table></div>';

            html += '<div class="mh-surprime-block">';
            html += '<h4 class="mh-surprime-block__title">Surprimes âge</h4>';
            html +=
                '<p class="mh-surprime-block__hint">Pourcentage <strong>ajouté</strong> sur la PNT du tableau (par bénéficiaire). Référence 18–64 ans : pas de surprime.</p>';
            html += '<table class="mh-surprime-table">';
            html += '<thead><tr><th>Tranche d’âge</th><th>Surprime</th></tr></thead><tbody>';
            (d.surprime_labels_fr || []).forEach((row) => {
                html += `<tr><td>${escapeHtml(row.tranche)}</td><td><strong>+${escapeHtml(row.pct)}&nbsp;%</strong></td></tr>`;
            });
            if (d.surprime_apres_80) {
                html += `<tr><td>Plus de 80 ans</td><td>${escapeHtml(d.surprime_apres_80)}</td></tr>`;
            }
            html += `<tr class="mh-surprime-table__ref"><td>${escapeHtml('18 à 64 ans')}</td><td>${escapeHtml(d.reference_18_64 || '0 %')}</td></tr>`;
            html += '</tbody></table></div>';

            if (d.engine_note) {
                html += `<p class="mh-voyage-ref__note text-muted small">${escapeHtml(d.engine_note)}</p>`;
            }
            html += '</div>';
            rootEl.innerHTML = html;
        } catch (e) {
            rootEl.innerHTML = `<div class="alert alert-error" style="margin:0;">Impossible de charger le tarifaire : ${escapeHtml(e.message || 'erreur')}</div>`;
        }
    }

    global.renderVoyageTariffReference = renderVoyageTariffReference;
})(typeof window !== 'undefined' ? window : globalThis);
