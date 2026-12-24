import 'package:flutter/material.dart';

import '../../core/constants/app_colors.dart';
import '../../services/am_medical_service.dart';
import '../../services/mhc_care_document_service.dart';
import '../pdf_viewer_screen.dart';

enum AmPendingKind { reports, documents }

/// File de validations du pôle affaires médicales (alignée sur la page web
/// medical-validations.html) : liste des éléments + fiche de décision
/// « Accorder » / « Refuser » (motif obligatoire au refus).
class AmPendingPage extends StatelessWidget {
  const AmPendingPage({
    super.key,
    required this.kind,
    required this.items,
    required this.loading,
    required this.onRefresh,
    this.error,
  });

  final AmPendingKind kind;
  final List<Map<String, dynamic>> items;
  final bool loading;
  final String? error;
  final Future<void> Function() onRefresh;

  String _fmtDate(dynamic v) {
    if (v == null) return '—';
    final d = DateTime.tryParse(v.toString());
    if (d == null) return '—';
    String two(int x) => x.toString().padLeft(2, '0');
    return '${two(d.day)}/${two(d.month)}/${d.year}';
  }

  @override
  Widget build(BuildContext context) {
    if (loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(error!, textAlign: TextAlign.center),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: onRefresh,
              icon: const Icon(Icons.refresh),
              label: const Text('Réessayer'),
            ),
          ],
        ),
      );
    }
    if (items.isEmpty) {
      return RefreshIndicator(
        onRefresh: onRefresh,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            const SizedBox(height: 120),
            Icon(
              kind == AmPendingKind.reports
                  ? Icons.description_outlined
                  : Icons.medical_services_outlined,
              size: 56,
              color: AppColors.mutedText,
            ),
            const SizedBox(height: 12),
            Center(
              child: Text(
                kind == AmPendingKind.reports
                    ? 'Aucun rapport en attente'
                    : 'Aucun bon en attente',
                style: const TextStyle(color: AppColors.mutedText),
              ),
            ),
          ],
        ),
      );
    }
    return RefreshIndicator(
      onRefresh: onRefresh,
      child: ListView.separated(
        padding: const EdgeInsets.all(16),
        itemCount: items.length,
        separatorBuilder: (_, __) => const SizedBox(height: 10),
        itemBuilder: (context, i) => kind == AmPendingKind.reports
            ? _reportCard(context, items[i])
            : _docCard(context, items[i]),
      ),
    );
  }

  Widget _reportCard(BuildContext context, Map<String, dynamic> r) {
    final escalated = r['escalated'] == true;
    final enCours = r['stay_date_sortie'] == null;
    final motif = (r['motif_hospitalisation'] ??
            r['motif_consultation'] ??
            r['resume'] ??
            '')
        .toString();
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: AppColors.surfaceFieldBorder),
      ),
      child: ListTile(
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        title: Row(
          children: [
            Expanded(
              child: Text(
                r['assure_nom']?.toString() ?? '—',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            _badge(
              r['statut'] == 'soumis' ? 'Attente 1re val.' : 'Attente 2e val.',
              AppColors.primary,
            ),
            if (escalated) ...[
              const SizedBox(width: 6),
              _badge('escaladé', Colors.orange.shade800),
            ],
          ],
        ),
        subtitle: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${r['report_type'] == 'final' ? 'Rapport final' : "Rapport d'étape"}'
                ' • ${_fmtDate(r['stay_date_entree'])}'
                '${r['stay_date_sortie'] != null ? ' → ${_fmtDate(r['stay_date_sortie'])}' : ''}'
                '${enCours ? ' • en cours' : ''}',
                style: const TextStyle(fontSize: 12, color: AppColors.mutedText),
              ),
              if (motif.trim().isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  motif.length > 140 ? '${motif.substring(0, 140)}…' : motif,
                  style: const TextStyle(fontSize: 13),
                ),
              ],
            ],
          ),
        ),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => _openDecision(context, report: r),
      ),
    );
  }

  Widget _docCard(BuildContext context, Map<String, dynamic> d) {
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: AppColors.surfaceFieldBorder),
      ),
      child: ListTile(
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        title: Row(
          children: [
            Expanded(
              child: Text(
                d['titre']?.toString() ?? d['document_type']?.toString() ?? '—',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            _badge(d['groupe_attendu']?.toString() ?? '—', AppColors.primary),
          ],
        ),
        subtitle: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(
            '${d['numero'] ?? '—'} • ${d['assure_nom'] ?? '—'}'
            ' • sinistre ${d['numero_sinistre'] ?? '#${d['sinistre_id'] ?? '—'}'}',
            style: const TextStyle(fontSize: 12, color: AppColors.mutedText),
          ),
        ),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => _openDecision(context, doc: d),
      ),
    );
  }

  Widget _badge(String label, Color color) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        label,
        style: TextStyle(fontSize: 11, color: color, fontWeight: FontWeight.w600),
      ),
    );
  }

  Future<void> _openDecision(
    BuildContext context, {
    Map<String, dynamic>? report,
    Map<String, dynamic>? doc,
  }) async {
    final decided = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _AmDecisionSheet(report: report, doc: doc),
    );
    if (decided == true) await onRefresh();
  }
}

/// Fiche de décision : détail de l'élément + Accorder / Refuser.
class _AmDecisionSheet extends StatefulWidget {
  const _AmDecisionSheet({this.report, this.doc});

  final Map<String, dynamic>? report;
  final Map<String, dynamic>? doc;

  @override
  State<_AmDecisionSheet> createState() => _AmDecisionSheetState();
}

class _AmDecisionSheetState extends State<_AmDecisionSheet> {
  final _noteCtrl = TextEditingController();
  bool _busy = false;

  bool get _isReport => widget.report != null;

  @override
  void dispose() {
    _noteCtrl.dispose();
    super.dispose();
  }

  Widget _row(String label, String? value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 130,
            child: Text(label,
                style: const TextStyle(
                    fontSize: 12, color: AppColors.mutedText)),
          ),
          Expanded(
            child: Text(value?.trim().isNotEmpty == true ? value! : '—',
                style: const TextStyle(fontSize: 13)),
          ),
        ],
      ),
    );
  }

  Future<void> _submit(bool approve) async {
    final note = _noteCtrl.text.trim();
    if (!approve && note.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Le motif du refus est obligatoire.')),
      );
      return;
    }
    setState(() => _busy = true);
    try {
      if (_isReport) {
        await AmMedicalService.instance.validateMedicalReport(
          widget.report!['id'] as int,
          approve: approve,
          commentaire: note.isEmpty ? null : note,
        );
      } else {
        await AmMedicalService.instance.validateCareDocument(
          widget.doc!['document_id'] as int,
          approve: approve,
          notes: note.isEmpty ? null : note,
        );
      }
      if (!mounted) return;
      Navigator.of(context).pop(true);
    } catch (e) {
      if (!mounted) return;
      setState(() => _busy = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content:
                Text(e.toString().replaceFirst('Exception: ', ''))),
      );
    }
  }

  Future<void> _openPdf() async {
    final doc = widget.doc;
    if (doc == null) return;
    setState(() => _busy = true);
    try {
      final path = await MhcCareDocumentService.instance
          .downloadCareDocumentPdf(doc['document_id'] as int,
              numero: doc['numero']?.toString());
      if (!mounted) return;
      setState(() => _busy = false);
      await Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => PdfViewerScreen(
            filePath: path,
            title: doc['titre']?.toString() ?? 'Bon de prise en charge',
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() => _busy = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content:
                Text(e.toString().replaceFirst('Exception: ', ''))),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.report;
    final d = widget.doc;
    final bottom = MediaQuery.of(context).viewInsets.bottom;
    return Padding(
      padding: EdgeInsets.only(bottom: bottom),
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(20, 20, 20, 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              _isReport
                  ? (r!['report_type'] == 'final'
                      ? 'Rapport final'
                      : "Rapport d'étape")
                  : (d!['titre']?.toString() ?? 'Bon de prise en charge'),
              style:
                  const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 14),
            if (_isReport) ...[
              _row('Bénéficiaire', r!['assure_nom']?.toString()),
              _row('Motif consultation',
                  r['motif_consultation']?.toString()),
              _row('Motif hospitalisation',
                  r['motif_hospitalisation']?.toString()),
              _row('Résumé', r['resume']?.toString()),
              _row('Actes', r['actes']?.toString()),
              _row('Examens', r['examens']?.toString()),
              _row('Évolution', r['evolution']?.toString()),
              _row('Observations', r['observations']?.toString()),
            ] else ...[
              _row('N° document', d!['numero']?.toString()),
              _row('Bénéficiaire', d['assure_nom']?.toString()),
              _row('Sinistre',
                  d['numero_sinistre']?.toString() ??
                      '#${d['sinistre_id'] ?? '—'}'),
              _row('Groupe attendu', d['groupe_attendu']?.toString()),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: _busy ? null : _openPdf,
                icon: const Icon(Icons.picture_as_pdf_outlined),
                label: const Text('Voir le bon (PDF)'),
              ),
            ],
            const SizedBox(height: 14),
            TextField(
              controller: _noteCtrl,
              maxLines: 3,
              decoration: const InputDecoration(
                labelText: 'Note / motif (obligatoire en cas de refus)',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: _busy ? null : () => _submit(false),
                    icon: const Icon(Icons.close, color: Colors.red),
                    label: const Text('Refuser',
                        style: TextStyle(color: Colors.red)),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton.icon(
                    onPressed: _busy ? null : () => _submit(true),
                    icon: _busy
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.check),
                    label: const Text('Accorder'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
