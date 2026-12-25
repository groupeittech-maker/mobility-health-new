(async function () {
    const ok = await requirePermission('comptes_intermediaires', 'consultation', 'index.html');
    if (!ok) {
        throw new Error('Acces refuse');
    }
})();

const tpasApi = {
    list: () => apiCall(`/admin/tpas?_ts=${Date.now()}`),
    detail: (id) => apiCall(`/admin/tpas/${id}/detail?_ts=${Date.now()}`),
    create: (body) => apiCall('/admin/tpas', { method: 'POST', body: JSON.stringify(body) }),
    update: (id, body) => apiCall(`/admin/tpas/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
    delete: (id) => apiCall(`/admin/tpas/${id}`, { method: 'DELETE' }),
    agentsAvailable: (role, excludeTpaId) =>
        apiCall(`/admin/tpas/agents/available?role=${role}${excludeTpaId ? `&exclude_tpa_id=${excludeTpaId}` : ''}`),
    hospitalsAvailable: (excludeTpaId) =>
        apiCall(`/admin/tpas/hospitals/available${excludeTpaId ? `?exclude_tpa_id=${excludeTpaId}` : ''}`),
};

const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
};
const asArray = (payload) => (Array.isArray(payload) ? payload : (payload && payload.items) || []);

const AGENT_SELECTS = {
    agentsSinistreIds: 'agent_sinistre_tpa',
    agentsMedicalIds: 'agent_medical_tpa',
    agentsComptableIds: 'agent_comptable_tpa',
};

let tpas = [];
let tpasDetails = {};

function _userLabel(u) {
    return escapeHtml(
        (u.full_name && String(u.full_name).trim())
        || (u.username && String(u.username).trim())
        || (u.email && String(u.email).trim())
        || `Utilisateur #${u.id}`,
    );
}

function _setMultiValues(elId, values) {
    const el = $(elId);
    if (!el) return;
    const wanted = new Set((values || []).map(String));
    Array.from(el.options).forEach((o) => { o.selected = wanted.has(o.value); });
}

function _getMultiValues(elId) {
    const el = $(elId);
    if (!el) return [];
    return Array.from(el.selectedOptions).map((o) => Number(o.value)).filter((v) => !Number.isNaN(v));
}

async function loadAgentSelects(excludeTpaId) {
    for (const [elId, role] of Object.entries(AGENT_SELECTS)) {
        const el = $(elId);
        if (!el) continue;
        const keep = new Set(Array.from(el.selectedOptions).map((o) => o.value));
        try {
            const rows = asArray(await tpasApi.agentsAvailable(role, excludeTpaId || null));
            el.innerHTML = rows.map((u) => `<option value="${u.id}">${_userLabel(u)}</option>`).join('');
            _setMultiValues(elId, Array.from(keep));
        } catch (_) {
            el.innerHTML = '';
        }
    }
}

async function loadHospitalSelect(excludeTpaId) {
    const el = $('hospitalIds');
    if (!el) return;
    try {
        const rows = asArray(await tpasApi.hospitalsAvailable(excludeTpaId || null));
        el.innerHTML = rows
            .map((h) => `<option value="${h.id}">${escapeHtml(h.nom)}${h.ville ? ` — ${escapeHtml(h.ville)}` : ''}${h.pays ? ` (${escapeHtml(h.pays)})` : ''}</option>`)
            .join('');
    } catch (_) {
        el.innerHTML = '';
    }
}

function renderList() {
    const mount = $('listMount');
    const canEdit = window.MhPermissions
        ? window.MhPermissions.can('comptes_intermediaires', 'edition')
        : true;
    const q = ($('searchInput').value || '').toLowerCase();
    const actif = $('actifFilter').value;
    const rows = tpas.filter((t) => {
        if (actif !== '' && String(t.est_actif ? 1 : 0) !== actif) return false;
        if (q && !(`${t.nom} ${t.pays || ''}`.toLowerCase().includes(q))) return false;
        return true;
    });
    if (!rows.length) {
        mount.innerHTML = '<p class="empty-state">Aucun TPA.</p>';
        return;
    }
    mount.innerHTML = `
        <table class="bo-table">
            <thead><tr>
                <th>Nom</th><th>Pays</th><th>Contact</th><th>Réseau</th><th>Agents</th><th>Statut</th><th></th>
            </tr></thead>
            <tbody>
            ${rows.map((t) => {
                const d = tpasDetails[t.id] || {};
                const hospitals = d.hospitals || [];
                const nbH = hospitals.length;
                const nbA = d.agents ? Object.values(d.agents).flat().length : 0;
                const hospitalNames = hospitals.map((h) => h.nom).filter(Boolean).join(', ');
                const initials = escapeHtml((t.nom || '?').trim().charAt(0).toUpperCase() || '?');
                const contactBits = [t.contact_nom, t.email, t.telephone].filter(Boolean);
                return `<tr>
                    <td>
                        <div style="display:flex;align-items:center;gap:.55rem;">
                            <span style="display:inline-grid;place-items:center;width:26px;height:26px;border-radius:6px;background:#efeaf9;color:#4e267c;font-weight:700;font-size:.72rem;">${initials}</span>
                            <strong>${escapeHtml(t.nom)}</strong>
                        </div>
                    </td>
                    <td>${escapeHtml(t.pays || '—')}</td>
                    <td>${contactBits.length ? `<div>${escapeHtml(contactBits[0])}</div>${contactBits.length > 1 ? `<div class="muted">${escapeHtml(contactBits.slice(1).join(' · '))}</div>` : ''}` : '—'}</td>
                    <td title="${escapeHtml(hospitalNames)}">${nbH} hôpital${nbH > 1 ? 'aux' : ''}${hospitalNames ? `<div class="muted" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(hospitalNames)}</div>` : ''}</td>
                    <td>${nbA}</td>
                    <td><span class="bo-badge ${t.est_actif ? 'valide' : 'cloturee'}">${t.est_actif ? 'Actif' : 'Inactif'}</span></td>
                    <td class="table-actions">
                        ${canEdit ? `<select class="action-select">
                            <option value="">⚙️ Actions</option>
                            <option data-edit="${t.id}">✏️ Modifier</option>
                            <option data-delete="${t.id}">🗑 Supprimer</option>
                        </select>` : '—'}
                    </td>
                </tr>`;
            }).join('')}
            </tbody>
        </table>`;
    mount.querySelectorAll('select.action-select').forEach((sel) => {
        sel.addEventListener('change', () => {
            const opt = sel.options[sel.selectedIndex];
            sel.selectedIndex = 0;
            if (!opt || !opt.dataset) return;
            if (opt.dataset.edit) {
                openModal(Number(opt.dataset.edit));
            } else if (opt.dataset.delete) {
                removeTpa(Number(opt.dataset.delete));
            }
        });
    });
}

function openModal(id) {
    const t = id ? tpas.find((x) => x.id === id) : null;
    const d = id ? (tpasDetails[id] || {}) : {};
    $('formTitle').textContent = t ? `Modifier ${t.nom}` : 'Nouveau TPA';
    $('tpaId').value = t ? t.id : '';
    $('nom').value = t ? t.nom : '';
    $('pays').value = t ? (t.pays || '') : '';
    $('email').value = t ? (t.email || '') : '';
    $('telephone').value = t ? (t.telephone || '') : '';
    $('contactNom').value = t ? (t.contact_nom || '') : '';
    $('adresse').value = t ? (t.adresse || '') : '';
    $('notes').value = t ? (t.notes || '') : '';
    $('estActif').value = t ? (t.est_actif ? '1' : '0') : '1';
    Promise.all([loadAgentSelects(id || null), loadHospitalSelect(id || null)]).then(() => {
        if (d.agents) {
            _setMultiValues('agentsSinistreIds', (d.agents.sinistre || []).map((a) => a.id));
            _setMultiValues('agentsMedicalIds', (d.agents.medical || []).map((a) => a.id));
            _setMultiValues('agentsComptableIds', (d.agents.comptable || []).map((a) => a.id));
        }
        if (d.hospitals) {
            _setMultiValues('hospitalIds', d.hospitals.map((h) => h.id));
        }
    });
    $('tpaModal').classList.add('open');
}

function closeModal() {
    $('tpaModal').classList.remove('open');
}

async function saveTpa(e) {
    e.preventDefault();
    const id = $('tpaId').value;
    const body = {
        nom: $('nom').value.trim(),
        pays: $('pays').value.trim() || null,
        email: $('email').value.trim() || null,
        telephone: $('telephone').value.trim() || null,
        contact_nom: $('contactNom').value.trim() || null,
        adresse: $('adresse').value.trim() || null,
        notes: $('notes').value.trim() || null,
        hospital_ids: _getMultiValues('hospitalIds'),
        agents_sinistre_ids: _getMultiValues('agentsSinistreIds'),
        agents_medical_ids: _getMultiValues('agentsMedicalIds'),
        agents_comptable_ids: _getMultiValues('agentsComptableIds'),
    };
    if (id) body.est_actif = $('estActif').value === '1';
    try {
        if (id) {
            await tpasApi.update(Number(id), body);
        } else {
            await tpasApi.create(body);
        }
        closeModal();
        await loadAll();
    } catch (err) {
        alert(err.message || 'Erreur lors de l’enregistrement');
    }
}

async function removeTpa(id) {
    const t = tpas.find((x) => x.id === id);
    if (!t || !confirm(`Supprimer le TPA « ${t.nom} » ? Ses hôpitaux et agents seront détachés.`)) return;
    try {
        await tpasApi.delete(id);
        await loadAll();
    } catch (err) {
        alert(err.message || 'Suppression impossible');
    }
}

async function loadAll() {
    tpas = asArray(await tpasApi.list());
    tpasDetails = {};
    await Promise.all(tpas.map(async (t) => {
        try { tpasDetails[t.id] = await tpasApi.detail(t.id); } catch (_) { tpasDetails[t.id] = {}; }
    }));
    renderList();
}

document.addEventListener('DOMContentLoaded', () => {
    $('newTpaBtn').addEventListener('click', () => openModal(null));
    $('tpaModalClose').addEventListener('click', closeModal);
    $('tpaModalCancel').addEventListener('click', closeModal);
    $('tpaForm').addEventListener('submit', saveTpa);
    $('searchInput').addEventListener('input', renderList);
    $('actifFilter').addEventListener('change', renderList);
    loadAll().catch((err) => {
        $('listMount').innerHTML = `<p class="empty-state">${escapeHtml(err.message || 'Erreur de chargement')}</p>`;
    });
});
