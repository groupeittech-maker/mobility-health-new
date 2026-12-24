import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../core/constants/app_colors.dart';
import '../../core/constants/mh_layout.dart';
import '../../core/widgets/mh_logo_header.dart';
import '../../providers/auth_provider.dart';
import '../../services/am_medical_service.dart';
import 'am_pending_page.dart';

/// Espace « affaires médicales » MHC (D1) — file de validation niveau 2 :
/// rapports médicaux validés par le médecin-conseil ou escaladés, et bons de
/// prise en charge attendant le pôle médical MHC.
class AmShellScreen extends StatefulWidget {
  const AmShellScreen({super.key, this.initialNavIndex = 0});

  /// Onglet pied de page : 0 Rapports, 1 Bons ([GoRoute] `?tab=`).
  final int initialNavIndex;

  @override
  State<AmShellScreen> createState() => _AmShellScreenState();
}

class _AmShellScreenState extends State<AmShellScreen> {
  late int _navIndex;
  List<Map<String, dynamic>> _reports = [];
  List<Map<String, dynamic>> _docs = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _navIndex = widget.initialNavIndex.clamp(0, 1);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final u = context.read<AuthProvider>().currentUser;
      if (u == null || !u.isAmMedicalRole) {
        context.go('/login');
      }
    });
    _refresh();
  }

  Future<void> _refresh() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await AmMedicalService.instance.fetchPendingValidations();
      if (!mounted) return;
      setState(() {
        _reports = (data['reports'] as List? ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        _docs = (data['care_documents'] as List? ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: kMhContentBackground,
      appBar: AppBar(
        toolbarHeight: 76,
        title: Row(
          mainAxisSize: MainAxisSize.min,
          children: const [
            MHOfficialLogo(),
            SizedBox(width: 10),
            Flexible(
              child: Text(
                'Affaires médicales',
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        backgroundColor: AppColors.cardBg,
        foregroundColor: AppColors.primary,
        elevation: 0.5,
        actions: [
          IconButton(
            icon: const Icon(Icons.notifications_outlined),
            tooltip: 'Notifications',
            onPressed: () =>
                context.push('/am/notifications').then((_) => _refresh()),
          ),
          IconButton(
            icon: const Icon(Icons.person_outline),
            tooltip: 'Profil',
            onPressed: () => context.push('/am/profil'),
          ),
        ],
      ),
      body: IndexedStack(
        index: _navIndex,
        children: [
          AmPendingPage(
            kind: AmPendingKind.reports,
            items: _reports,
            loading: _loading,
            error: _error,
            onRefresh: _refresh,
          ),
          AmPendingPage(
            kind: AmPendingKind.documents,
            items: _docs,
            loading: _loading,
            error: _error,
            onRefresh: _refresh,
          ),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _navIndex,
        onDestinationSelected: (i) => setState(() => _navIndex = i),
        destinations: [
          NavigationDestination(
            icon: Badge(
              isLabelVisible: _reports.isNotEmpty,
              label: Text('${_reports.length}'),
              child: const Icon(Icons.description_outlined),
            ),
            selectedIcon: Badge(
              isLabelVisible: _reports.isNotEmpty,
              label: Text('${_reports.length}'),
              child: const Icon(Icons.description),
            ),
            label: 'Rapports',
            tooltip: 'Rapports médicaux à valider (niveau 2 + escalades)',
          ),
          NavigationDestination(
            icon: Badge(
              isLabelVisible: _docs.isNotEmpty,
              label: Text('${_docs.length}'),
              child: const Icon(Icons.medical_services_outlined),
            ),
            selectedIcon: Badge(
              isLabelVisible: _docs.isNotEmpty,
              label: Text('${_docs.length}'),
              child: const Icon(Icons.medical_services),
            ),
            label: 'Bons',
            tooltip: 'Bons de prise en charge à valider',
          ),
        ],
      ),
    );
  }
}
