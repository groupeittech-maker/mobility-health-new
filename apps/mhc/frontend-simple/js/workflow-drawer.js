// Tiroir latéral « dossier » partagé — même présentation que les dossiers
// bénéficiaire MHC (admin-subscriptions.js) : overlay mh-modal-overlay + tiroir
// dossier-drawer ancré à droite, cartes dossier-grid, steps et docs.
// Usage :
//   MhWorkflowDrawer.open({ title, badgeHtml });
//   MhWorkflowDrawer.setContent(html);
//   MhWorkflowDrawer.showError(message);
//   MhWorkflowDrawer.close();
// Builders prêts à l'emploi :
//   MhWorkflowDrawer.renderSouscriptionWorkflow(subscription, workflow)
//   MhWorkflowDrawer.renderSinistreWorkflow(sinistre, steps)
(function () {
    const OVERLAY_ID = 'mhWorkflowDrawerOverlay';

    function esc(value) {
        if (value === null || value === undefined) return '';
        const div = document.createElement('div');
        div.textContent = String(value);
        return div.innerHTML;
    }

    function fmtDate(value) {
        if (!value) return '—';
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return '—';
        return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
    }

    function fmtAmount(value) {
        if (value === null || value === undefined) return '—';
        const num = Number(value);
        if (!Number.isFinite(num)) return '—';
        if (window.CurrencyHelper && typeof window.CurrencyHelper.format === 'function') {
            return window.CurrencyHelper.format(num);
        }
        return `${new Intl.NumberFormat('fr-FR', { useGrouping: true, maximumFractionDigits: 0 }).format(num)} FCFA`;
    }

    function ensureDrawer() {
        let overlay = document.getElementById(OVERLAY_ID);
        if (overlay) return overlay;
        overlay = document.createElement('div');
        overlay.id = OVERLAY_ID;
        overlay.className = 'mh-modal-overlay';
        overlay.hidden = true;
        overlay.innerHTML = `
            <div class="reception-dossier-modal dossier-drawer" role="dialog" aria-modal="true">
                <div class="mh-modal-header">
                    <h3 id="mhWfDrawerTitle">Dossier</h3>
                    <div class="mh-modal-header-actions">
                        <span id="mhWfDrawerStatus"></span>
                        <button type="button" class="btn btn-outline btn-sm" id="mhWfDrawerClose">✕</button>
                    </div>
                </div>
                <div class="mh-modal-scroll" id="mhWfDrawerBody"></div>
            </div>`;
        document.body.appendChild(overlay);
        overlay.addEventListener('click', (event) => {
            if (event.target === overlay) MhWorkflowDrawer.close();
        });
        overlay.querySelector('#mhWfDrawerClose').addEventListener('click', () => MhWorkflowDrawer.close());
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !overlay.hidden) MhWorkflowDrawer.close();
        });
        return overlay;
    }

    function open(options = {}) {
        const overlay = ensureDrawer();
        overlay.hidden = false;
        document.getElementById('mhWfDrawerTitle').textContent = options.title || 'Dossier';
        document.getElementById('mhWfDrawerStatus').innerHTML = options.badgeHtml || '';
        document.getElementById('mhWfDrawerBody').innerHTML =
            '<div class="mh-modal-loading"><div class="spinner"></div><p>Chargement du dossier…</p></div>';
    }

    function setTitle(title) {
        document.getElementById('mhWfDrawerTitle').textContent = title;
    }

    function setBadge(badgeHtml) {
        document.getElementById('mhWfDrawerStatus').innerHTML = badgeHtml || '';
    }

    function setContent(html) {
        document.getElementById('mhWfDrawerBody').innerHTML = html;
    }

    function showError(message) {
        setContent(`<div class="alert alert-error" style="margin:1rem 0;"><p>${esc(message || 'Chargement impossible.')}</p></div>`);
    }

    function close() {
        const overlay = document.getElementById(OVERLAY_ID);
        if (overlay) overlay.hidden = true;
    }

    // ---------- Blocs de contenu « dossier » ----------

    function row(label, value) {
        if (value === null || value === undefined || value === '') return '';
        return `<div class="dossier-field"><span>${esc(label)}</span><strong>${esc(String(value))}</strong></div>`;
    }

    function card(title, inner) {
        if (!inner || !String(inner).trim()) return '';
        return `<div class="dossier-card"><h4>${esc(title)}</h4>${inner}</div>`;
    }

    function block(title, inner) {
        if (!inner || !String(inner).trim()) return '';
        return `<h4 class="dossier-block-title">${esc(title)}</h4>${inner}`;
    }

    const STEP_ICONS = { approved: '✓', rejected: '✕', pending: '…', skipped: '—' };

    function step(status, label, meta) {
        const cls = ['approved', 'rejected', 'pending', 'skipped'].includes(status) ? status : 'pending';
        return `<div class="dossier-step ${cls}">
            <div class="step-dot">${STEP_ICONS[cls]}</div>
            <div class="step-label">${esc(label)}</div>
            ${meta ? `<div class="step-meta">${esc(meta)}</div>` : ''}
        </div>`;
    }

    function docRow(title, meta, rightHtml) {
        return `<div class="dossier-doc">
            <div class="dossier-doc-head">
                <strong>${esc(title)}</strong>
                ${rightHtml || ''}
            </div>
            ${meta ? `<small class="muted">${meta}</small>` : ''}
        </div>`;
    }

    const VALIDATION_PILL = {
        approved: '<span class="pill pill-success">Approuvé</span>',
        rejected: '<span class="pill pill-danger">Rejeté</span>',
    };

    function validationPill(value) {
        return VALIDATION_PILL[value] || '<span class="pill pill-warning">En attente</span>';
    }

    function statutBadge(statut) {
        const s = (statut || '').toLowerCase();
        const cls = s === 'active' || s === 'valide' || s === 'resolu' ? 'status-active'
            : s.includes('attente') || s === 'pending' ? 'status-pending'
            : 'status-inactive';
        const labels = { active: 'Active', resolu: 'Résolu', en_attente: 'En attente' };
        return `<span class="status-badge ${cls}">${esc(labels[s] || statut || '—')}</span>`;
    }

    // ---------- Builder : workflow de souscription (portails assureur / compta) ----------

    function renderSouscriptionWorkflow(subscription, workflow) {
        subscription = subscription || {};
        workflow = workflow || {};
        const ws = workflow.souscription || {};
        const pv = workflow.projet_voyage || {};
        const assureInfos = workflow.assure || subscription.user || {};

        const numero = subscription.numero_souscription || `Souscription #${subscription.id}`;
        const periode = [ws.date_debut, ws.date_fin].some(Boolean)
            ? `${fmtDate(ws.date_debut)} → ${fmtDate(ws.date_fin)}`
            : null;

        const PIECE_LABELS = {
            PASSPORT: 'Passeport',
            NATIONAL_ID: "Carte nationale d'identité",
            NIU: 'Carte NIU',
        };
        const pieceExpired = ws.piece_voyage_expiration
            ? new Date(ws.piece_voyage_expiration) < new Date(new Date().toDateString())
            : false;
        const normPiece = (v) => (v || '').replace(/\s+/g, '').toUpperCase();
        const pieceDivergent = Boolean(
            normPiece(ws.piece_declaree_numero) && normPiece(ws.piece_voyage_numero)
            && normPiece(ws.piece_declaree_numero) !== normPiece(ws.piece_voyage_numero)
        );
        const pieceExpirationRow = ws.piece_voyage_expiration
            ? `<div class="dossier-field"><span>Expiration</span><strong>${esc(fmtDate(ws.piece_voyage_expiration))}` +
              `${pieceExpired ? ' <span class="pill pill-danger">Expirée</span>' : ''}</strong></div>`
            : '';
        const pieceNumeroRow = ws.piece_voyage_numero
            ? `<div class="dossier-field"><span>Numéro</span><strong>${esc(String(ws.piece_voyage_numero))}` +
              `${pieceDivergent ? ' <span class="pill pill-danger">Divergent</span>' : ''}</strong></div>`
            : row('Numéro', ws.piece_declaree_numero);
        const pieceCard = (ws.piece_voyage_numero || ws.piece_declaree_numero)
            ? card('Pièce de voyage',
                row('Type', PIECE_LABELS[ws.piece_voyage_type || ws.piece_declaree_type]
                    || ws.piece_voyage_type || ws.piece_declaree_type) +
                (ws.piece_declaree_numero && ws.piece_voyage_numero
                    ? row('Déclaré', ws.piece_declaree_numero) + pieceNumeroRow
                    : pieceNumeroRow) +
                pieceExpirationRow)
            : '';

        const grid = `<div class="dossier-grid">
            ${card('Bénéficiaire',
                row('Nom', assureInfos.full_name) +
                row('Email', assureInfos.email) +
                row('Téléphone', assureInfos.telephone))}
            ${pieceCard}
            ${card('Souscription',
                row('Produit', (workflow.produit || {}).nom || (subscription.produit_assurance || {}).nom) +
                row('Statut', ws.statut || subscription.statut) +
                row('Période', periode) +
                row('Prix appliqué', fmtAmount(ws.prix_applique)) +
                row('Créée le', fmtDate(ws.created_at)))}
            ${card('Projet de voyage',
                row('Titre', pv.titre) +
                row('Destination', pv.destination) +
                row('Départ', fmtDate(pv.date_depart)) +
                row('Retour', fmtDate(pv.date_retour)))}
        </div>`;

        const validations = block('Pipeline de validation', `<div class="dossier-steps">
            ${step(ws.validation_medicale === 'approved' ? 'approved' : ws.validation_medicale === 'rejected' ? 'rejected' : 'pending',
                'Médicale', "à l'inscription")}
            ${step(ws.validation_technique === 'approved' ? 'approved' : ws.validation_technique === 'rejected' ? 'rejected' : 'pending',
                'Technique')}
            ${step(ws.validation_finale === 'approved' ? 'approved' : ws.validation_finale === 'rejected' ? 'rejected' : 'pending',
                'Finale')}
        </div>`);

        const paiements = (workflow.paiements || []).length
            ? workflow.paiements.map((p) => docRow(
                `Paiement #${p.id} — ${fmtAmount(p.montant)}`,
                [esc(p.type_paiement || ''), p.date_paiement ? `le ${fmtDate(p.date_paiement)}` : ''].filter(Boolean).join(' · '),
                `<span class="pill ${p.statut === 'valide' ? 'pill-success' : 'pill-warning'}">${esc(p.statut || '—')}</span>`,
            )).join('')
            : '<p class="muted">Aucun paiement enregistré.</p>';

        const attestations = (workflow.attestations || []).length
            ? workflow.attestations.map((a) => docRow(
                `Attestation ${a.numero_attestation || `#${a.id}`}`,
                [esc(a.type_attestation || ''), a.created_at ? `créée le ${fmtDate(a.created_at)}` : ''].filter(Boolean).join(' · '),
                `<span class="pill ${a.est_valide ? 'pill-success' : 'pill-warning'}">${a.est_valide ? 'Valide' : 'En attente'}</span>`,
            )).join('')
            : '<p class="muted">Aucune attestation générée.</p>';

        const questionnaires = (workflow.questionnaires || []).length
            ? workflow.questionnaires.map((q) => docRow(
                `Questionnaire ${esc(q.type || 'médical')}`,
                q.created_at ? `rempli le ${fmtDate(q.created_at)}` : '',
            )).join('')
            : '<p class="muted">Aucun questionnaire.</p>';

        const DOC_LABELS = {
            passport: 'Passeport',
            id_card: "Carte d'identité",
            residence_permit: 'Carte de résident',
            travel_booking: 'Réservation du voyage',
            photo_identity: "Photo d'identité",
            other: 'Autre',
        };
        const documents = (workflow.documents_projet_voyage || []).length
            ? workflow.documents_projet_voyage.map((doc) => {
                const typeLabel = DOC_LABELS[doc.doc_type] || doc.display_name || doc.doc_type;
                const name = doc.doc_type === 'other' ? (doc.display_name || typeLabel) : typeLabel;
                const link = doc.download_url
                    ? `<a href="${esc(doc.download_url)}" target="_blank" rel="noopener">Ouvrir</a>`
                    : '<span class="muted">—</span>';
                return docRow(name, [esc(typeLabel), doc.uploaded_at ? `déposé le ${fmtDate(doc.uploaded_at)}` : ''].filter(Boolean).join(' · '), link);
            }).join('')
            : '<p class="muted">Aucune pièce justificative déposée.</p>';

        return {
            title: `Dossier ${numero}`,
            badgeHtml: statutBadge(ws.statut || subscription.statut),
            bodyHtml:
                grid +
                validations +
                block('Questionnaires médicaux', questionnaires) +
                block('Paiements', paiements) +
                block('Attestations', attestations) +
                block('Pièces justificatives du voyage', documents),
        };
    }

    // ---------- Builder : workflow de sinistre (portail assureur sinistres) ----------

    const SINISTRE_STEP_STATUS = {
        pending: { cls: 'pending', label: 'En attente', pill: 'pill-warning' },
        in_progress: { cls: 'pending', label: 'En cours', pill: 'pill-warning' },
        completed: { cls: 'approved', label: 'Terminé', pill: 'pill-success' },
        cancelled: { cls: 'rejected', label: 'Annulé', pill: 'pill-danger' },
        skipped: { cls: 'skipped', label: 'Ignoré', pill: 'pill-warning' },
    };

    function renderSinistreWorkflow(sinistre, workflowSteps) {
        sinistre = sinistre || {};
        const user = (sinistre.souscription || {}).user || {};
        const produit = ((sinistre.souscription || {}).produit_assurance || {}).nom;
        const numero = sinistre.numero_sinistre || `Sinistre #${sinistre.id}`;

        const grid = `<div class="dossier-grid">
            ${card('Sinistre',
                row('N° sinistre', sinistre.numero_sinistre) +
                row("N° d'alerte", (sinistre.alerte || {}).numero_alerte) +
                row('Statut', sinistre.statut))}
            ${card('Bénéficiaire',
                row('Nom', user.full_name || user.email) +
                row('Produit', produit))}
        </div>`;

        const sorted = (workflowSteps || []).slice().sort((a, b) => (a.ordre || 0) - (b.ordre || 0));
        const stepsHtml = sorted.length
            ? sorted.map((s) => {
                const st = SINISTRE_STEP_STATUS[s.statut] || { cls: 'pending', label: s.statut, pill: 'pill-warning' };
                const meta = [
                    esc(s.description || ''),
                    s.completed_at ? `terminé le ${fmtDate(s.completed_at)}` : '',
                ].filter(Boolean).join(' · ');
                return docRow(
                    `${s.ordre ? `${s.ordre} · ` : ''}${s.titre || 'Étape'}`,
                    meta,
                    `<span class="pill ${st.pill}">${esc(st.label)}</span>`,
                );
            }).join('')
            : '<p class="muted">Aucune étape de workflow.</p>';

        return {
            title: `Dossier ${numero}`,
            badgeHtml: statutBadge(sinistre.statut),
            bodyHtml: grid + block('Étapes du workflow', stepsHtml),
        };
    }

    window.MhWorkflowDrawer = {
        open, close, setTitle, setBadge, setContent, showError,
        esc, fmtDate, fmtAmount,
        row, card, block, step, docRow, validationPill, statutBadge,
        renderSouscriptionWorkflow, renderSinistreWorkflow,
    };
})();
