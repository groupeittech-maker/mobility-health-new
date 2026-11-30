
function escapeHtml(value) {
    if (value === null || value === undefined) {
        return '';
    }
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

const PORTAL_ALLOWED_ROLES =
    window.ASSUREUR_PRODUCTION_ALLOWED_ROLES || ['production_agent', 'admin'];

const subscriptionsState = {
    entries: [],
    filters: {
        status: 'all',
        search: '',
    },
    selectedSubscriptionId: null,
};

document.addEventListener('DOMContentLoaded', async () => {
    const allowed = await requireAnyRole(PORTAL_ALLOWED_ROLES, 'login.html');
    if (!allowed) {
        return;
    }
    initSectionTabs();
    initSubscriptionsFilters();
    await loadSubscriptions();
});

function initSectionTabs() {
    const tabButtons = document.querySelectorAll('.tab-btn');
    tabButtons.forEach((button) => {
        button.addEventListener('click', () => {
            const sectionId = button.getAttribute('data-section');
            if (!sectionId) {
                return;
            }
            tabButtons.forEach((btn) => btn.classList.toggle('active', btn === button));
            switchSection(sectionId);
        });
    });
}

function switchSection(sectionId) {
    document.querySelectorAll('main .dashboard-section').forEach((section) => {
        section.hidden = section.id !== sectionId;
    });
    if (sectionId === 'workflowSection') {
        loadWorkflowSubscriptions();
    }
}

function initSubscriptionsFilters() {
    const searchInput = document.getElementById('subscriptionSearchInput');
    const statusFilter = document.getElementById('subscriptionStatusFilter');
    const refreshBtn = document.getElementById('subscriptionRefreshBtn');

    searchInput?.addEventListener('input', (event) => {
        subscriptionsState.filters.search = event.target.value.trim().toLowerCase();
        renderSubscriptionsTable();
    });

    statusFilter?.addEventListener('change', (event) => {
        subscriptionsState.filters.status = event.target.value;
        renderSubscriptionsTable();
    });

    refreshBtn?.addEventListener('click', loadSubscriptions);
}

const SUBSCRIPTIONS_PAGE_SIZE = 100;

async function loadSubscriptions() {
    const tbody = document.getElementById('subscriptionsTableBody');
    if (tbody) {
        tbody.innerHTML = `
            <tr>
                <td colspan="7" class="muted">Chargement en cours...</td>
            </tr>
        `;
    }
    try {
        let skip = 0;
        const collected = [];
        while (true) {
            const params = new URLSearchParams();
            params.set('limit', SUBSCRIPTIONS_PAGE_SIZE.toString());
            if (skip) {
                params.set('skip', skip.toString());
            }
            const batch = await apiCall(`/assureur/production/subscriptions?${params.toString()}`);
            const items = Array.isArray(batch) ? batch : [];
            collected.push(...items);
            if (items.length < SUBSCRIPTIONS_PAGE_SIZE) {
                break;
            }
            skip += items.length;
        }
        subscriptionsState.entries = collected;
        renderSubscriptionsTable();
    } catch (error) {
        console.error('Erreur chargement souscriptions:', error);
        showAlert(error.message || 'Impossible de charger les souscriptions.', 'error');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="7" class="muted">Erreur lors du chargement.</td>
                </tr>
            `;
        }
    }
}

function renderSubscriptionsTable() {
    const tbody = document.getElementById('subscriptionsTableBody');
    if (!tbody) {
        return;
    }
    const { status, search } = subscriptionsState.filters;
    const filtered = subscriptionsState.entries.filter((entry) => {
        const matchesStatus = status === 'all' || entry.statut === status;
        const haystack = [
            entry.numero_souscription || '',
            entry.user?.full_name || entry.user?.email || '',
        ]
            .join(' ')
            .toLowerCase();
        const matchesSearch = !search || haystack.includes(search);
        return matchesStatus && matchesSearch;
    });

    if (!filtered.length) {
        tbody.innerHTML = `
            <tr>
                <td colspan="7" class="muted">Aucune souscription trouvée avec les filtres appliqués.</td>
            </tr>
        `;
        return;
    }

    tbody.innerHTML = filtered
        .map((subscription) => {
            const numeroSouscription = subscription.numero_souscription || '—';
            const assure = subscription.user?.full_name || subscription.user?.email || '—';
            const produit = subscription.produit_assurance?.nom || '—';
            const dateDebut = subscription.date_debut ? formatDate(subscription.date_debut) : '—';
            const dateFin = subscription.date_fin ? formatDate(subscription.date_fin) : '—';
            const statutLabel = getStatutLabel(subscription.statut);
            return `
                <tr>
                    <td>${escapeHtml(numeroSouscription)}</td>
                    <td>${escapeHtml(assure)}</td>
                    <td>${escapeHtml(produit)}</td>
                    <td>${escapeHtml(dateDebut)}</td>
                    <td>${escapeHtml(dateFin)}</td>
                    <td>${statutLabel}</td>
                    <td class="table-actions"><select class="action-select"><option value="">⚙️ Actions</option><option data-call="viewSubscriptionWorkflow" data-arg="${subscription.id}">👁 Voir workflow</option></select></td>
                </tr>
            `;
        })
        .join('');
}

function getStatutLabel(statut) {
    const labels = {
        'en_attente': '<span class="pill pill-warning">En attente</span>',
        'pending': '<span class="pill pill-warning">En attente</span>',
        'active': '<span class="pill pill-success">Active</span>',
        'resiliee': '<span class="pill pill-danger">Résiliée</span>',
        'expiree': '<span class="pill pill-secondary">Expirée</span>',
    };
    return labels[statut] || `<span class="pill">${escapeHtml(statut || '—')}</span>`;
}

function formatDate(value) {
    if (!value) {
        return '—';
    }
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
        return '—';
    }
    return date.toLocaleString('fr-FR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
    });
}

async function loadWorkflowSubscriptions() {
    const list = document.getElementById('workflowSubscriptionList');
    const empty = document.getElementById('workflowSubscriptionEmpty');
    const counter = document.getElementById('workflowSubscriptionCount');
    
    if (list) list.innerHTML = '';
    if (empty) empty.hidden = false;
    
    try {
        const data = await apiCall('/assureur/production/subscriptions?limit=100');
        const subscriptions = Array.isArray(data) ? data : [];
        
        if (counter) {
            counter.textContent = `${subscriptions.length} souscription${subscriptions.length > 1 ? 's' : ''}`;
        }
        
        if (!subscriptions.length) {
            if (empty) empty.hidden = false;
            return;
        }
        
        if (empty) empty.hidden = true;
        if (list) {
            list.innerHTML = subscriptions
                .map((subscription) => {
                    const numeroSouscription = subscription.numero_souscription || `Souscription #${subscription.id}`;
                    const assure = subscription.user?.full_name || subscription.user?.email || '—';
                    return `
                        <li class="card-item" onclick="viewSubscriptionWorkflow(${subscription.id})">
                            <div>
                                <strong>${escapeHtml(numeroSouscription)}</strong>
                                <p class="muted">${escapeHtml(assure)}</p>
                            </div>
                            <button type="button" class="btn btn-outline btn-sm" onclick="event.stopPropagation(); viewSubscriptionWorkflow(${subscription.id})">👁 Voir workflow</button>
                        </li>
                    `;
                })
                .join('');
        }
    } catch (error) {
        console.error('Erreur chargement souscriptions workflow:', error);
        showAlert(error.message || 'Impossible de charger les souscriptions.', 'error');
    }
}

async function viewSubscriptionWorkflow(subscriptionId) {
    subscriptionsState.selectedSubscriptionId = subscriptionId;
    MhWorkflowDrawer.open({ title: 'Dossier de souscription' });
    try {
        const subscription = await apiCall(`/assureur/production/subscriptions/${subscriptionId}`);
        const workflow = await apiCall(`/assureur/production/subscriptions/${subscriptionId}/workflow`);
        const rendered = MhWorkflowDrawer.renderSouscriptionWorkflow(subscription, workflow);
        MhWorkflowDrawer.setTitle(rendered.title);
        MhWorkflowDrawer.setBadge(rendered.badgeHtml);
        MhWorkflowDrawer.setContent(rendered.bodyHtml);
    } catch (error) {
        console.error('Erreur chargement workflow:', error);
        MhWorkflowDrawer.showError(error.message || 'Erreur inconnue');
    }
}

function getValidationLabel(validation) {
    const labels = {
        'approved': '<span class="pill pill-success">Approuvé</span>',
        'rejected': '<span class="pill pill-danger">Rejeté</span>',
        'pending': '<span class="pill pill-warning">En attente</span>',
    };
    return labels[validation] || `<span class="pill">${escapeHtml(validation || '—')}</span>`;
}

function formatCurrency(value) {
    if (value === null || value === undefined) {
        return '—';
    }
    const numeric = Number(value);
    if (Number.isNaN(numeric)) {
        return '—';
    }
    return numeric.toLocaleString('fr-FR', {
        style: 'currency',
        currency: 'XAF',
        maximumFractionDigits: 0,
    });
}

