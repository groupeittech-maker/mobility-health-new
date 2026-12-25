// Normalise un numéro saisi : conserve '+' et les chiffres (format E.164).
function normalizePhone(raw) {
    if (!raw) return '';
    const cleaned = String(raw).replace(/[^\d+]/g, '');
    if (!cleaned) return '';
    return cleaned.startsWith('+') ? cleaned : `+${cleaned}`;
}

// Vérifier l'authentification et le rôle admin
(async function() {
    const isValid = await requireBackoffice('index.html');
    if (!isValid) {
        return; // requireRole() a déjà redirigé
    }
})();

// API pour les utilisateurs
const usersAPI = {
    getAll: async () => {
        // Le backend attend une barre oblique finale, sinon le navigateur suit une redirection 307 qui échoue en CORS.
        return apiCall('/users/?limit=1000');
    },
    
    create: async (data) => {
        return apiCall('/users/', {
            method: 'POST',
            body: JSON.stringify(data),
        });
    },
    
    getById: async (id) => {
        return apiCall(`/users/${id}`);
    },
    
    update: async (id, data) => {
        return apiCall(`/users/${id}`, {
            method: 'PUT',
            body: JSON.stringify(data),
        });
    },
    
    delete: async (id) => {
        return apiCall(`/users/${id}`, {
            method: 'DELETE',
        });
    },
    
    resetPassword: async (id, data) => {
        return apiCall(`/users/${id}/reset-password`, {
            method: 'POST',
            body: JSON.stringify(data),
        });
    },
};

const ROLE_OPTIONS = [
    { value: 'admin', label: 'Administrateur' },
    { value: 'user', label: 'Utilisateur' },
    { value: 'doctor', label: 'Médecin' },
    { value: 'hospital_admin', label: 'Admin hôpital' },
    { value: 'production_agent', label: 'Agent production' },
    { value: 'agent_comptable_mh', label: 'Agent comptable MH' },
    { value: 'agent_comptable_assureur', label: 'Agent comptable assureur' },
    { value: 'agent_comptable_courtier', label: 'Agent comptable courtier' },
    { value: 'agent_comptable_hopital', label: 'Agent comptable hôpital' },
    { value: 'agent_sinistre_mh', label: 'Agent sinistre MH' },
    { value: 'agent_sinistre_assureur', label: 'Agent sinistre assureur' },
    { value: 'agent_reception_hopital', label: "Agent réception hôpital" },
    { value: 'medecin_referent_mh', label: 'Médecin-conseil MH' },
    { value: 'medecin_hopital', label: 'Médecin hôpital' },
    // Profils internes MHC (matrice Edition/Contrôle/Consultation)
    { value: 'superviseur_technique', label: 'Superviseur technique' },
    { value: 'agent_conformite_production', label: 'Agent conformité production' },
    { value: 'agent_conformite_sinistre', label: 'Agent conformité sinistre' },
    { value: 'superviseur_affaires_medicales', label: 'Superviseur affaires médicales' },
    { value: 'agent_medical_mhc', label: 'Agent médical MHC' },
    { value: 'agent_conformite_medical', label: 'Agent conformité médical' },
    { value: 'superviseur_comptable', label: 'Superviseur comptabilité et finances' },
    { value: 'agent_conformite_comptable', label: 'Agent conformité comptable' },
    // Profils externes (comptes créés par l'administrateur MHC)
    { value: 'agent_production_assureur', label: 'Agent production (assureur)' },
    { value: 'agent_production_courtier', label: 'Agent production (intermédiaire)' },
    { value: 'assistant_souscription', label: 'Assistant de souscription' },
    { value: 'agent_sinistre_courtier', label: 'Agent sinistre (intermédiaire)' },
    { value: 'agent_medical_assureur', label: 'Agent médical (assureur)' },
    { value: 'agent_verificateur_reassureur', label: 'Agent vérificateur (réassureur)' },
    { value: 'agent_sinistre_tpa', label: 'Agent sinistre (TPA)' },
    { value: 'agent_medical_tpa', label: 'Agent médical (TPA)' },
    { value: 'agent_comptable_tpa', label: 'Agent comptable (TPA)' },
];

// Rôle cible → fonctionnalité « Gestion des comptes » exigée (niveau Édition)
// chez le créateur — miroir de _CREATION_COMPTE_FEATURE dans app/api/v1/users.py.
// La création reste centralisée MHC : superviseur technique (assureur/réassureur/
// intermédiaire), superviseur affaires médicales (médecin-conseil/partenaire
// santé), super admin (tout).
const ROLE_CREATION_FEATURES = {
    medecin_referent_mh: 'comptes_medecins_conseil',
    doctor: 'comptes_medecins_conseil',
    medecin_hopital: 'comptes_partenaires_sante',
    agent_reception_hopital: 'comptes_partenaires_sante',
    agent_comptable_hopital: 'comptes_partenaires_sante',
    hospital_admin: 'comptes_partenaires_sante',
    agent_production_assureur: 'comptes_assureurs',
    agent_sinistre_assureur: 'comptes_assureurs',
    agent_comptable_assureur: 'comptes_assureurs',
    agent_medical_assureur: 'comptes_assureurs',
    agent_production_courtier: 'comptes_intermediaires',
    agent_sinistre_courtier: 'comptes_intermediaires',
    agent_comptable_courtier: 'comptes_intermediaires',
    assistant_souscription: 'comptes_intermediaires',
    agent_verificateur_reassureur: 'comptes_reassureurs',
    agent_sinistre_tpa: 'comptes_intermediaires',
    agent_medical_tpa: 'comptes_intermediaires',
    agent_comptable_tpa: 'comptes_intermediaires',
};

function canCreateRole(roleValue) {
    const perms = window.MhPermissions;
    if (!perms || !perms.can) {
        return true;
    }
    const feature = ROLE_CREATION_FEATURES[roleValue] || 'comptes_utilisateurs';
    return perms.can(feature, 'edition');
}

const resetPasswordContext = {
    userId: null,
    label: '',
};

function getRoleLabel(roleValue) {
    const match = ROLE_OPTIONS.find(option => option.value === roleValue);
    return match ? match.label : roleValue;
}

function formatCreatedAt(value) {
    if (!value) {
        return '—';
    }
    const date = new Date(value);
    if (isNaN(date.getTime())) {
        return '—';
    }
    return date.toLocaleDateString('fr-FR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
    });
}

function populateRoleSelect(selectElement, selectedValue = 'user') {
    if (!selectElement) {
        return;
    }
    
    if (selectedValue && !canCreateRole(selectedValue)) {
        // Défaut : premier rôle que le profil connecté peut créer.
        const firstAllowed = ROLE_OPTIONS.find(o => canCreateRole(o.value));
        if (firstAllowed) {
            selectedValue = firstAllowed.value;
        }
    }

    selectElement.innerHTML = '';
    ROLE_OPTIONS.forEach(option => {
        // Ne proposer que les rôles que le profil connecté peut créer/attribuer
        // (matrice). On conserve le rôle actuel en édition pour l'affichage.
        if (option.value !== selectedValue && !canCreateRole(option.value)) {
            return;
        }
        const opt = document.createElement('option');
        opt.value = option.value;
        opt.textContent = option.label;
        if (option.value === selectedValue) {
            opt.selected = true;
        }
        selectElement.appendChild(opt);
    });
}

function resetStatusSelect(selectElement, value = 'true') {
    if (selectElement) {
        selectElement.value = value;
    }
}

const ROWS_PER_PAGE = 6;
let currentPageUsers = 0;

// Stocker tous les utilisateurs pour la recherche
let allUsers = [];

// Filtre par rôle via l'URL (?role=medecin_referent_mh) — ex. page « Médecins-conseil »
const roleFilterParam = new URLSearchParams(window.location.search).get('role');

const ROLE_PAGE_TITLES = {
    user: 'Bénéficiaires',
    medecin_referent_mh: 'Médecins-conseil',
    doctor: 'Médecins',
    medecin_hopital: 'Médecins hôpital',
};

// Droits de gestion de la liste affichée (édition requise pour créer/modifier)
function canManageUsers() {
    if (!window.MhPermissions) return true;
    const feature = roleFilterParam
        ? (ROLE_CREATION_FEATURES[roleFilterParam] || 'comptes_utilisateurs')
        : 'comptes_utilisateurs';
    return window.MhPermissions.can(feature, 'edition');
}

function applyRoleFilterTitle() {
    if (!roleFilterParam) return;
    const pageTitle = ROLE_PAGE_TITLES[roleFilterParam] || getRoleLabel(roleFilterParam) + 's';
    const title = document.querySelector('.dashboard-header h2') || document.querySelector('main h2');
    if (title) title.textContent = 'Gestion — ' + pageTitle;
    document.title = pageTitle + ' - Mobility Health Care';
    const searchInput = document.getElementById('userSearchInput');
    if (searchInput) searchInput.placeholder = 'Rechercher par nom, email, username ou rôle...';
}

// Agrégats métier des bénéficiaires (vue role=user) : nb de dossiers + dernière activité.
let assuresActivity = {};
let assuresActivityLoaded = false;

async function loadAssuresActivity() {
    if (assuresActivityLoaded || roleFilterParam !== 'user') return;
    assuresActivityLoaded = true;
    try {
        const rows = await apiCall('/users/assures-activity');
        (rows || []).forEach((r) => { assuresActivity[r.user_id] = r; });
        renderUsersTable(allUsers);
    } catch (e) {
        // Vue enrichie facultative — le tableau reste utilisable sans.
    }
}

// Charger les utilisateurs
async function loadUsers() {
    const container = document.getElementById('usersTableContainer');
    showLoading(container);
    
    try {
        const users = await usersAPI.getAll();
        allUsers = roleFilterParam
            ? users.filter((user) => user.role === roleFilterParam)
            : users;
        loadAssuresActivity();
        
        if (allUsers.length === 0) {
            container.innerHTML = '<p>Aucun utilisateur trouvé.</p>';
            return;
        }
        
        renderUsersTable(allUsers);
        setupSearchFilter();
    } catch (error) {
        container.innerHTML = `<div class="alert alert-error">Erreur: ${error.message}</div>`;
    }
}

// Rendre le tableau des utilisateurs
function renderUsersTable(users) {
    const container = document.getElementById('usersTableContainer');
    
    if (users.length === 0) {
        container.innerHTML = '<p class="empty-state">Aucun utilisateur ne correspond à votre recherche.</p>';
        return;
    }
    
    const totalPages = Math.max(1, Math.ceil(users.length / ROWS_PER_PAGE));
    currentPageUsers = Math.min(currentPageUsers, totalPages - 1);
    const start = currentPageUsers * ROWS_PER_PAGE;
    const pageData = users.slice(start, start + ROWS_PER_PAGE);
    
    const canManage = canManageUsers();
    const newUserBtn = document.getElementById('newUserBtn');
    if (newUserBtn) newUserBtn.style.display = canManage ? '' : 'none';

    const isAssureView = roleFilterParam === 'user';
    let html = '<div class="table-wrapper" style="overflow-x: scroll !important;"><table class="data-table" style="min-width: 100%;"><thead><tr>';
    html += '<th>Email</th><th>Téléphone</th><th>Username</th><th>Rôle</th><th>Statut</th><th>Date création</th>' +
        (isAssureView ? '<th>Dossiers</th><th>Dernière activité</th>' : '') +
        (canManage ? '<th>Actions</th>' : '');
    html += '</tr></thead><tbody>';
    
    pageData.forEach(user => {
        const statusClass = user.is_active ? 'status-active' : 'status-inactive';
        const statusText = user.is_active ? 'Actif' : 'Inactif';
        const roleLabel = getRoleLabel(user.role);
        const encodedName = encodeURIComponent(user.full_name || user.email || `Utilisateur #${user.id}`);
        
        html += `
            <tr>
                <td>${user.email}</td>
                <td>${user.telephone || '—'}</td>
                <td>${user.username}</td>
                <td>${roleLabel}</td>
                <td><span class="status-badge ${statusClass}">${statusText}</span></td>
                <td>${formatCreatedAt(user.created_at)}</td>
                ${isAssureView ? `<td>${(assuresActivity[user.id] || {}).nb_souscriptions ?? '—'}</td>
                <td>${formatCreatedAt((assuresActivity[user.id] || {}).derniere_activite)}</td>` : ''}
                ${canManage ? `<td class="table-actions">
                    <select class="action-select" data-user-id="${user.id}" data-user-name="${encodedName}">
                        <option value="">⚙️ Actions</option>
                        <option value="edit-user">✏️ Modifier</option>
                        <option value="reset-password">🔑 Réinitialiser</option>
                        <option value="delete-user">🗑 Supprimer</option>
                    </select>
                </td>` : ''}
            </tr>
        `;
    });
    
    html += '</tbody></table></div>';
    if (users.length > ROWS_PER_PAGE) {
        const end = Math.min(start + ROWS_PER_PAGE, users.length);
        html += `<div class="table-pagination-wrapper"><div class="table-pagination" role="navigation">
            <span class="table-pagination-info">Lignes ${start + 1}-${end} sur ${users.length}</span>
            <div class="table-pagination-buttons">
                <button type="button" class="btn btn-outline btn-sm" id="userPrev" ${currentPageUsers <= 0 ? 'disabled' : ''}>◀ Précédent</button>
                <span>Page ${currentPageUsers + 1} / ${totalPages}</span>
                <button type="button" class="btn btn-outline btn-sm" id="userNext" ${currentPageUsers >= totalPages - 1 ? 'disabled' : ''}>Suivant ▶</button>
            </div>
        </div></div>`;
    }
    container.innerHTML = html;
    setupUsersTableActions();
    if (users.length > ROWS_PER_PAGE) {
        document.getElementById('userPrev')?.addEventListener('click', () => { currentPageUsers--; renderUsersTable(users); });
        document.getElementById('userNext')?.addEventListener('click', () => { currentPageUsers++; renderUsersTable(users); });
    }
    
    // Forcer l'affichage de la scrollbar après le rendu
    setTimeout(() => {
        const wrapper = container.querySelector('.table-wrapper');
        if (wrapper) {
            wrapper.style.overflowX = 'scroll';
            const table = wrapper.querySelector('.data-table');
            if (table && table.offsetWidth <= wrapper.clientWidth) {
                table.style.minWidth = `${wrapper.clientWidth + 2}px`;
            }
        }
    }, 100);
}

// Configurer le filtre de recherche
function setupSearchFilter() {
    const searchInput = document.getElementById('userSearchInput');
    if (!searchInput) return;
    
    searchInput.addEventListener('input', (e) => {
        const searchTerm = e.target.value.toLowerCase().trim();
        
        if (!searchTerm) {
            renderUsersTable(allUsers);
            return;
        }
        
        const filteredUsers = allUsers.filter(user => {
            const email = (user.email || '').toLowerCase();
            const username = (user.username || '').toLowerCase();
            const role = getRoleLabel(user.role).toLowerCase();
            const fullName = (user.full_name || '').toLowerCase();
            
            return email.includes(searchTerm) ||
                   username.includes(searchTerm) ||
                   role.includes(searchTerm) ||
                   fullName.includes(searchTerm);
        });
        
        renderUsersTable(filteredUsers);
    });
}

function setupUsersTableActions() {
    const container = document.getElementById('usersTableContainer');
    if (!container) {
        return;
    }
    
    container.addEventListener('change', (event) => {
        const select = event.target.closest('.action-select');
        if (!select) {
            return;
        }
        
        const action = select.value;
        if (!action) {
            return;
        }
        
        const userId = parseInt(select.dataset.userId, 10);
        if (Number.isNaN(userId)) {
            return;
        }
        
        const encodedName = select.dataset.userName || '';
        const label = encodedName ? decodeURIComponent(encodedName) : `utilisateur #${userId}`;
        
        switch (action) {
            case 'edit-user':
                openEditUserModal(userId);
                break;
            case 'reset-password':
                openResetPasswordModal(userId, label);
                break;
            case 'delete-user':
                confirmDeleteUser(userId, label);
                break;
        }
        
        // Réinitialiser le select
        select.value = '';
    });
}

function openEditModal() {
    const modal = document.getElementById('editUserModal');
    if (!modal) {
        return;
    }
    modal.style.display = 'block';
    modal.setAttribute('aria-hidden', 'false');
}

function closeEditModal() {
    const modal = document.getElementById('editUserModal');
    if (!modal) {
        return;
    }
    modal.style.display = 'none';
    modal.setAttribute('aria-hidden', 'true');
    resetEditForm();
}

function resetEditForm() {
    const form = document.getElementById('editUserForm');
    if (!form) {
        return;
    }
    form.reset();
    populateRoleSelect(document.getElementById('editUserRole'));
    resetStatusSelect(document.getElementById('editUserStatus'));
}

function fillEditForm(user) {
    const idInput = document.getElementById('editUserId');
    const fullNameInput = document.getElementById('editFullName');
    const emailInput = document.getElementById('editEmail');
    const telephoneInput = document.getElementById('editTelephone');
    const usernameInput = document.getElementById('editUsername');
    const roleSelect = document.getElementById('editUserRole');
    const statusSelect = document.getElementById('editUserStatus');
    
    if (idInput) {
        idInput.value = user.id;
    }
    if (fullNameInput) {
        fullNameInput.value = user.full_name || '';
    }
    if (emailInput) {
        emailInput.value = user.email || '';
    }
    if (telephoneInput) {
        telephoneInput.value = user.telephone || '';
    }
    if (usernameInput) {
        usernameInput.value = user.username || '';
    }
    if (roleSelect) {
        populateRoleSelect(roleSelect, user.role);
    }
    if (statusSelect) {
        statusSelect.value = user.is_active ? 'true' : 'false';
    }
}

async function openEditUserModal(userId) {
    const form = document.getElementById('editUserForm');
    if (!form) {
        return;
    }
    
    const submitBtn = form.querySelector('button[type="submit"]');
    const originalText = submitBtn ? submitBtn.textContent : '';
    
    try {
        if (submitBtn) {
            submitBtn.disabled = true;
            submitBtn.textContent = 'Chargement...';
        }
        
        const user = await usersAPI.getById(userId);
        fillEditForm(user);
        openEditModal();
    } catch (error) {
        console.error('Erreur lors du chargement du profil utilisateur:', error);
        showAlert(error.message || 'Impossible de charger ce profil utilisateur.', 'error');
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = originalText || 'Enregistrer les modifications';
        }
    }
}

async function confirmDeleteUser(userId, label = '') {
    const displayName = label || `l'utilisateur #${userId}`;
    const confirmed = window.confirm(
        `Supprimer définitivement ${displayName} ?\n\n` +
            'Toutes les données liées à ce compte seront supprimées ou détachées (souscriptions, paiements, projets, alertes SOS, etc.). Cette action est irréversible.'
    );
    if (!confirmed) {
        return;
    }
    
    try {
        await usersAPI.delete(userId);
        showAlert('Utilisateur supprimé avec succès.', 'success');
        await loadUsers();
    } catch (error) {
        console.error('Erreur lors de la suppression utilisateur:', error);
        showAlert(error.message || 'Impossible de supprimer cet utilisateur.', 'error');
    }
}

function setupEditUserForm() {
    const form = document.getElementById('editUserForm');
    const roleSelect = document.getElementById('editUserRole');
    const statusSelect = document.getElementById('editUserStatus');
    const closeBtn = document.getElementById('closeEditModal');
    const cancelBtn = document.getElementById('cancelEditBtn');
    const modal = document.getElementById('editUserModal');
    
    populateRoleSelect(roleSelect);
    resetStatusSelect(statusSelect);
    
    if (closeBtn) {
        closeBtn.addEventListener('click', closeEditModal);
    }
    
    if (cancelBtn) {
        cancelBtn.addEventListener('click', (event) => {
            event.preventDefault();
            closeEditModal();
        });
    }
    
    if (modal) {
        modal.addEventListener('click', (event) => {
            if (event.target === modal) {
                closeEditModal();
            }
        });
    }
    
    if (!form) {
        return;
    }
    
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const userId = parseInt(document.getElementById('editUserId')?.value, 10);
        if (!userId) {
            showAlert('Utilisateur introuvable.', 'error');
            return;
        }
        
        const emailInput = document.getElementById('editEmail');
        const fullNameInput = document.getElementById('editFullName');
        
        const email = emailInput?.value?.trim();
        if (!email) {
            showAlert("L'email est obligatoire.", 'error');
            return;
        }

        const telephoneInput = document.getElementById('editTelephone');
        const payload = {
            email,
            full_name: fullNameInput?.value?.trim() || null,
            telephone: normalizePhone(telephoneInput?.value) || null,
            role: roleSelect?.value || 'user',
            is_active: statusSelect?.value === 'true',
        };
        
        const submitBtn = form.querySelector('button[type="submit"]');
        const originalText = submitBtn ? submitBtn.textContent : '';
        
        try {
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.textContent = 'Enregistrement...';
            }
            
            await usersAPI.update(userId, payload);
            showAlert('Profil mis à jour avec succès.', 'success');
            closeEditModal();
            await loadUsers();
        } catch (error) {
            console.error('Erreur lors de la mise à jour du profil:', error);
            showAlert(error.message || 'Impossible de mettre à jour ce profil.', 'error');
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText || 'Enregistrer les modifications';
            }
        }
    });
}

function openResetPasswordModal(userId, label) {
    const modal = document.getElementById('resetPasswordModal');
    const labelElement = document.getElementById('resetUserLabel');
    const form = document.getElementById('resetPasswordForm');
    
    if (!modal || !form) {
        return;
    }
    
    resetPasswordContext.userId = userId;
    resetPasswordContext.label = label;
    
    if (labelElement) {
        labelElement.textContent = label;
    }
    
    form.reset();
    modal.style.display = 'block';
    modal.setAttribute('aria-hidden', 'false');
}

function closeResetPasswordModal() {
    const modal = document.getElementById('resetPasswordModal');
    const form = document.getElementById('resetPasswordForm');
    
    if (form) {
        form.reset();
    }
    
    resetPasswordContext.userId = null;
    resetPasswordContext.label = '';
    
    if (modal) {
        modal.style.display = 'none';
        modal.setAttribute('aria-hidden', 'true');
    }
}

function setupResetPasswordForm() {
    const form = document.getElementById('resetPasswordForm');
    const modal = document.getElementById('resetPasswordModal');
    const closeBtn = document.getElementById('closeResetModal');
    const cancelBtn = document.getElementById('cancelResetBtn');
    
    if (closeBtn) {
        closeBtn.addEventListener('click', closeResetPasswordModal);
    }
    
    if (cancelBtn) {
        cancelBtn.addEventListener('click', (event) => {
            event.preventDefault();
            closeResetPasswordModal();
        });
    }
    
    if (modal) {
        modal.addEventListener('click', (event) => {
            if (event.target === modal) {
                closeResetPasswordModal();
            }
        });
    }
    
    if (!form) {
        return;
    }
    
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (!resetPasswordContext.userId) {
            showAlert('Utilisateur introuvable pour cette opération.', 'error');
            return;
        }
        
        const newPasswordInput = document.getElementById('newPassword');
        const confirmPasswordInput = document.getElementById('confirmPassword');
        const newPassword = newPasswordInput?.value || '';
        const confirmPassword = confirmPasswordInput?.value || '';
        
        if (newPassword.length < 8) {
            showAlert('Le mot de passe doit contenir au moins 8 caractères.', 'error');
            return;
        }
        if (!/[a-zA-Z]/.test(newPassword)) {
            showAlert('Le mot de passe doit contenir au moins une lettre (a-z).', 'error');
            return;
        }
        if (!/\d/.test(newPassword)) {
            showAlert('Le mot de passe doit contenir au moins un chiffre.', 'error');
            return;
        }
        if (newPassword !== confirmPassword) {
            showAlert('Les deux mots de passe doivent être identiques.', 'error');
            return;
        }
        
        const submitBtn = form.querySelector('button[type="submit"]');
        const originalText = submitBtn ? submitBtn.textContent : '';
        
        try {
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.textContent = 'Mise à jour...';
            }
            
            await usersAPI.resetPassword(resetPasswordContext.userId, { new_password: newPassword });
            showAlert('Mot de passe réinitialisé avec succès.', 'success');
            closeResetPasswordModal();
        } catch (error) {
            console.error('Erreur lors de la réinitialisation du mot de passe:', error);
            showAlert(error.message || 'Impossible de réinitialiser ce mot de passe.', 'error');
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText || 'Mettre à jour le mot de passe';
            }
        }
    });
}

function setupCreateUserForm() {
    const form = document.getElementById('createUserForm');
    const roleSelect = document.getElementById('userRole');
    const statusSelect = document.getElementById('userStatus');
    if (!form) {
        return;
    }
    
    populateRoleSelect(roleSelect);
    resetStatusSelect(statusSelect);
    if (roleFilterParam && roleSelect) {
        roleSelect.value = roleFilterParam;
        roleSelect.disabled = true;
    }

    const createModal = document.getElementById('createUserModal');
    document.getElementById('newUserBtn')?.addEventListener('click', () => {
        createModal?.classList.add('open');
    });
    const closeCreateModal = () => createModal?.classList.remove('open');
    document.getElementById('createUserModalClose')?.addEventListener('click', closeCreateModal);
    document.getElementById('createUserCancel')?.addEventListener('click', closeCreateModal);
    createModal?.addEventListener('click', (e) => {
        if (e.target === createModal) closeCreateModal();
    });

    // Sélecteur réassureur affiché pour le profil vérificateur réassureur.
    const reassureurGroup = document.getElementById('reassureurGroup');
    const reassureurSelect = document.getElementById('userReassureur');
    if (roleSelect && reassureurGroup && reassureurSelect) {
        const refreshReassureurs = async () => {
            const show = roleSelect.value === 'agent_verificateur_reassureur';
            reassureurGroup.style.display = show ? '' : 'none';
            if (show && !reassureurSelect.dataset.loaded && typeof apiCall === 'function') {
                try {
                    const items = await apiCall('/admin/reassureurs');
                    reassureurSelect.innerHTML = '<option value="">— Sélectionner —</option>' +
                        (items || []).map(r => `<option value="${r.id}">${r.nom}</option>`).join('');
                    reassureurSelect.dataset.loaded = '1';
                } catch (_) { /* liste non accessible */ }
            }
        };
        roleSelect.addEventListener('change', refreshReassureurs);
        refreshReassureurs();
    }

    // Sélecteur TPA affiché pour les profils agents TPA.
    const TPA_AGENT_ROLES = ['agent_sinistre_tpa', 'agent_medical_tpa', 'agent_comptable_tpa'];
    const tpaGroup = document.getElementById('tpaGroup');
    const tpaSelect = document.getElementById('userTpa');
    if (roleSelect && tpaGroup && tpaSelect) {
        const refreshTpas = async () => {
            const show = TPA_AGENT_ROLES.includes(roleSelect.value);
            tpaGroup.style.display = show ? '' : 'none';
            if (show && !tpaSelect.dataset.loaded && typeof apiCall === 'function') {
                try {
                    const items = await apiCall('/admin/tpas');
                    tpaSelect.innerHTML = '<option value="">— Sélectionner —</option>' +
                        (items || []).map(r => `<option value="${r.id}">${r.nom}</option>`).join('');
                    tpaSelect.dataset.loaded = '1';
                } catch (_) { /* liste non accessible */ }
            }
        };
        roleSelect.addEventListener('change', refreshTpas);
        refreshTpas();
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const formData = new FormData(form);
        const submitBtn = form.querySelector('button[type="submit"]');
        const originalText = submitBtn ? submitBtn.textContent : '';
        
        const payload = {
            full_name: formData.get('full_name')?.trim() || null,
            email: formData.get('email')?.trim(),
            username: formData.get('username')?.trim(),
            password: formData.get('password') || '',
            telephone: normalizePhone(formData.get('telephone')) || null,
            role: roleSelect?.disabled && roleFilterParam ? roleFilterParam : formData.get('role'),
            is_active: formData.get('is_active') === 'true',
        };
        const reassureurId = parseInt(formData.get('reassureur_id'), 10);
        if (reassureurId) {
            payload.reassureur_id = reassureurId;
        }
        const tpaId = parseInt(formData.get('tpa_id'), 10);
        if (tpaId) {
            payload.tpa_id = tpaId;
        }
        
        const pwd = payload.password || '';
        if (pwd.length < 8) {
            showAlert('Le mot de passe doit contenir au moins 8 caractères.', 'error');
            return;
        }
        if (!/[a-zA-Z]/.test(pwd)) {
            showAlert('Le mot de passe doit contenir au moins une lettre (a-z).', 'error');
            return;
        }
        if (!/\d/.test(pwd)) {
            showAlert('Le mot de passe doit contenir au moins un chiffre.', 'error');
            return;
        }
        
        try {
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.textContent = 'Création...';
            }
            
            await usersAPI.create(payload);
            showAlert('Utilisateur créé avec succès.', 'success');
            form.reset();
            populateRoleSelect(roleSelect);
            resetStatusSelect(statusSelect);
            if (roleFilterParam && roleSelect) {
                roleSelect.value = roleFilterParam;
                roleSelect.disabled = true;
            };
            document.getElementById('createUserModal')?.classList.remove('open');
            
            await loadUsers();
        } catch (error) {
            console.error('Erreur lors de la création de l’utilisateur:', error);
            showAlert(error.message || 'Impossible de créer l’utilisateur.', 'error');
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = originalText || 'Créer l’utilisateur';
            }
        }
    });
}

document.addEventListener('DOMContentLoaded', () => {
    applyRoleFilterTitle();
    setupCreateUserForm();
    setupEditUserForm();
    setupResetPasswordForm();
    loadUsers();
    // La recherche sera initialisée après le chargement des utilisateurs
});

