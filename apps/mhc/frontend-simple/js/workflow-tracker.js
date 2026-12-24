/**
 * Suivi visuel du workflow sinistre — composant partagé.
 *
 * Les 16 étapes plates étaient illisibles : étapes manuelles figées « en cours »
 * alors que la suite est terminée, branche « fausse alerte » affichée en attente
 * à vie, aucun lien avec les documents générés. Ce composant regroupe les étapes
 * en phases, calcule la position réelle du dossier et attache les documents
 * (BPCU, facture…) aux étapes qui les produisent.
 *
 * Usage : window.MhWorkflowTracker.render(container, { steps, documents, invoice, careDocumentPdfUrl })
 */
(function () {
    'use strict';

    const PHASES = [
        { key: 'alerte', titre: 'Alerte & activation', steps: [1, 2, 3, 4, 5] },
        { key: 'mobilisation', titre: 'Mobilisation terrain', steps: [6, 7] },
        { key: 'validation', titre: 'Validation médicale & prise en charge', steps: [8, 9, 10, 11, 12] },
        { key: 'facturation', titre: 'Facturation & clôture', steps: [13, 14, 15, 16] },
    ];

    const ACTORS = {
        1: 'Bénéficiaire', 2: 'Centre des opérations MHC', 3: 'Médecin-conseil', 4: 'Centre des opérations',
        5: 'Centre des opérations', 6: 'Réception de l’hôpital', 7: 'Médecin-conseil', 8: 'Automatique',
        9: 'Médecin-conseil', 10: 'Médecin-conseil', 11: 'Médecin-conseil',
        12: 'Médecin hospitalier → médecin-conseil', 13: 'Comptable de l’hôpital',
        14: 'Médecin-conseil', 15: 'Affaires médicales MHC', 16: 'Comptabilité MHC',
    };

    const CONDITIONAL_STEP = 'suspension_si_fausse';
    /** Étapes retirées du workflow — jamais affichées ni comptées. */
    const REMOVED_STEPS = new Set(['ambulance_en_route']);
    /**
     * Seules ces annulations reflètent un sinistre annulé : le rejet de la
     * vérification bascule le dossier en « annule » (branche fausse alerte).
     * Les autres étapes annulées (facture rejetée, étape retirée…) sont des
     * événements de parcours, pas une suspension du dossier.
     */
    const CANCELLATION_STEPS = new Set(['verification_urgence', 'validation_et_numero_sinistre']);

    /** Type de document de prise en charge → étape qui le produit. */
    const DOC_TYPE_TO_STEP = {
        bpcu: 11, brpcu: 11,
        bh: 12, bph: 12, bs: 12, brs: 12, ars: 12, brf: 12, arf: 12,
    };

    const DOC_TYPE_LABELS = {
        bpcu: 'Bon de prise en charge',
        brpcu: 'Refus de prise en charge',
        bh: 'Bon d’hospitalisation',
        bph: 'Prolongation d’hospitalisation',
        bs: 'Bulletin de sortie',
        brs: 'Rapatriement sanitaire',
        ars: 'Retour de rapatriement',
        brf: 'Rapatriement funéraire',
        arf: 'Attestation funéraire',
    };

    /**
     * Profils responsables de chaque étape — utilisé pour la bannière
     * « C'est à vous d'agir » quand l'étape courante appartient au rôle
     * de l'utilisateur connecté.
     */
    const ACTOR_ROLES = {
        alerte_declenchee: ['user', 'voyageur'],
        centre_ops_notifie: ['sos_operator', 'agent_sinistre_mh', 'superviseur_technique'],
        medecin_notifie: ['medecin_referent_mh'],
        localisation_assure: ['sos_operator', 'agent_sinistre_mh', 'medecin_referent_mh'],
        activation_hopital: ['sos_operator', 'agent_sinistre_mh'],
        medecin_en_route: ['medecin_referent_mh'],
        partage_donnees_medicales: [],
        verification_urgence: ['medecin_referent_mh', 'medecin_hopital', 'doctor'],
        suspension_si_fausse: [],
        validation_et_numero_sinistre: ['medecin_referent_mh'],
        rapport_sejour_valide: ['medecin_hopital', 'doctor', 'medecin_referent_mh'],
        facture_emise: ['agent_comptable_hopital', 'hospital_admin'],
        validation_facture_medicale: ['medecin_referent_mh'],
        validation_facture_sinistre: [
            'medecin_referent_mh', 'agent_medical_mhc', 'medical_reviewer',
            'superviseur_affaires_medicales', 'agent_sinistre_mh',
        ],
        validation_facture_comptable: ['agent_comptable_mh', 'superviseur_comptable'],
    };

    // Groupes validateurs MHC → rôles applicatifs (même mapping que hospital-alert-details).
    const VALIDATOR_GROUP_ROLES = {
        'Médecin-conseil': ['medecin_referent_mh'],
        'Partenaire-Santé': ['medecin_hopital', 'hospital_admin', 'agent_reception_hopital', 'doctor'],
        'Pôle médical MHC': ['medical_reviewer', 'agent_medical_mhc', 'superviseur_affaires_medicales', 'agent_conformite_medical'],
    };

    function roleCanValidateDoc(role, doc) {
        if ((doc.validation_status || 'non_requise') !== 'en_attente') return false;
        if (role === 'admin') return true;
        return (doc.validations_requises || []).some((label) => (VALIDATOR_GROUP_ROLES[label] || []).includes(role));
    }

    /**
     * Bannière d'action personnalisée : signale à l'utilisateur connecté qu'une
     * action l'attend (validation de bon en cours ou étape de son ressort),
     * sinon qui doit agir ensuite.
     */
    function buildActionBanner(pos, documents, currentRole) {
        if (!pos.current || pos.cancelled || pos.allDone) return '';
        const items = [];
        const pendingDocs = currentRole
            ? (documents || []).filter((d) => roleCanValidateDoc(currentRole, d))
            : [];
        pendingDocs.forEach((doc) => {
            const label = DOC_TYPE_LABELS[(doc.document_type || '').toLowerCase()] || doc.document_type;
            items.push(`valider ${label}${doc.numero ? ` ${escapeHtml(doc.numero)}` : ''}`);
        });
        const stepRoles = ACTOR_ROLES[pos.current.step_key] || [];
        const isViewerStep = currentRole === 'admin' || stepRoles.includes(currentRole);
        if (!items.length && !isViewerStep) {
            const actor = ACTORS[pos.current.ordre] || 'un autre intervenant';
            return `<div class="wft-action wft-action--wait">En attente d'action : <strong>${escapeHtml(actor)}</strong></div>`;
        }
        if (isViewerStep) items.unshift(`réaliser l'étape « ${escapeHtml(pos.current.titre)} »`);
        return `<div class="wft-action wft-action--todo"><strong>C'est à vous d'agir</strong> — ${items.join(' · ')}</div>`;
    }

    function escapeHtml(text) {
        if (text === null || text === undefined) return '';
        return String(text)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
    }

    function formatDateTime(value) {
        if (!value) return '';
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return '';
        return d.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' });
    }

    /**
     * Étape « courante » = la plus avancée en cours ; sinon la première en attente
     * après la dernière terminée. Les étapes manuelles figées (médecin
     * en route) alors qu'une étape plus tardive est terminée sont marquées
     * « non confirmée » plutôt que de bloquer la lecture.
     */
    function computePosition(steps) {
        const main = steps.filter((s) => s.step_key !== CONDITIONAL_STEP && !REMOVED_STEPS.has(s.step_key));
        const maxCompleted = Math.max(0, ...main.filter((s) => s.statut === 'completed').map((s) => s.ordre));
        // Les étapes manuelles restées « en cours » alors que des étapes plus tardives
        // sont terminées ne représentent pas la position réelle : on les ignore.
        const inProgress = main.filter((s) => s.statut === 'in_progress' && s.ordre >= maxCompleted);
        let current = null;
        if (inProgress.length) {
            current = inProgress.reduce((a, b) => (a.ordre > b.ordre ? a : b));
        } else {
            current = main.find((s) => s.statut !== 'completed' && s.statut !== 'cancelled') || null;
        }
        const allDone = main.every((s) => s.statut === 'completed' || s.statut === 'cancelled');
        const cancelled =
            main.some((s) => s.statut === 'cancelled' && CANCELLATION_STEPS.has(s.step_key)) ||
            steps.some((s) => s.step_key === CONDITIONAL_STEP && s.statut === 'completed');
        const doneCount = main.filter((s) => s.statut === 'completed').length;
        return { current, allDone, cancelled, doneCount, total: main.length, maxCompleted };
    }

    function stepDisplayState(step, maxCompleted) {
        if (step.statut === 'completed') return { cls: 'done', label: 'Terminé' };
        if (step.statut === 'cancelled') return { cls: 'cancelled', label: 'Annulé' };
        if (step.statut === 'in_progress') {
            // Étape manuelle dépassée par la suite du workflow : pas une vraie position.
            if (step.ordre < maxCompleted) return { cls: 'stale', label: 'Non confirmée' };
            return { cls: 'current', label: 'En cours' };
        }
        return { cls: 'pending', label: 'À venir' };
    }

    function documentsForStep(documents, ordre) {
        return (documents || []).filter((doc) => DOC_TYPE_TO_STEP[(doc.document_type || '').toLowerCase()] === ordre);
    }

    function render(container, options = {}) {
        if (!container) return;
        const steps = [...(options.steps || [])]
            .filter((s) => !REMOVED_STEPS.has(s.step_key))
            .sort((a, b) => a.ordre - b.ordre);
        if (!steps.length) {
            container.innerHTML = '<p class="muted">Aucune étape disponible.</p>';
            return;
        }
        const documents = options.documents || [];
        const invoice = options.invoice || null;
        const pdfUrl = options.careDocumentPdfUrl || null;
        const pos = computePosition(steps);
        const conditional = steps.find((s) => s.step_key === CONDITIONAL_STEP);

        // ---- En-tête : position réelle du dossier
        let headText;
        let headCls;
        if (pos.cancelled) {
            headText = 'Dossier suspendu ou annulé';
            headCls = 'wft-head--cancelled';
        } else if (pos.allDone) {
            headText = 'Dossier clôturé — facture réglée';
            headCls = 'wft-head--done';
        } else if (pos.current) {
            headText = `Étape ${pos.current.ordre} sur ${pos.total} — ${pos.current.titre}`;
            headCls = 'wft-head--active';
        } else {
            headText = 'En attente de démarrage';
            headCls = '';
        }
        const pct = Math.round((pos.doneCount / pos.total) * 100);
        const actionBanner = buildActionBanner(pos, documents, options.currentRole || null);

        // ---- Branche fausse alerte : repliée, visible seulement si déclenchée
        let branchHtml = '';
        if (conditional) {
            const triggered = conditional.statut === 'completed' || conditional.statut === 'in_progress';
            if (triggered) {
                branchHtml = `
                <div class="wft-branch wft-branch--triggered">
                    <strong>Branche « fausse alerte » déclenchée</strong>
                    <span>La prise en charge a été suspendue après vérification de l'urgence.</span>
                </div>`;
            }
        }

        // ---- Phases
        const phasesHtml = PHASES.map((phase) => {
            const phaseSteps = steps.filter((s) => phase.steps.includes(s.ordre) && s.step_key !== CONDITIONAL_STEP);
            if (!phaseSteps.length) return '';
            const doneInPhase = phaseSteps.filter((s) => s.statut === 'completed').length;
            const phaseDone = doneInPhase === phaseSteps.length;
            const hasCurrent = pos.current && phaseSteps.some((s) => s.ordre === pos.current.ordre);
            const rows = phaseSteps.map((step) => {
                const state = stepDisplayState(step, pos.maxCompleted);
                const docs = documentsForStep(documents, step.ordre);
                const docsHtml = docs.map((doc) => {
                    const label = DOC_TYPE_LABELS[(doc.document_type || '').toLowerCase()] || doc.document_type;
                    const href = pdfUrl ? pdfUrl(doc) : null;
                    const inner = `${escapeHtml(label)}${doc.numero ? ` · ${escapeHtml(doc.numero)}` : ''}`;
                    return href
                        ? `<a class="wft-doc" href="${escapeHtml(href)}" target="_blank" rel="noopener">${inner}</a>`
                        : `<span class="wft-doc">${inner}</span>`;
                }).join('');
                const invoiceHtml = (step.ordre === 13 && invoice)
                    ? `<span class="wft-doc">Facture · ${escapeHtml(invoice.numero_facture || '')} — ${escapeHtml(invoice.statut || '')}</span>`
                    : '';
                const isCurrent = pos.current && pos.current.ordre === step.ordre && state.cls === 'current';
                return `
                <li class="wft-step wft-step--${state.cls}${isCurrent ? ' is-current' : ''}">
                    <span class="wft-step__marker">${state.cls === 'done' ? '✓' : step.ordre}</span>
                    <div class="wft-step__body">
                        <div class="wft-step__line">
                            <strong>${escapeHtml(step.titre)}</strong>
                            <span class="wft-step__status wft-step__status--${state.cls}">${escapeHtml(state.label)}</span>
                        </div>
                        <div class="wft-step__meta">
                            <span>${escapeHtml(ACTORS[step.ordre] || '')}</span>
                            ${step.completed_at ? `<span>· ${escapeHtml(formatDateTime(step.completed_at))}</span>` : ''}
                        </div>
                        ${docsHtml || invoiceHtml ? `<div class="wft-step__docs">${docsHtml}${invoiceHtml}</div>` : ''}
                    </div>
                </li>`;
            }).join('');
            const collapsed = !hasCurrent;
            return `
            <section class="wft-phase${phaseDone ? ' wft-phase--done' : ''}${hasCurrent ? ' wft-phase--active' : ''}${collapsed ? ' wft-phase--collapsed' : ''}">
                <header class="wft-phase__head" role="button" tabindex="0" aria-expanded="${collapsed ? 'false' : 'true'}">
                    <span class="wft-phase__chevron">▸</span>
                    <span class="wft-phase__titre">${escapeHtml(phase.titre)}</span>
                    <span class="wft-phase__count">${doneInPhase}/${phaseSteps.length}</span>
                </header>
                <ol class="wft-steps">${rows}</ol>
            </section>`;
        }).join('');

        container.innerHTML = `
        <div class="wft">
            <div class="wft-head ${headCls}">
                <div class="wft-head__position">${escapeHtml(headText)}</div>
                <div class="wft-head__progress">
                    <div class="wft-head__bar"><span style="width: ${pct}%"></span></div>
                    <span class="wft-head__count">${pos.doneCount}/${pos.total} étapes</span>
                </div>
            </div>
            ${actionBanner}
            ${branchHtml}
            ${phasesHtml}
        </div>`;
    }

    // Repli/dépli des phases au clic (délégation — une seule fois par conteneur).
    function bindCollapse(container) {
        if (!container || container.dataset.wftCollapseBound) return;
        container.dataset.wftCollapseBound = '1';
        const toggle = (event) => {
            const head = event.target.closest && event.target.closest('.wft-phase__head');
            if (!head) return;
            if (event.type === 'keydown' && event.key !== 'Enter' && event.key !== ' ') return;
            event.preventDefault();
            const phase = head.parentElement;
            const collapsed = phase.classList.toggle('wft-phase--collapsed');
            head.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        };
        container.addEventListener('click', toggle);
        container.addEventListener('keydown', toggle);
    }

    window.MhWorkflowTracker = { render, computePosition, bindCollapse };
})();
