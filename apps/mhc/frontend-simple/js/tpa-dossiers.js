const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
};

const TPA_ALLOWED_ROLES = ['agent_sinistre_tpa', 'agent_medical_tpa', 'agent_comptable_tpa', 'admin', 'superviseur_technique'];

const tpaState = {
    dossiers: [],
    hopitaux: [],
    tpa: null,
};

const tpaApi = {
    hopitaux: () => apiCall(`/tpa/hopitaux?_ts=${Date.now()}`),
    dossiers: (params) => apiCall(`/tpa/dossiers?${params}&_ts=${Date.now()}`),
    dossier: (id) => apiCall(`/tpa/dossiers/${id}?_ts=${Date.now()}`),
};

function esc(v) {
    return escapeHtml(v === null || v === undefined || v === '' ? '—' : v);
}

function fmtDate(v) {
    if (!v) return '—';
    try { return new Date(v).toLocaleString('fr-FR'); } catch (_) { return v; }
}

function fmtMontant(v) {
    if (v === null || v === undefined) return '—';
    return `${Number(v).toLocaleString('fr-FR')} FCFA`;
}

function badgeStatut(s) {
    const map = { en_cours: 'badge-info', resolu: 'badge-success', annule: 'badge-muted' };
    return `<span class="badge ${map[s] || 'badge-muted'}">${esc(s)}</span>`;
}

document.addEventListener('DOMContentLoaded', async () => {
    const allowed = await requireAnyRole(TPA_ALLOWED_ROLES, 'login.html');
    if (!allowed) return;
    initTabs();
    initFilters();
    await Promise.all([loadHopitaux(), loadDossiers()]);
});

function initTabs() {
    document.querySelectorAll('.tab-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b === btn));
            const target = btn.getAttribute('data-section');
            ['dossiersSection', 'hopitauxSection'].forEach((id) => {
                document.getElementById(id).hidden = id !== target;
            });
        });
    });
}

function initFilters() {
    $('searchInput').addEventListener('input', debounce(loadDossiers, 350));
    $('statutFilter').addEventListener('change', loadDossiers);
    $('hopitalFilter').addEventListener('change', loadDossiers);
    $('dossierModalClose').addEventListener('click', () => $('dossierModal').classList.remove('open'));
}

function debounce(fn, ms) {
    let t;
    return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

async function loadHopitaux() {
    const data = await tpaApi.hopitaux();
    tpaState.tpa = data.tpa;
    tpaState.hopitaux = data.hopitaux || [];
    if (tpaState.tpa) {
        $('tpaTitle').textContent = `Dossiers du réseau ${tpaState.tpa.nom}`;
    }
    const sel = $('hopitalFilter');
    sel.innerHTML = '<option value="">Tous les hôpitaux</option>'
        + tpaState.hopitaux.map((h) => `<option value="${h.id}">${esc(h.nom)}</option>`).join('');
    $('hopitauxMount').innerHTML = tpaState.hopitaux.length
        ? `<table class="bo-table"><thead><tr><th>Nom</th><th>Ville</th><th>Pays</th></tr></thead>
           <tbody>${tpaState.hopitaux.map((h) => `<tr><td><strong>${esc(h.nom)}</strong></td><td>${esc(h.ville)}</td><td>${esc(h.pays)}</td></tr>`).join('')}</tbody></table>`
        : '<p class="empty-state">Aucun hôpital rattaché à votre réseau.</p>';
}

async function loadDossiers() {
    const params = new URLSearchParams();
    const q = $('searchInput').value.trim();
    if (q) params.set('q', q);
    if ($('statutFilter').value) params.set('statut', $('statutFilter').value);
    if ($('hopitalFilter').value) params.set('hospital_id', $('hopitalFilter').value);
    try {
        const data = await tpaApi.dossiers(params.toString());
        tpaState.dossiers = data.items || [];
        renderDossiers();
    } catch (err) {
        $('dossiersMount').innerHTML = `<p class="empty-state">${esc(err.message)}</p>`;
    }
}

function renderDossiers() {
    const mount = $('dossiersMount');
    if (!tpaState.dossiers.length) {
        mount.innerHTML = '<p class="empty-state">Aucun dossier sur ce périmètre.</p>';
        return;
    }
    mount.innerHTML = `
        <table class="bo-table">
            <thead><tr>
                <th>N° sinistre</th><th>N° alerte</th><th>Bénéficiaire</th><th>Hôpital</th>
                <th>Statut</th><th>Décision MC</th><th>Séjour</th><th>Créé le</th><th></th>
            </tr></thead>
            <tbody>
            ${tpaState.dossiers.map((d) => `<tr>
                <td><strong>${esc(d.numero_sinistre)}</strong>${d.bloque ? ' <span class="badge badge-danger">bloqué</span>' : ''}</td>
                <td>${esc(d.numero_alerte)}</td>
                <td>${esc(d.beneficiaire)}</td>
                <td>${esc(d.hopital_nom)}</td>
                <td>${badgeStatut(d.statut)}</td>
                <td>${esc(d.decision_mc)}</td>
                <td>${esc(d.sejour_statut)}</td>
                <td>${fmtDate(d.created_at)}</td>
                <td><button class="btn-outline btn-sm" data-open="${d.id}">Consulter</button></td>
            </tr>`).join('')}
            </tbody>
        </table>`;
    mount.querySelectorAll('[data-open]').forEach((b) =>
        b.addEventListener('click', () => openDossier(Number(b.dataset.open))));
}

function validationRow(label, v) {
    if (!v) return '';
    return `<tr><td>${label}</td><td>${esc(v.statut)}</td><td>${esc(v.par)}</td><td>${fmtDate(v.date)}</td></tr>`;
}

async function openDossier(id) {
    $('dossierModal').classList.add('open');
    $('dossierDetail').innerHTML = 'Chargement...';
    try {
        const d = await tpaApi.dossier(id);
        const s = d.sinistre || {};
        $('dossierTitle').textContent = `Dossier ${s.numero_sinistre || '#' + s.id}`;
        let html = `
            <div class="detail-grid">
                <div><span class="muted">Statut</span><br>${badgeStatut(s.statut)} ${s.bloque ? '<span class="badge badge-danger">bloqué</span>' : ''}</div>
                <div><span class="muted">Bénéficiaire</span><br>${esc(s.beneficiaire)}</div>
                <div><span class="muted">Hôpital</span><br>${esc(s.hopital)}</div>
                <div><span class="muted">Agent sinistre</span><br>${esc(s.intervenants && s.intervenants.agent_sinistre)}</div>
                <div><span class="muted">Médecin-conseil</span><br>${esc(s.intervenants && s.intervenants.medecin_referent)}</div>
                <div><span class="muted">Ouvert le</span><br>${fmtDate(s.created_at)}</div>
            </div>
            ${s.description ? `<p class="muted">${esc(s.description)}</p>` : ''}
            ${s.bloque && s.motif_blocage ? `<p class="badge badge-danger">Blocage : ${esc(s.motif_blocage)}</p>` : ''}`;

        if (d.etapes && d.etapes.length) {
            html += `<h4>Circuit de traitement</h4><table class="bo-table"><thead>
                <tr><th>#</th><th>Étape</th><th>Statut</th><th>Acteur</th><th>Terminée le</th></tr></thead><tbody>
                ${d.etapes.map((e) => `<tr><td>${e.ordre}</td><td>${esc(e.titre)}</td><td>${esc(e.statut)}</td><td>${esc(e.acteur)}</td><td>${fmtDate(e.completed_at)}</td></tr>`).join('')}
                </tbody></table>`;
        }
        if (d.alerte) {
            const a = d.alerte;
            html += `<h4>Alerte ${esc(a.numero_alerte)}</h4>
                <div class="detail-grid">
                    <div><span class="muted">Statut</span><br>${esc(a.statut)}</div>
                    <div><span class="muted">Priorité</span><br>${esc(a.priorite)}</div>
                    <div><span class="muted">Adresse</span><br>${esc(a.adresse)}</div>
                    <div><span class="muted">Tél. contact</span><br>${esc(a.telephone_contact)}</div>
                    <div><span class="muted">GPS</span><br>${a.latitude !== null ? `${a.latitude}, ${a.longitude}` : '—'}</div>
                    <div><span class="muted">Déclenchée le</span><br>${fmtDate(a.created_at)}</div>
                </div>
                ${a.description ? `<p class="muted">${esc(a.description)}</p>` : ''}`;
        }
        if (d.sejour) {
            const j = d.sejour;
            html += `<h4>Prise en charge / séjour</h4>
                <div class="detail-grid">
                    <div><span class="muted">Statut séjour</span><br>${esc(j.status)}</div>
                    <div><span class="muted">Rapport</span><br>${esc(j.report_status)}</div>
                    <div><span class="muted">Médecin</span><br>${esc(j.medecin)}</div>
                    <div><span class="muted">Service</span><br>${esc(j.service_concerne)}</div>
                    <div><span class="muted">Chambre</span><br>${esc(j.chambre)}</div>
                    <div><span class="muted">Durée</span><br>${j.report_duree_sejour_heures ? j.report_duree_sejour_heures + ' h' : '—'}</div>
                    <div><span class="muted">Début</span><br>${fmtDate(j.started_at)}</div>
                    <div><span class="muted">Fin</span><br>${fmtDate(j.ended_at)}</div>
                </div>
                ${j.report_resume ? `<p class="muted">${esc(j.report_resume)}</p>` : ''}`;
        }
        if (d.bons && d.bons.length) {
            html += `<h4>Bons / documents de prise en charge</h4>
                <table class="bo-table"><thead><tr><th>Type</th><th>N°</th><th>Statut</th><th>Validation</th><th>Émis le</th><th>Validité</th><th>Émetteur</th></tr></thead><tbody>
                ${d.bons.map((b) => `<tr><td>${esc(b.document_type)}</td><td>${esc(b.numero)}</td><td>${esc(b.statut)}</td><td>${esc(b.validation_status)}</td><td>${fmtDate(b.issued_at)}</td><td>${fmtDate(b.valid_until)}</td><td>${esc(b.emetteur)}</td></tr>`).join('')}
                </tbody></table>`;
        }
        if (d.factures) {
            html += `<h4>Factures</h4>`;
            if (!d.factures.length) {
                html += '<p class="muted">Aucune facture.</p>';
            } else {
                d.factures.forEach((f) => {
                    html += `<table class="bo-table"><thead>
                        <tr><th colspan="4">${esc(f.numero_facture)} — ${fmtMontant(f.montant_ttc)} ${f.bloquee ? '<span class="badge badge-danger">bloquée</span>' : ''}</th></tr>
                        <tr><th>Validation</th><th>Statut</th><th>Par</th><th>Le</th></tr></thead><tbody>
                        ${validationRow('Médicale', f.validations.medicale)}
                        ${validationRow('Sinistre', f.validations.sinistre)}
                        ${validationRow('Comptabilité', f.validations.compta)}
                        </tbody></table>`;
                });
            }
        }
        if (d.decisions) {
            const x = d.decisions;
            html += `<h4>Décisions</h4>
                <div class="detail-grid">
                    <div><span class="muted">Décision médecin-conseil</span><br>${esc(x.decision_mc)}</div>
                    <div><span class="muted">Par</span><br>${esc(x.decision_mc_par)}</div>
                    <div><span class="muted">Le</span><br>${fmtDate(x.decision_mc_at)}</div>
                </div>`;
        }
        $('dossierDetail').innerHTML = html;
    } catch (err) {
        $('dossierDetail').innerHTML = `<p class="empty-state">${esc(err.message)}</p>`;
    }
}
