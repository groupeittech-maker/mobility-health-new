// Détails de l'alerte — centre d'alertes urgence (maquette back-office).
// Endpoints : GET /alertes/{id}/detail-complet, /etablissements-proches,
// /notes, /statut, /statut-medical, /transfer, /prevenir-hopital, /action.
(function () {
    'use strict';

    const STEPS = ['Réception', 'Évaluation', 'Orientation', 'Prise en charge', 'Suivi', 'Clôture'];
    let alerteId = null;
    let detail = null;
    let facilities = [];
    let selectedHospitalId = null;
    let map = null;
    let timerInterval = null;

    function $(id) { return document.getElementById(id); }

    function toast(msg, isError) {
        const t = $('toast');
        t.textContent = msg;
        t.className = 'toast show' + (isError ? ' error' : '');
        setTimeout(() => { t.className = 'toast'; }, 3500);
    }

    function fmtDateTime(iso) {
        if (!iso) return '—';
        const d = new Date(iso);
        return d.toLocaleDateString('fr-FR') + ' à ' + d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    }

    function fmtTime(iso) {
        if (!iso) return '—';
        return new Date(iso).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    }

    function esc(v) {
        const d = document.createElement('div');
        d.textContent = v == null ? '' : String(v);
        return d.innerHTML;
    }

    // ---------- Timer ----------
    function startTimer(createdAtIso) {
        const start = new Date(createdAtIso).getTime();
        function tick() {
            const diff = Math.max(0, Date.now() - start);
            const h = String(Math.floor(diff / 3600000)).padStart(2, '0');
            const m = String(Math.floor((diff % 3600000) / 60000)).padStart(2, '0');
            const s = String(Math.floor((diff % 60000) / 1000)).padStart(2, '0');
            $('alertTimer').textContent = `${h}:${m}:${s}`;
        }
        tick();
        if (timerInterval) clearInterval(timerInterval);
        timerInterval = setInterval(tick, 1000);
    }

    // ---------- Stepper ----------
    function renderStepper(current) {
        const wrap = $('stepper');
        wrap.innerHTML = '';
        STEPS.forEach((label, i) => {
            const n = i + 1;
            const el = document.createElement('div');
            el.className = 'ad-step' + (n < current ? ' done' : n === current ? ' current' : '');
            el.innerHTML = `<span class="dot">${n < current ? '✓' : n}</span><span>${label}</span>`;
            wrap.appendChild(el);
            if (n < STEPS.length) {
                const sep = document.createElement('div');
                sep.className = 'ad-step-sep';
                wrap.appendChild(sep);
            }
        });
    }

    // ---------- Detail rendering ----------
    function renderDetail(d) {
        detail = d;
        const a = d.alerte;
        $('alertNumero').textContent = a.numero_alerte || `#${a.id}`;
        const pr = $('alertPriorite');
        pr.textContent = (a.priorite || 'normale').charAt(0).toUpperCase() + (a.priorite || 'normale').slice(1);
        pr.className = 'ad-badge ' + (a.priorite || 'normale');
        $('alertDate').textContent = 'Reçue le ' + fmtDateTime(a.created_at);
        startTimer(a.created_at);
        renderStepper(d.etape_courante || 1);

        const as = d.assure || {};
        $('insuredName').textContent = as.nom || '—';
        $('insuredInitials').textContent = (as.nom || 'U').split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase();
        $('insuredType').textContent = as.type_contrat ? `Bénéficiaire — ${as.type_contrat}` : 'Bénéficiaire principal';
        $('kvNumeroAssure').textContent = as.numero_assure || '—';
        $('kvNaissance').textContent = as.date_naissance ? `${as.date_naissance}${as.age != null ? ` (${as.age} ans)` : ''}` : '—';
        $('kvNationalite').textContent = as.nationalite || '—';
        $('kvPasseport').textContent = as.numero_passeport || '—';
        $('kvTel').textContent = as.telephone || '—';
        $('kvEmail').textContent = as.email || '—';
        $('kvContrat').textContent = as.type_contrat || '—';
        $('kvCouverture').textContent = as.date_debut_couverture && as.date_fin_couverture
            ? `${as.date_debut_couverture} – ${as.date_fin_couverture}` : '—';

        $('kvType').textContent = 'Urgence médicale';
        $('kvDateHeure').textContent = fmtDateTime(a.created_at);
        $('kvLieu').textContent = a.adresse || '—';
        $('kvGps').textContent = `${a.latitude}, ${a.longitude}`;
        $('kvMotif').textContent = a.description ? a.description.slice(0, 80) : '—';
        $('kvDescription').textContent = a.description || '—';
        if (d.sinistre_id) {
            $('kvSinistre').innerHTML = `<a href="sinistre-detail.html?id=${d.sinistre_id}" style="color:#4e267c;font-weight:700">${esc(d.numero_sinistre || 'SIN-' + d.sinistre_id)} →</a>`;
        } else {
            $('kvSinistre').textContent = 'Non créé';
        }

        const docs = d.documents || [];
        $('docCount').textContent = docs.length;
        $('docsRow').innerHTML = docs.length
            ? docs.map(doc => `<a class="doc-chip" href="${esc(doc.url)}" target="_blank" rel="noopener">📎 ${esc(doc.file_name || doc.type)}</a>`).join('')
            : '<span style="font-size:.75rem;color:#8a8fa3">Aucun document</span>';

        $('commPhone').textContent = as.telephone || '—';

        renderStatutMedical(d.statut_medical);
        renderNotes(d.notes || []);
        renderTimeline(d.timeline || []);
        updateActionButtons(d);
        renderMap(a, d.hospital_assigne);
        renderGeoBanner(d.geo);
        renderCareDocuments(d.care_documents || []);
        renderTracker(d);
        $('openMapsLink').href = `https://www.google.com/maps/search/?api=1&query=${a.latitude},${a.longitude}`;
    }

    // ---------- Suspicion géographique (A10) ----------
    function renderGeoBanner(geo) {
        const banner = $('geoBanner');
        if (!banner) return;
        if (!geo || !geo.coherence || geo.coherence === 'non_verifiable') {
            banner.hidden = true;
            return;
        }
        banner.hidden = false;
        if (geo.coherence === 'incoherente') {
            banner.className = 'geo-banner geo-banner--incoherente';
            const dist = geo.distance_km != null ? ` (~${geo.distance_km} km)` : '';
            banner.innerHTML = `⚠️ <span><strong>Position GPS incohérente</strong> avec la destination déclarée${geo.destination ? ` « ${esc(geo.destination)} »` : ''}${dist} — vérifier l'alerte avant prise en charge.</span>`;
        } else {
            banner.className = 'geo-banner geo-banner--coherente';
            banner.innerHTML = `✓ <span>Position cohérente avec la destination déclarée${geo.destination ? ` « ${esc(geo.destination)} »` : ''}.</span>`;
        }
    }

    // ---------- Bons & avenants ----------
    const CARE_DOC_LABELS = {
        bpcu: 'Bon de prise en charge', brpcu: 'Refus de prise en charge',
        bh: "Bon d'hospitalisation", bph: "Prolongation d'hospitalisation",
        bs: 'Bulletin de sortie', brs: 'Rapatriement sanitaire',
        ars: 'Retour de rapatriement', brf: 'Rapatriement funéraire',
        arf: 'Attestation funéraire',
    };
    const CARE_VALIDATION_LABELS = {
        valide: 'Validé', refuse: 'Refusé', en_attente: 'En attente', non_requise: '—',
    };

    function renderCareDocuments(docs) {
        const card = $('careDocsCard');
        const body = $('careDocsBody');
        if (!card || !body) return;
        if (!docs.length) { card.hidden = true; return; }
        card.hidden = false;
        body.innerHTML = docs.map((doc) => {
            const label = CARE_DOC_LABELS[(doc.type || '').toLowerCase()] || doc.type;
            const vs = doc.validation_status || 'non_requise';
            return `<tr>
                <td><strong>${esc(doc.numero || '—')}</strong></td>
                <td>${esc(label)}</td>
                <td>${fmtDateTime(doc.issued_at)}</td>
                <td>${esc(doc.status || '—')}</td>
                <td><span class="cd-badge cd-badge--${vs}">${esc(CARE_VALIDATION_LABELS[vs] || vs)}</span></td>
                <td><a class="cd-pdf" href="#" onclick="openCareDocPdf(event, ${doc.id}); return false;">PDF</a></td>
            </tr>`;
        }).join('');
    }

    window.openCareDocPdf = function (event, documentId) {
        event.preventDefault();
        const token = localStorage.getItem('access_token') || localStorage.getItem('token');
        fetch(`${API_BASE_URL}/mhc/care-documents/${documentId}/pdf`, {
            headers: token ? { Authorization: `Bearer ${token}` } : {},
        })
            .then((res) => { if (!res.ok) throw new Error('PDF indisponible'); return res.blob(); })
            .then((blob) => window.open(URL.createObjectURL(blob), '_blank', 'noopener'))
            .catch((err) => toast(err.message || "Impossible d'ouvrir le PDF.", true));
    };

    // ---------- Suivi de prise en charge (frise + « à vous d'agir ») ----------
    function renderTracker(d) {
        const card = $('workflowCard');
        const container = $('workflowTrackerContent');
        if (!card || !container || !window.MhWorkflowTracker) return;
        const steps = d.workflow_steps || [];
        if (!steps.length) { card.hidden = true; return; }
        card.hidden = false;
        window.MhWorkflowTracker.bindCollapse(container);
        window.MhWorkflowTracker.render(container, {
            steps,
            documents: (d.care_documents || []).map((doc) => ({ ...doc, document_type: doc.type })),
            currentRole: (localStorage.getItem('user_role') || '').toLowerCase().trim(),
            careDocumentPdfUrl: () => null,
        });
    }

    function updateActionButtons(d) {
        const types = new Set((d.timeline || []).map(e => e.type));
        const closed = ['resolue', 'annulee', 'cloturee'].includes(d.alerte && d.alerte.statut);
        const decided = types.has('accord_prise_en_charge') || types.has('prise_en_charge') || types.has('refus');
        const b = $('btnPriseEnCharge');
        if (!b) return;
        if (decided || closed) {
            b.disabled = true;
            if (decided) b.textContent = '📋 Accord du médecin-conseil enregistré';
        } else {
            b.disabled = false;
        }
    }

    function renderStatutMedical(sm) {
        sm = sm || {};
        const etat = $('smEtat');
        etat.textContent = sm.etat_patient || 'Non renseigné';
        etat.className = 'sm-badge ' + (sm.etat_patient === 'Conscient' ? 'conscient' : 'autre');
        $('smSymptomes').textContent = sm.motifs_symptomes || 'Non renseignés';
        $('smBesoins').textContent = sm.besoins_immediats || 'Non renseignés';
        $('smAllergies').textContent = sm.allergies_connues || 'Non renseignées';
        $('smTraitements').textContent = sm.traitements_en_cours || 'Non renseignés';
        // Pré-remplir le modal
        $('smEtatInput').value = sm.etat_patient || '';
        $('smSymptomesInput').value = sm.motifs_symptomes || '';
        $('smBesoinsInput').value = sm.besoins_immediats || '';
        $('smAllergiesInput').value = sm.allergies_connues || '';
        $('smTraitementsInput').value = sm.traitements_en_cours || '';
    }

    function renderNotes(notes) {
        $('notesList').innerHTML = notes.length
            ? notes.map(n => `<div class="note-item">${esc(n.note)}<div class="meta">${esc(n.author_name || '—')} · ${fmtDateTime(n.created_at)}</div></div>`).join('')
            : '<div style="font-size:.75rem;color:#8a8fa3">Aucune note</div>';
    }

    function renderTimeline(events) {
        $('timeline').innerHTML = events.length
            ? events.map(e => `<div class="tl-item"><span class="tl-time">${fmtTime(e.created_at)}</span> · ${esc(e.label)}${e.actor_name ? ` <span class="tl-actor">· ${esc(e.actor_name)}</span>` : ''}</div>`).join('')
            : '<div style="font-size:.75rem;color:#8a8fa3">—</div>';
    }

    function renderMap(a, assigned) {
        if (typeof L === 'undefined') return;
        if (!map) {
            map = L.map('alertMap').setView([a.latitude, a.longitude], 13);
            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' }).addTo(map);
        }
        map.eachLayer(l => { if (l instanceof L.Marker) map.removeLayer(l); });
        const pin = L.divIcon({
            className: '',
            html: '<div style="width:18px;height:18px;border-radius:50%;background:#e23d3d;border:3px solid #fff;box-shadow:0 0 0 2px #e23d3d"></div>',
            iconSize: [18, 18], iconAnchor: [9, 9],
        });
        L.marker([a.latitude, a.longitude], { icon: pin }).addTo(map).bindPopup("Position du bénéficiaire");
        facilities.forEach(h => {
            if (h.latitude == null || h.longitude == null) return;
            const hico = L.divIcon({
                className: '',
                html: '<div style="width:20px;height:20px;border-radius:4px;background:#2d5bd7;color:#fff;display:grid;place-items:center;font-size:11px;font-weight:700;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.3)">H</div>',
                iconSize: [20, 20], iconAnchor: [10, 10],
            });
            L.marker([h.latitude, h.longitude], { icon: hico }).addTo(map)
                .bindPopup(`<b>${esc(h.nom)}</b><br>${h.distance_km} km · ~${h.temps_min} min`);
        });
    }

    function renderFacilities() {
        const body = $('facBody');
        if (!facilities.length) {
            body.innerHTML = '<tr><td colspan="6" style="color:#8a8fa3">Aucun établissement trouvé</td></tr>';
            return;
        }
        body.innerHTML = facilities.map(h => `
            <tr>
                <td><strong>${esc(h.nom)}</strong><br><span style="color:#8a8fa3;font-size:.7rem">${esc(h.ville || h.adresse || '')}</span></td>
                <td>${h.distance_km} km</td>
                <td>${h.temps_min} min</td>
                <td>${(h.specialites || []).slice(0, 2).map(esc).join('<br>') || '—'}</td>
                <td><span class="fac-status">${esc(h.disponibilite)}</span></td>
                <td class="table-actions">${h.id === selectedHospitalId
                    ? '<span class="fac-select selected" style="display:inline-block;padding:.3rem .7rem;font-size:.75rem">Sélectionné</span>'
                    : `<select class="action-select"><option value="">⚙️ Actions</option><option data-act="pick-hospital" data-arg="${h.id}">☑️ Sélectionner</option></select>`}</td>
            </tr>`).join('');
    }

    window.mhRowAction = function (act, arg) {
        if (act === 'pick-hospital') {
            selectedHospitalId = parseInt(arg, 10);
            renderFacilities();
        }
    };

    async function reload() {
        detail = await apiCall(`/alertes/${alerteId}/detail-complet`);
        renderDetail(detail);
    }

    // ---------- Actions ----------
    function wireActions() {
        $('editStatutMedical').addEventListener('click', e => { e.preventDefault(); $('smModal').classList.add('open'); });
        $('btnSaveSm').addEventListener('click', async () => {
            try {
                await apiCall(`/alertes/${alerteId}/statut-medical`, {
                    method: 'PUT',
                    body: JSON.stringify({
                        etat_patient: $('smEtatInput').value || null,
                        motifs_symptomes: $('smSymptomesInput').value || null,
                        besoins_immediats: $('smBesoinsInput').value || null,
                        allergies_connues: $('smAllergiesInput').value || null,
                        traitements_en_cours: $('smTraitementsInput').value || null,
                    }),
                });
                $('smModal').classList.remove('open');
                toast('Statut médical enregistré');
                await reload();
            } catch (err) { toast(err.message || 'Erreur', true); }
        });

        document.querySelectorAll('[data-close]').forEach(b =>
            b.addEventListener('click', () => b.closest('.modal-backdrop').classList.remove('open')));

        $('btnAddNote').addEventListener('click', async () => {
            const v = $('noteInput').value.trim();
            if (!v) return;
            try {
                await apiCall(`/alertes/${alerteId}/notes`, { method: 'POST', body: JSON.stringify({ note: v }) });
                $('noteInput').value = '';
                await reload();
            } catch (err) { toast(err.message || 'Erreur', true); }
        });
        $('noteInput').addEventListener('keydown', e => { if (e.key === 'Enter') $('btnAddNote').click(); });

        // Communication — liens natifs
        const phone = () => (detail?.assure?.telephone || '').replace(/\s+/g, '');
        $('commAppel').addEventListener('click', () => { window.location.href = 'tel:' + phone(); });
        $('btnCall').addEventListener('click', () => { window.location.href = 'tel:' + phone(); });
        $('commSms').addEventListener('click', () => { window.location.href = 'sms:' + phone(); });
        $('commWa').addEventListener('click', () => { window.open('https://wa.me/' + phone().replace(/^\+/, ''), '_blank'); });
        $('commEmail').addEventListener('click', () => { window.location.href = 'mailto:' + (detail?.assure?.email || ''); });

        // Bandeau d'actions — seule la prise en charge directe déclenche
        // la chaîne concrète (numéro de sinistre, décision, admission).
        $('btnPriseEnCharge').addEventListener('click', () => doAction('prise_en_charge'));
    }

    async function doAction(action) {
        try {
            const r = await apiCall(`/alertes/${alerteId}/action`, { method: 'POST', body: JSON.stringify({ action }) });
            toast(r.label || 'Action effectuée');
            await reload();
        } catch (err) { toast(err.message || 'Erreur', true); }
    }

    // ---------- Init ----------
    // La prise en charge est réservée au pôle médical (matrice des permissions) :
    // masquer le bloc pour les autres rôles (opérateurs SOS, agent sinistre…).
    function applyPriseEnChargePermission() {
        const role = (localStorage.getItem('user_role') || '').toLowerCase().trim();
        const allowed = ['admin', 'medecin_conseil', 'agent_medical_partenaire',
                         'agent_medical_mhc', 'medical_reviewer', 'superviseur_affaires_medicales'];
        if (!allowed.includes(role)) {
            const btn = $('btnPriseEnCharge');
            if (btn) btn.closest('.action-card').style.display = 'none';
        }
    }

    document.addEventListener('DOMContentLoaded', async () => {
        applyPriseEnChargePermission();
        const ok = await requireAuth();
        if (!ok) return;
        const params = new URLSearchParams(window.location.search);
        alerteId = params.get('id') || params.get('alerte_id');
        if (!alerteId) {
            toast('Aucune alerte spécifiée', true);
            return;
        }
        wireActions();
        try {
            await reload();
            facilities = await apiCall(`/alertes/${alerteId}/etablissements-proches?limit=6`);
            renderFacilities();
            renderMap(detail.alerte, detail.hospital_assigne);
        } catch (err) {
            toast(err.message || 'Erreur de chargement', true);
        }
    });
})();
