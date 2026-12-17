"""English catalogue of the Google Photos cleanup module (merged into ``EN``)."""

from __future__ import annotations

EN_GPHOTOS: dict[str, str] = {
    # ---------------------------------------------------------------- engine messages
    'Import refusé pour {} : {}': 'Import refused for {}: {}',
    '{} élément(s) en suivi manuel après une interruption':
        '{} item(s) need a manual follow-up after an interruption',
    "partage réseau attesté indépendant par l'utilisateur":
        'network share attested independent by the user',
    "L'interface de Google Photos a changé : arrêt immédiat.":
        'The Google Photos interface has changed: stopping now.',
    'La session Google a expiré : reconnectez-vous à la main.':
        'The Google session has expired: sign in again yourself.',
    "Le compte Google actif n'est pas celui de la campagne.":
        'The active Google account is not the campaign account.',
    'Une boîte de dialogue imprévue est apparue : arrêt immédiat.':
        'An unexpected dialog appeared: stopping now.',
    "L'élément cloud n'a pas pu être identifié de façon fiable.":
        'The cloud item could not be identified reliably.',
    "Google demande une vérification de sécurité : la main revient à l'utilisateur.":
        'Google asks for a security check: control goes back to the user.',
    "Le téléchargement de l'original a échoué.": 'Downloading the original failed.',
    'Une copie locale est manquante ou a changé.': 'A local copy is missing or has changed.',
    "La vérification indépendante de l'élément cloud a échoué.":
        'The independent check of the cloud item failed.',
    "La mise en corbeille n'a pas pu être confirmée.": 'Moving to trash could not be confirmed.',
    'Le pilotage du navigateur est indisponible.': 'Browser control is unavailable.',
    "Playwright n'est pas installé": 'Playwright is not installed',
    "navigateur non démarré : ouvrez-le et connectez-vous d'abord":
        'browser not started: open it and sign in first',
    'aucune fenêtre de navigateur': 'no browser window',
    'Edge ou Chrome introuvable sur ce poste': 'Edge or Chrome not found on this computer',
    'repère manquant : bouton du compte Google': 'missing landmark: Google account button',
    'lien sans identifiant': 'link without an identifier',
    'élément introuvable': 'item not found',
    'redirection vers un autre élément': 'redirected to another item',
    'bouton de mise en corbeille non reconnu': 'trash button not recognised',
    "l'élément n'est plus affiché": 'the item is no longer displayed',
    'boîte de confirmation absente': 'confirmation dialog missing',
    'bouton de confirmation non reconnu': 'confirmation button not recognised',
    'bouton du compte introuvable': 'account button not found',
    'adresse du compte illisible': 'account address unreadable',
    'corbeille vérifiée': 'trash verified',
    'Plafond quotidien atteint : la suite attendra demain.':
        'Daily cap reached: the rest will wait until tomorrow.',
    'Aucun élément à traiter.': 'Nothing to process.',
    'Lot de {} terminé': 'Batch of {} done',
    'Lot pilote terminé : vérifiez la corbeille Google Photos avant de continuer.':
        'Pilot batch done: check the Google Photos trash before going on.',
    'Campagne terminée.': 'Campaign finished.',
    'Campagne annulée proprement entre deux éléments.':
        'Campaign cancelled cleanly between two items.',
    'élément {} absent': 'item {} missing',
    "n'est plus une copie exacte approuvée": 'is no longer an approved exact copy',
    'déjà dans la corbeille Google Photos': 'already in the Google Photos trash',
    "empreinte téléchargée différente de l'export":
        'downloaded hash differs from the export',
    "corbeille constatée malgré l'erreur": 'found in the trash despite the error',
    'élément non retrouvé dans la corbeille': 'item not found in the trash',
    'état illisible': 'unreadable state',
    "arrêt brutal de l'application": 'the application stopped abruptly',
    'absent de la corbeille après reprise : revalidation complète':
        'not in the trash after resuming: full revalidation',
    'état illisible après reprise : suivi manuel':
        'unreadable state after resuming: manual follow-up',
    "déclaré par l'utilisateur, non vérifié": 'declared by the user, not verified',
    'Aucune bibliothèque permanente : aucun élément ne pourra être éligible.':
        'No permanent library: no item can be eligible.',
    'Dossier local en double : {}': 'Duplicate local folder: {}',
    'Dossier local inaccessible (débranché ?) : {}': 'Local folder unreachable (unplugged?): {}',
    'Adresse de compte Google invalide : {}': 'Invalid Google account address: {}',
    'Compte Google en double : {}': 'Duplicate Google account: {}',
    "L'export Takeout {} est dans la bibliothèque permanente {} : il n'y comptera pas comme "
    "sauvegarde.":
        'The Takeout export {} is inside the permanent library {}: it will not count as a '
        'backup there.',
    'La date minimale est postérieure à la date maximale.':
        'The minimum date is after the maximum date.',
    'La politique personnalisée exige au moins une copie.':
        'The custom policy requires at least one copy.',
    'périphérique {}:{} sans identité': 'device {}:{} without identity',
    'numéro de série illisible': 'unreadable serial number',
    'lecteur réseau non résolu': 'network drive not resolved',
    'volume sans identifiant': 'volume without identifier',
    'identité inconnue': 'unknown identity',
    'descripteur de disque illisible': 'unreadable disk descriptor',
    'numéro de série absent': 'no serial number',
    'volume réparti sur plusieurs disques': 'volume spread over several disks',
    'partage réseau \\\\{}': 'network share \\\\{}',
    'Simulation du nettoyage : {}': 'Cleanup dry run: {}',
    'Rapports de simulation': 'Dry-run reports',
    'Aucun élément éligible : rien à approuver.': 'No eligible item: nothing to approve.',
    "le rapport de simulation n'a pas été ouvert": 'the dry-run report was not opened',
    'la phrase de confirmation ne correspond pas': 'the confirmation phrase does not match',
    'le compte Google confirmé ne correspond pas': 'the confirmed Google account does not match',
    "la sauvegarde automatique des appareils n'est pas confirmée désactivée":
        'device auto-backup is not confirmed as turned off',
    "l'avertissement sur la corbeille n'est pas accepté": 'the trash warning is not accepted',
    'Approbation refusée : {}.': 'Approval refused: {}.',
    'simulation {}, {} éléments': 'dry run {}, {} items',
    'Simulation non approuvée.': 'Dry run not approved.',
    'Une simulation plus récente existe : approuvez-la.': 'A newer dry run exists: approve it.',
    'Les sources, la politique ou les imports ont changé depuis la simulation : une nouvelle '
    'simulation est requise.':
        'The sources, the policy or the imports changed since the dry run: a new dry run is '
        'required.',
    "L'élément « {} » a changé depuis la simulation : une nouvelle simulation est requise.":
        'Item “{}” changed since the dry run: a new dry run is required.',
    'METTRE {} ÉLÉMENTS À LA CORBEILLE': 'MOVE {} ITEMS TO TRASH',
    'dossier temporaire ou de transit ({})': 'temporary or transit folder ({})',
    '{} : hors bibliothèque permanente': '{}: outside the permanent library',
    '{} : support débranché': '{}: drive unplugged',
    '{} : fichier en ligne non téléchargé': '{}: online-only file not downloaded',
    'aucun fichier exporté': 'no exported file',
    'pas de copie exacte en bibliothèque permanente : {}':
        'no exact copy in the permanent library: {}',
    "{} : modifié ou disparu depuis l'analyse": '{}: changed or gone since the analysis',
    '{} : aucune copie accessible': '{}: no reachable copy',
    '{} : {} support(s) indépendant(s) sur {} exigé(s)':
        '{}: {} independent drive(s) out of {} required',
    '{} : {} copie(s) sur {}': '{}: {} copy(ies) out of {}',
    'aucune copie à lire': 'no copy to read',
    'à faire au moment du nettoyage': 'done at cleanup time',
    'copies seulement dans des dossiers temporaires : {}':
        'copies only in temporary folders: {}',
    'aucun lien Google Photos (url) dans le JSON': 'no Google Photos link (url) in the JSON',
    "version modifiée sans son original dans l'export":
        'edited version without its original in the export',
    'signalements : {}': 'flags: {}',
    'décision manuelle : {}': 'manual decision: {}',
    'niveau {} : revue manuelle': 'level {}: manual review',
    'élément {}': 'item {}',
    'hors des bornes de dates': 'outside the date range',
    'pas de JSON associé': 'no associated JSON',
    'copie du JSON absente ou illisible': 'JSON copy missing or unreadable',
    'copie du JSON incohérente': 'JSON copy inconsistent',
    'en attente': 'pending',
    'éligible': 'eligible',
    'protégé': 'protected',
    'absent en local': 'missing locally',
    'sauvegarde non vérifiée': 'backup not verified',
    "{} : contenu modifié depuis l'analyse": '{}: content changed since the analysis',
    '{} : {} copie(s) vérifiée(s) sur {} exigée(s)': '{}: {} verified copy(ies) out of {} required',
    'Exports déjà importés : rien à faire.': 'Exports already imported: nothing to do.',
    'Analyse des métadonnées JSON': 'Reading the JSON metadata',
    'Cet export contient {} élément(s) déjà rattaché(s) à un autre compte Google : import '
    'refusé pour {}.':
        'This export contains {} item(s) already linked to another Google account: import '
        'refused for {}.',
    "Enregistrement de l'inventaire cloud": 'Saving the cloud inventory',
    'Import Takeout terminé pour {}': 'Takeout import finished for {}',
    'Aucune source Takeout pour ce compte.': 'No Takeout source for this account.',
    'Lecture des exports Takeout de {}': 'Reading the Takeout exports of {}',
    'Indexation des bibliothèques locales': 'Indexing the local libraries',
    'Dossier local inaccessible (débranché ?) : ses fichiers restent indexés mais ne comptent '
    'pas':
        'Local folder unreachable (unplugged?): its files stay indexed but do not count',
    'Le support de ce dossier a changé : tout est à revérifier':
        'The drive of this folder changed: everything will be checked again',
    'Indexation locale terminée': 'Local indexing finished',
    "Lecteur débranché pendant le calcul des empreintes : ses fichiers ne comptent plus "
    "jusqu'à son retour":
        'Drive unplugged while hashing: its files do not count until it is back',
    'Fichier local illisible : {}': 'Unreadable local file: {}',
    'Entrée Takeout illisible : {}': 'Unreadable Takeout entry: {}',
    'Lecture des métadonnées des médias exportés': 'Reading the metadata of exported media',
    'Lecture des métadonnées locales': 'Reading the local metadata',
    'durée': 'duration',
    'Recherche des correspondances visuelles et des candidats':
        'Looking for visual matches and candidates',
    'images échantillonnées proches ; encodage différent':
        'sampled frames close; different encoding',
    'résolution': 'resolution',
    'cadence': 'frame rate',
    '; encodage différent : {}': '; different encoding: {}',
    '; encodage différent': '; different encoding',
    'métadonnées illisibles': 'unreadable metadata',
    '{} fichier(s) datés par Google Takeout': '{} file(s) dated by Google Takeout',
    'dossier de transit non supprimé : {}': 'transit folder not removed: {}',
    'Préparation des fichiers à importer': 'Preparing the files to import',
    'approuvé': 'approved',
    'Photos exportées': 'Exported photos',
    'Vidéos exportées': 'Exported videos',
    'Médias locaux indexés': 'Indexed local media',
    'Copies binaires exactes': 'Exact binary copies',
    'Correspondances probables': 'Probable matches',
    'Candidats (métadonnées)': 'Candidates (metadata)',
    'Absents en local': 'Missing locally',
    'Protégés': 'Protected',
    'Protégés (gardés dans le cloud)': 'Protected (kept in the cloud)',
    'Ambigus': 'Ambiguous',
    'Échecs de vérification de sauvegarde': 'Backup verification failures',
    'Éléments cloud identifiés': 'Identified cloud items',
    'Éligibles à la suppression': 'Eligible for deletion',
    'Volume exporté éligible (octets)': 'Eligible exported volume (bytes)',
    'Revue manuelle': 'Manual review',
    'Exclus': 'Excluded',
    "Le volume exporté n'est pas le quota Google récupéré : les médias « Économiseur "
    "d'espace » envoyés avant le 1er juin 2021 ne comptent pas dans le quota, et l'espace "
    "n'est rendu qu'après la purge de la corbeille.":
        'The exported volume is not the Google storage you get back: “Storage saver” media '
        'uploaded before 1 June 2021 do not count against the quota, and the space is only '
        'freed once the trash is emptied.',
    'Rapport de campagne': 'Campaign report',
    'Rapport de simulation': 'Dry-run report',
    'Synthèse': 'Summary',
    'Campagne': 'Campaign',
    'Élément': 'Item',
    'Couleur': 'Colour',
    'Motifs': 'Reasons',
    'Éléments non éligibles (2 000 premiers)': 'Items not eligible (first 2,000)',
    'tentés': 'attempted',
    'mis à la corbeille': 'moved to trash',
    'en échec': 'failed',
    'ignorés': 'skipped',
    'non confirmés': 'unconfirmed',
    'suivi manuel': 'manual follow-up',
    "déclarés par l'utilisateur": 'declared by the user',
    'Copie binaire exacte en bibliothèque permanente': 'Exact binary copy in the permanent library',
    'Fichier local accessible': 'Local file reachable',
    'SHA-256 recalculé juste avant la suppression': 'SHA-256 recomputed just before deletion',
    'Pas dans un dossier temporaire': 'Not in a temporary folder',
    'Élément cloud identifié de façon unique': 'Cloud item uniquely identified',
    'Élément cloud vérifié indépendamment': 'Cloud item independently verified',
    'Aucune ambiguïté': 'No ambiguity',
    'Métadonnées préservées': 'Metadata preserved',
    'Politique de sauvegarde satisfaite': 'Backup policy met',
    'copie binaire exacte': 'exact binary copy',
    'contenu visuel identique': 'identical visual content',
    'correspondance probable': 'probable match',
    'candidat (métadonnées)': 'candidate (metadata)',
    'aucune': 'none',
    'JSON illisible ou incomplet': 'JSON unreadable or incomplete',
    'titre du JSON différent du nom': 'JSON title differs from the file name',
    'version modifiée de {}': 'edited version of {}',
    "original absent de l'export": 'original missing from the export',
    'vidéo de {}': 'video of {}',
    'plusieurs photos possibles pour la vidéo': 'several possible photos for the video',
    'un JSON pour plusieurs médias': 'one JSON for several media',
    'Chemin hors du dossier de transit : {}': 'Path outside the transit folder: {}',
    "Entrée absente de l'archive : {}": 'Entry missing from the archive: {}',
    "Archive .tgz non prise en charge, extrayez-la d'abord : {}":
        '.tgz archive not supported, extract it first: {}',
    'Source Takeout introuvable ou illisible : {}': 'Takeout source not found or unreadable: {}',
    # ---------------------------------------------------------------- interface
    'Espace :': 'Workspace:',
    "L'espace Google Photos n'a pas pu s'ouvrir : {}":
        'The Google Photos workspace could not open: {}',
    'Tri des photos': 'Photo sorting',
    'Nettoyage Google Photos': 'Google Photos cleanup',
    '1. Sources': '1. Sources',
    '2. Tableau de bord': '2. Dashboard',
    '3. Résultats': '3. Results',
    '4. Revue manuelle': '4. Manual review',
    '5. Nettoyage': '5. Cleanup',
    'Campagne interrompue détectée : elle sera vérifiée au prochain démarrage du nettoyage.':
        'Interrupted campaign found: it will be checked when the cleanup next starts.',
    "Arrêt en cours (l'élément en cours se termine)…": 'Stopping (the current item finishes)…',
    'Analyse terminée : {} simulation(s) produite(s).': 'Analysis finished: {} dry run(s) made.',
    'Simulation refaite pour {} compte(s).': 'Dry run redone for {} account(s).',
    'Nettoyage terminé. Vérifiez la corbeille Google Photos.':
        'Cleanup finished. Check the Google Photos trash.',
    'Sélectionnez des éléments absents de la bibliothèque locale (niveau 5).':
        'Select items missing from the local library (level 5).',
    "Choisissez d'abord une destination dans l'espace Tri des photos.":
        'First choose a destination in the Photo sorting workspace.',
    "Copier {} élément(s) depuis les exports Takeout vers {} en les triant comme d'habitude ? "
    "Rien n'est supprimé.":
        'Copy {} item(s) from the Takeout exports to {}, sorted as usual? Nothing is deleted.',
    'Import terminé : {} copié(s), {} déjà présent(s), {} échec(s).':
        'Import finished: {} copied, {} already there, {} failed.',
    'Exporter': 'Export',
    '{} ligne(s) exportée(s) vers {}': '{} row(s) exported to {}',
    "Journal d'audit": 'Audit log',
    'Échec : ': 'Failed: ',
    'Éligibles': 'Eligible',
    'Déjà à la corbeille': 'Already in trash',
    'Simulation': 'Dry run',
    'Approbation': 'Approval',
    "Chaque compte a sa propre simulation, son propre navigateur (profil dédié) et ses propres "
    "rapports. Les comptes approuvés sont traités en même temps. Connectez-vous vous-même dans "
    "la fenêtre du navigateur : l'application ne voit jamais votre mot de passe.":
        'Each account has its own dry run, its own browser (dedicated profile) and its own '
        'reports. Approved accounts are processed at the same time. Sign in yourself in the '
        'browser window: the application never sees your password.',
    'Refaire la simulation (tous les comptes)': 'Redo the dry run (all accounts)',
    'Ouvrir le rapport': 'Open the report',
    'Approuver…': 'Approve…',
    'Ouvrir le navigateur de connexion': 'Open the sign-in browser',
    "J'ai vérifié le lot pilote": 'I checked the pilot batch',
    'Démarrer le nettoyage des comptes approuvés': 'Start cleaning the approved accounts',
    'Arrêter': 'Stop',
    'Ouvrir la corbeille Google Photos': 'Open the Google Photos trash',
    "Exporter le journal d'audit": 'Export the audit log',
    'Suppression manuelle : liens directs des éléments éligibles et des éléments approuvés en '
    'revue':
        'Manual deletion: direct links of eligible items and of items approved in review',
    'Ouvrir le lien': 'Open the link',
    'Je les ai supprimés moi-même': 'I deleted them myself',
    'Journal': 'Log',
    'non approuvée': 'not approved',
    'approuvée': 'approved',
    'valide': 'valid',
    'à vérifier': 'to check',
    'vérifié': 'checked',
    "Ajoutez un compte Google dans l'onglet Sources.": 'Add a Google account in the Sources tab.',
    'Comptes approuvés prêts : {}': 'Approved accounts ready: {}',
    'Aucun compte approuvé : lancez une simulation, ouvrez son rapport, puis approuvez-la.':
        'No approved account: run a dry run, open its report, then approve it.',
    'Rapport': 'Report',
    'Rapport introuvable : refaites la simulation.': 'Report not found: redo the dry run.',
    'Simulation approuvée pour {}': 'Dry run approved for {}',
    'Navigateur': 'Browser',
    'Navigateur ouvert pour {} : connectez-vous vous-même, puis laissez la fenêtre ouverte.':
        'Browser opened for {}: sign in yourself, then leave the window open.',
    'Lot pilote': 'Pilot batch',
    'Avez-vous ouvert la corbeille Google Photos et vérifié que les éléments du lot pilote sont '
    'bien ceux attendus, et que les copies locales sont intactes ?':
        'Did you open the Google Photos trash and check that the pilot batch items are the '
        'expected ones, and that the local copies are intact?',
    'Nettoyage': 'Cleanup',
    'Démarrer la mise à la corbeille pour : {} ?\nChaque élément est revérifié juste avant '
    '(copies locales, hash du téléchargement, compte connecté).':
        'Start moving to trash for: {}?\nEach item is checked again just before (local '
        'copies, download hash, signed-in account).',
    'Suppression manuelle': 'Manual deletion',
    'Confirmez-vous avoir mis vous-même ces {} élément(s) à la corbeille ? Ce sera noté comme '
    'déclaré, non vérifié.':
        'Do you confirm you moved these {} item(s) to the trash yourself? It will be recorded '
        'as declared, not verified.',
    'Simulation {} : {}': 'Dry run {}: {}',
    'Simulation {} : {} à la corbeille, {} échec(s), {} ignoré(s)':
        'Dry run {}: {} moved to trash, {} failed, {} skipped',
    'Approuver la mise à la corbeille': 'Approve moving to trash',
    'Compte :': 'Account:',
    'Éléments éligibles :': 'Eligible items:',
    "<b>Avant d'approuver :</b><ul><li>Désactivez la sauvegarde automatique Google Photos sur "
    "vos téléphones et tablettes : sinon les photos supprimées peuvent être renvoyées dans le "
    "cloud.</li><li>Les éléments vont dans la corbeille Google Photos, d'où ils restent "
    "récupérables environ 60 jours. L'application ne vide jamais la corbeille.</li><li>Une "
    "photo mise à la corbeille disparaît aussi des albums partagés et des appareils "
    "synchronisés.</li><li>Seuls les doublons exacts (SHA-256 identique, vérifié juste avant) "
    "sont traités automatiquement ; un lot pilote est demandé la première fois.</li></ul>":
        '<b>Before approving:</b><ul><li>Turn off Google Photos auto-backup on your phones and '
        'tablets: otherwise deleted photos may be uploaded again.</li><li>Items go to the '
        'Google Photos trash, where they stay recoverable for about 60 days. The application '
        'never empties the trash.</li><li>A photo moved to the trash also disappears from '
        'shared albums and synced devices.</li><li>Only exact duplicates (identical SHA-256, '
        'checked just before) are processed automatically; a pilot batch is required the '
        'first time.</li></ul>',
    "Ouvrez d'abord le rapport de simulation de ce compte (bouton « Ouvrir le rapport »).":
        'First open the dry-run report of this account (“Open the report” button).',
    'adresse du compte Google': 'Google account address',
    'Recopiez exactement : ': 'Type exactly: ',
    'Confirmez le compte Google :': 'Confirm the Google account:',
    "J'ai désactivé la sauvegarde automatique sur mes appareils":
        'I turned off auto-backup on my devices',
    "J'ai compris que les éléments vont dans la corbeille Google Photos et que je dois la vider "
    "moi-même":
        'I understand that items go to the Google Photos trash and that I must empty it myself',
    'Approuver': 'Approve',
    'Copie exacte, tous les contrôles passés': 'Exact copy, all checks passed',
    'Revue manuelle requise': 'Manual review required',
    'Sauvegarde locale manquante ou non vérifiée': 'Local backup missing or not verified',
    'Exclu ou non pris en charge': 'Excluded or not supported',
    'En attente de traitement': 'Waiting to be processed',
    'Copie binaire exacte': 'Exact binary copy',
    'Contenu visuel identique': 'Identical visual content',
    'Candidat (métadonnées)': 'Candidate (metadata)',
    'Correspondance probable': 'Probable match',
    'Aucune correspondance': 'No match',
    'réussi': 'passed',
    'échec': 'failed',
    'vérifiée': 'verified',
    'non vérifiable': 'cannot be verified',
    'insuffisante': 'insufficient',
    'simulation': 'dry run',
    'éligibles': 'eligible',
    'déjà traités': 'already processed',
    "Aucune analyse pour l'instant.": 'No analysis yet.',
    "Lancer l'analyse (tous les comptes)": 'Run the analysis (all accounts)',
    'Ouvrir le dernier rapport': 'Open the latest report',
    "L'analyse importe les exports Takeout de chaque compte, indexe les bibliothèques locales, "
    "compare tout et produit une simulation par compte. Elle ne supprime, ne déplace et ne "
    "modifie rien.":
        'The analysis imports the Takeout exports of each account, indexes the local '
        'libraries, compares everything and makes one dry run per account. It deletes, moves '
        'and changes nothing.',
    'Bibliothèque locale': 'Local library',
    'Couverture de sauvegarde vérifiée': 'Verified backup coverage',
    'Volume supprimable estimé': 'Estimated removable volume',
    'Avancement du nettoyage': 'Cleanup progress',
    "Le volume exporté n'est pas le quota Google récupéré : les médias « Économiseur d'espace » "
    "envoyés avant le 1er juin 2021 ne comptent pas dans le quota, et l'espace n'est rendu "
    "qu'après la purge de la corbeille (60 jours, ou à la main).":
        'The exported volume is not the Google storage you get back: “Storage saver” media '
        'uploaded before 1 June 2021 do not count against the quota, and the space is only '
        'freed once the trash is emptied (60 days, or by hand).',
    'Tous les comptes': 'All accounts',
    '(aucune)': '(none)',
    'au moment du nettoyage': 'at cleanup time',
    'non éligible': 'not eligible',
    'présent dans le cloud': 'in the cloud',
    'disparu du cloud': 'gone from the cloud',
    'supprimé à la main (déclaré)': 'deleted by hand (declared)',
    'Rechercher (nom, lien)…': 'Search (name, link)…',
    'Tous les niveaux': 'All levels',
    'Éligibles seulement': 'Eligible only',
    'Ouvrir dans la revue manuelle': 'Open in manual review',
    'Importer les absents sélectionnés dans la bibliothèque…':
        'Import the selected missing items into the library…',
    'Exporter la sélection (CSV)…': 'Export the selection (CSV)…',
    'éléments': 'items',
    "Pas d'aperçu": 'No preview',
    'Aperçu': 'Preview',
    'Albums : ': 'Albums: ',
    'Date de prise de vue': 'Capture date',
    'Référence Google Photos': 'Google Photos reference',
    'Taille exportée': 'Exported size',
    'Type de correspondance': 'Match type',
    'Vérification cloud': 'Cloud check',
    'Éligibilité': 'Eligibility',
    'Ouvrir la version exportée': 'Open the exported version',
    'Ouvrir la version locale': 'Open the local version',
    'Critère': 'Criterion',
    'Exporté': 'Exported',
    'Local': 'Local',
    'Approuver (suppression manuelle)': 'Approve (manual deletion)',
    'Exclure': 'Exclude',
    'Protéger': 'Protect',
    'Importer dans la bibliothèque': 'Import into the library',
    "Une approbation ici n'autorise jamais la suppression automatique : l'élément rejoint la "
    "liste de suppression manuelle, avec son lien.":
        'An approval here never allows automatic deletion: the item joins the manual deletion '
        'list, with its link.',
    'Aucun élément à revoir.': 'Nothing to review.',
    'décision': 'decision',
    'Vidéo : utilisez « Ouvrir la version exportée »': 'Video: use “Open the exported version”',
    'Aucune version locale trouvée': 'No local version found',
    'Vidéo : utilisez « Ouvrir la version locale »': 'Video: use “Open the local version”',
    'Nom': 'Name',
    'Taille': 'Size',
    'Dimensions': 'Dimensions',
    'Date de prise de vue (EXIF)': 'Capture date (EXIF)',
    'Date Google Takeout': 'Google Takeout date',
    'Appareil': 'Camera',
    'Durée (s)': 'Duration (s)',
    'Codec / cadence': 'Codec / frame rate',
    'non calculé': 'not computed',
    'Correspondance': 'Match',
    'Rôle': 'Role',
    'Association JSON': 'JSON association',
    "L'élément sera ajouté à la liste de suppression MANUELLE (lien direct). L'automate ne le "
    "touchera jamais. Continuer ?":
        'The item will be added to the MANUAL deletion list (direct link). Automation will '
        'never touch it. Continue?',
    'Précédent': 'Previous',
    'Suivant': 'Next',
    'Charger les éléments à revoir': 'Load the items to review',
    'Zoom': 'Zoom',
    'Version exportée (cloud)': 'Exported version (cloud)',
    'Version locale': 'Local version',
    'Extensions exclues': 'Excluded extensions',
    'AAAA-MM-JJ (vide = sans limite)': 'YYYY-MM-DD (empty = no limit)',
    'Date de prise de vue minimale': 'Earliest capture date',
    'Date de prise de vue maximale': 'Latest capture date',
    'Comptes Google et exports Takeout': 'Google accounts and Takeout exports',
    'Comptes (gérés séparément)': 'Accounts (handled separately)',
    'Ajouter un compte…': 'Add an account…',
    'Retirer': 'Remove',
    'Archives ZIP ou dossiers Takeout du compte sélectionné':
        'ZIP archives or Takeout folders of the selected account',
    'Ajouter des archives ZIP…': 'Add ZIP archives…',
    'Ajouter un dossier extrait…': 'Add an extracted folder…',
    'Politique de sauvegarde': 'Backup policy',
    'Standard : une copie permanente vérifiée': 'Standard: one verified permanent copy',
    'Recommandée : deux copies vérifiées sur deux supports physiques distincts':
        'Recommended: two verified copies on two separate physical drives',
    'Personnalisée : nombre de copies indépendantes vérifiées':
        'Custom: number of verified independent copies',
    'Copies exigées (personnalisée)': 'Copies required (custom)',
    "Attester qu'un partage réseau n'est pas hébergé sur ce poste…":
        'Attest that a network share is not hosted on this computer…',
    "Deux dossiers ou deux partitions d'un même disque ne comptent que pour un support.":
        'Two folders or two partitions of the same disk count as one drive only.',
    'Partages attestés : ': 'Attested shares: ',
    'aucun': 'none',
    'Dossier ou lecteur local': 'Local folder or drive',
    'Promouvoir en bibliothèque permanente': 'Promote to permanent library',
    "Ce dossier comptera désormais comme une sauvegarde permanente. Confirmez qu'il s'agit "
    "bien d'un emplacement définitif, que vous conservez et sauvegardez.":
        'This folder will now count as a permanent backup. Confirm that it is a lasting '
        'location that you keep and back up.',
    'Sous-dossier à exclure': 'Subfolder to exclude',
    'Compte Google': 'Google account',
    "Adresse du compte Google (aucun mot de passe n'est demandé ni conservé) :":
        'Google account address (no password is asked for or kept):',
    'Adresse invalide ou déjà présente.': 'Invalid address, or already listed.',
    'Archives Google Takeout': 'Google Takeout archives',
    'Dossier Takeout extrait': 'Extracted Takeout folder',
    'Partage réseau indépendant': 'Independent network share',
    "Nom du serveur (par exemple NAS pour \\\\NAS\\photos). Vous attestez que ce partage n'est "
    "pas hébergé sur ce poste ; l'attestation est tracée.":
        'Server name (for example NAS for \\\\NAS\\photos). You attest that this share is not '
        'hosted on this computer; the attestation is logged.',
    'Bibliothèque permanente': 'Permanent library',
    'Dossiers et lecteurs locaux': 'Local folders and drives',
    'Validé': 'Validated',
    'Ajouter un dossier ou un lecteur…': 'Add a folder or drive…',
    'Promouvoir en bibliothèque permanente…': 'Promote to permanent library…',
    'Un dossier Takeout ne compte jamais comme sauvegarde, sauf promotion explicite et validée. '
    'Les lecteurs réseau (\\\\serveur\\partage) sont acceptés.':
        'A Takeout folder never counts as a backup, unless explicitly promoted and validated. '
        'Network drives (\\\\server\\share) are accepted.',
    'Exclusions et dates': 'Exclusions and dates',
    'Exclure un sous-dossier…': 'Exclude a subfolder…',
    'Sous-dossiers exclus': 'Excluded subfolders',
    # direct mode (no Takeout)
    'Inventaire direct arrêté pour {} : {}': 'Direct inventory stopped for {}: {}',
    'Inventaire de Google Photos dans le navigateur : {}':
        'Google Photos inventory in the browser: {}',
    '{} au lieu de {}': '{} instead of {}',
    '{} élément(s) repéré(s) dans la bibliothèque de {}': '{} item(s) found in the library of {}',
    "Parcours de la bibliothèque incomplet : aucun élément n'est considéré comme disparu.":
        'The library was not read to the end: no item is considered gone.',
    'Inventaire direct terminé pour {} : {} original(aux) vérifié(s)':
        'Direct inventory finished for {}: {} original(s) verified',
    '{} élément(s) déjà rattaché(s) à un autre compte Google : inventaire refusé pour {}':
        '{} item(s) already belong to another Google account: inventory refused for {}',
    '{} candidat(s) seront vérifiés à la prochaine analyse (limite de {} téléchargements par '
    'analyse).': '{} candidate(s) will be verified at the next analysis (limit of {} downloads '
                 'per analysis).',
    'Vérification des originaux dans Google Photos : {}':
        'Verifying originals in Google Photos: {}',
    'Original non vérifié : {}': 'Original not verified: {}',
    '{} échecs de suite': '{} failures in a row',
    '{}/{} original(aux) vérifié(s) pour {}': '{}/{} original(s) verified for {}',
    'élément lu en mode direct : aucun export local à lire':
        'item read in direct mode: no local export to read',
    "Compte {} en mode direct (sans Takeout) : ouvrez son navigateur de connexion et "
    "connectez-vous avant l'analyse.":
        'Account {} in direct mode (no Takeout): open its sign-in browser and sign in before '
        'the analysis.',
    "Mode Takeout : l'inventaire vient des exports ci-dessous. Retirez-les tous pour passer "
    "en mode direct.":
        'Takeout mode: the inventory comes from the exports below. Remove them all to switch '
        'to direct mode.',
    "Mode direct : la bibliothèque Google Photos de ce compte sera lue dans son navigateur, "
    "sans export Takeout. Ouvrez le navigateur de connexion, connectez-vous et laissez la "
    "fenêtre ouverte pendant l'analyse.":
        "Direct mode: this account's Google Photos library will be read in its browser, "
        'without a Takeout export. Open the sign-in browser, sign in and leave the window '
        'open during the analysis.',
    "Ouvre Edge ou Chrome avec un profil réservé à ce compte. Connectez-vous vous-même : "
    "aucun mot de passe n'est lu ni conservé.":
        'Opens Edge or Chrome with a profile reserved for this account. Sign in yourself: no '
        'password is read or kept.',
    'Ajoutez un compte Google.': 'Add a Google account.',
    'Comptes Google': 'Google accounts',
    'Exports Takeout du compte sélectionné (facultatif)':
        'Takeout exports of the selected account (optional)',
    'Mode Takeout': 'Takeout mode',
    'Mode direct': 'Direct mode',
    '{} : {} élément(s) dans Google Photos, {} original(aux) téléchargé(s) et vérifié(s), {} '
    'déjà connu(s).': '{}: {} item(s) in Google Photos, {} original(s) downloaded and verified, '
                      '{} already known.',
    "Original vérifié dans Google Photos (mode direct) : « Ouvrir la version exportée » "
    "l'affiche dans le navigateur":
        'Original verified in Google Photos (direct mode): "Open the exported version" shows '
        'it in the browser',
    "{} fichier(s) Takeout illisible(s) : l'export a été déplacé, supprimé ou se trouve sur "
    "un lecteur en ligne. Vérifiez les sources, ou retirez-les pour passer en mode direct.":
        '{} unreadable Takeout file(s): the export was moved, deleted or is on an online '
        'drive. Check the sources, or remove them to switch to direct mode.',
    # detailed status line
    "téléchargement et vérification de l'original (web)":
        'downloading and verifying the original (web)',
    'relecture des copies locales (SHA-256)': 're-reading the local copies (SHA-256)',
    'ouverture dans Google Photos (web)': 'opening in Google Photos (web)',
    'mise à la corbeille (web)': 'moving to the trash (web)',
    'contrôle de la corbeille (web)': 'checking the trash (web)',
    'clôture': 'closing',
    'reste environ {}': 'about {} left',
    '{} sur {}': '{} of {}',
    '{} élément(s)/s': '{} item(s)/s',
    '🌐 Google Photos (navigateur) en cours': '🌐 Google Photos (browser) at work',
    "{} — téléchargement et SHA-256 de l'original (web) — {}":
        '{} — downloading and hashing the original (web) — {}',
    "téléchargement et SHA-256 de l'original (web)": 'downloading and hashing the original (web)',
    '{} — défilement de la grille Google Photos (web) — {} élément(s) repéré(s)':
        '{} — scrolling the Google Photos grid (web) — {} item(s) found',
    'défilement de la grille Google Photos (web)': 'scrolling the Google Photos grid (web)',
    '{} élément(s) repéré(s)': '{} item(s) found',
    # connection test
    'Tester la connexion': 'Test the connection',
    'Test de connexion': 'Connection test',
    'Test de connexion réussi pour {}': 'Connection test passed for {}',
    'Test de connexion en échec pour {}': 'Connection test failed for {}',
    "Vérifie, sans rien supprimer ni modifier, que l'application voit votre compte, lit la "
    "grille de photos, reconnaît la visionneuse et sait télécharger un original.":
        'Checks, without deleting or changing anything, that the application sees your '
        'account, reads the photo grid, recognises the viewer and can download an original.',
    'Vérifiez que le navigateur de connexion est ouvert, que vous y êtes connecté à ce compte '
    'et que la page Google Photos est affichée, puis recommencez.':
        'Check that the sign-in browser is open, that you are signed in to this account and '
        'that the Google Photos page is shown, then try again.',
    'Navigateur du compte': "Account's browser",
    'Page Google Photos ouverte': 'Google Photos page open',
    'Compte connecté': 'Signed-in account',
    "Langue de l'interface reconnue": 'Interface language recognised',
    'Grille de photos lue': 'Photo grid read',
    'Dates des vignettes': 'Tile dates',
    'certaines dates sont illisibles : ces éléments seront téléchargés pour vérification '
    '(plus lent, mais sans risque)': 'some dates are unreadable: these items will be '
                                     'downloaded for checking (slower, but safe)',
    'Visionneuse reconnue (boutons Infos et Supprimer)': 'Viewer recognised (Info and Delete '
                                                         'buttons)',
    'Visionneuse reconnue': 'Viewer recognised',
    'élément déjà dans la corbeille': 'item already in the trash',
    "Téléchargement de l'original (effacé aussitôt)": 'Original download (deleted at once)',
    'Bon compte': 'Right account',
    '{} vignette(s), {} avec une date lisible': '{} tile(s), {} with a readable date',
    'plusieurs adresses sur la page : {}': 'several addresses on the page: {}',
    # plain categories
    "Sauvegardés à l'identique": 'Backed up identically',
    'Une copie exacte, octet pour octet, est sur vos disques et toutes les règles de sécurité '
    'sont remplies. Ils peuvent aller à la corbeille Google Photos.':
        'An exact, byte-for-byte copy is on your drives and every safety rule is met. They can '
        'go to the Google Photos trash.',
    'Copie identique, mais gardés': 'Identical copy, but kept',
    'Une copie exacte existe sur vos disques, mais une règle bloque (par exemple pas de '
    'deuxième copie sur un autre disque, ou fichier ambigu). Ils restent dans Google Photos.':
        'An exact copy exists on your drives, but a rule blocks it (for example no second copy '
        'on another drive, or an ambiguous file). They stay in Google Photos.',
    'Ressemblants, à vérifier par vous': 'Similar, for you to check',
    "Une photo semblable existe sur vos disques (même image réencodée, même date…) sans être "
    "identique. Rien n'est supprimé sans votre décision dans « Revue manuelle ».":
        'A similar photo exists on your drives (same picture re-encoded, same date…) but not an '
        'identical one. Nothing is deleted without your decision in "Manual review".',
    'Absents de vos disques': 'Not on your drives',
    "Aucune copie trouvée sur vos disques : ils restent dans Google Photos. Vous pouvez les "
    "importer dans votre bibliothèque depuis l'onglet Résultats.":
        'No copy found on your drives: they stay in Google Photos. You can import them into '
        'your library from the Results tab.',
    'Pas comparés': 'Not compared',
    "Mode direct : aucune photo de vos disques n'a la même date, ils n'ont donc pas été "
    "téléchargés pour comparaison. Ils restent dans Google Photos.":
        'Direct mode: no photo on your drives has the same date, so they were not downloaded '
        'for comparison. They stay in Google Photos.',
    'Exclus ou protégés': 'Excluded or protected',
    'Hors des dates choisies, protégés ou exclus par vous : ils restent dans Google Photos.':
        'Outside the chosen dates, protected or excluded by you: they stay in Google Photos.',
    'Masquer les chiffres détaillés': 'Hide the detailed figures',
    'Afficher les chiffres détaillés': 'Show the detailed figures',
    'Google Photos : {} élément(s) analysé(s). Vos disques : {} fichier(s), {}. Peut aller à '
    'la corbeille : {} élément(s), environ {}.':
        'Google Photos: {} item(s) analysed. Your drives: {} file(s), {}. Can go to the trash: '
        '{} item(s), about {}.',
    "Aucune analyse pour l'instant : lancez l'analyse.": 'No analysis yet: run the analysis.',
    "L'analyse fait l'inventaire de Google Photos (navigateur ou exports Takeout), lit vos "
    "disques, compare tout et prépare une simulation par compte. Elle ne supprime, ne déplace "
    "et ne modifie rien.":
        'The analysis takes the Google Photos inventory (browser or Takeout exports), reads '
        'your drives, compares everything and prepares one dry run per account. It deletes, '
        'moves and changes nothing.',
    'Voir la liste': 'See the list',
    'Toutes les situations': 'All situations',
    'Situation': 'Situation',
    'Détail': 'Detail',
    '{} Boutons vus sur la page : {}': '{} Buttons seen on the page: {}',
    '{} : {} Boutons vus sur la page : {}': '{}: {} Buttons seen on the page: {}',
    'aucun élément à ouvrir': 'no item to open',
    '{} ({} autre(s) élément(s) non reconnu(s) : {})':
        '{} ({} other item(s) not recognised: {})',
    "{} élément(s) de la grille appartiennent déjà à un autre compte configuré (partage avec "
    "un partenaire, ou export Takeout d'un compte ajouté à l'autre) : ils sont laissés de "
    "côté pour {}.":
        '{} grid item(s) already belong to another configured account (partner sharing, or a '
        "Takeout export of one account added to the other): they are left out for {}.",
    'Ce compte voit aussi les photos de :': 'This account also sees the photos of:',
    "Partage avec un partenaire Google Photos : les photos de l'autre compte apparaissent dans "
    "celui-ci. Elles restent à leur propriétaire et ne sont jamais nettoyées depuis ce compte.":
        "Google Photos partner sharing: the other account's photos show in this one. They "
        'stay with their owner and are never cleaned from this account.',
    '(aucun partage)': '(no sharing)',
    "Partage avec un partenaire : {} n'est pas un autre compte configuré (compte {}).":
        'Partner sharing: {} is not another configured account (account {}).',
    '{} photo(s) partagée(s) par un partenaire rendues à leur compte propriétaire':
        '{} photo(s) shared by a partner given back to their owner account',
    "{} élément(s) de la grille appartiennent déjà à un autre compte configuré (partage avec "
    "un partenaire, ou export Takeout d'un compte ajouté à l'autre) : ils sont laissés de "
    "côté pour {}. En cas de partage avec un partenaire, indiquez-le dans Sources (« Ce "
    "compte voit aussi les photos de »).":
        '{} grid item(s) already belong to another configured account (partner sharing, or a '
        "Takeout export of one account added to the other): they are left out for {}. For "
        'partner sharing, say so in Sources ("This account also sees the photos of").',
    'Vitesse': 'Speed',
    "Nombre d'onglets du navigateur qui téléchargent des originaux en même temps, pour chaque "
    "compte (mode direct). Au-delà de 3, Google peut ralentir ou demander une vérification.":
        'Number of browser tabs downloading originals at the same time, for each account '
        '(direct mode). Above 3, Google may slow down or ask for a check.',
    "Un disque dur classique est plus rapide lu par un seul fil : n'augmentez qu'avec "
    "prudence.": 'A classic hard disk is faster read by a single thread: increase with care.',
    'Onglets en parallèle par compte (Google Photos)':
        'Parallel tabs per account (Google Photos)',
    'Pause entre deux téléchargements, par onglet': 'Pause between two downloads, per tab',
    'Fils de lecture par disque SSD': 'Reading threads per SSD',
    'Fils de lecture par disque dur': 'Reading threads per hard disk',
    'Onglet supplémentaire indisponible : {}': 'Extra tab unavailable: {}',
    "Téléchargement introuvable : {}": "Download not found: {}",
    "Parcours rapide de la grille de {} : arrêt dès {} éléments déjà connus à la suite":
        "Quick crawl of {}'s grid: stops after {} already known items in a row",
    "Parcours rapide : {} élément(s) lus dans la grille, {} repris de la base pour {}":
        "Quick crawl: {} item(s) read in the grid, {} taken from the database for {}",
    "Parcours rapide de la grille Google Photos": "Quick crawl of the Google Photos grid",
    "Arrête le défilement dès qu'une longue série de photos déjà connues est atteinte, et "
    "reprend le reste depuis la base. Un parcours complet est refait au moins une fois par "
    "semaine : lui seul voit les photos retirées de Google, et les photos anciennes ajoutées "
    "depuis.":
        "Stops scrolling once a long run of already known photos is reached, and takes the "
        "rest from the database. A full crawl is still done at least once a week: only it "
        "sees photos removed from Google, and old photos added since.",
    "pas une photo": "not a photo",
    "copie locale non hachée": "local copy not hashed",
    "date de prise de vue différente": "different capture date",
    "nom de fichier différent": "different file name",
    "la version Google est plus grande": "Google's version is larger",
    "la version Google est moins compressée": "Google's version is less compressed",
    "photo identique à l'œil, de qualité égale ou supérieure en local : {}":
        "photo that looks the same, of equal or better quality locally: {}",
    "la version Google est de meilleure qualité : elle est gardée":
        "Google's version has the better quality: it is kept",
    "meilleure version sur Google": "better version in Google",
    "Dont photos quasi identiques (meilleure qualité en local)":
        "Of which near-identical photos (better quality locally)",
    "Meilleure version sur Google (gardée)": "Better version in Google (kept)",
    "Mises à la corbeille par jour (maximum)": "Moves to trash per day (maximum)",
    "Pause entre deux mises à la corbeille": "Pause between two moves to trash",
    "Photos quasi identiques": "Near-identical photos",
    "Nettoyer aussi une photo quasi identique quand la copie locale est de qualité égale ou "
    "supérieure":
        "Also clean a near-identical photo when the local copy has equal or better quality",
    "Désactivé par défaut. Une photo de Google peut alors aller à la corbeille si sa copie "
    "locale est la même image (pixels identiques, ou ressemblance au moins égale au seuil "
    "avec la même seconde de prise de vue et le même nom de fichier) et qu'elle a au moins "
    "autant de pixels (et autant d'octets à taille égale). Les autres contrôles restent : "
    "deux copies selon la politique, simulation, approbation, et original Google "
    "retéléchargé juste avant la corbeille. Si la version Google est meilleure, c'est elle "
    "qui est gardée.":
        "Off by default. A Google photo may then go to the trash if its local copy is the "
        "same picture (identical pixels, or a resemblance at least equal to the threshold "
        "with the same capture second and the same file name) and has at least as many "
        "pixels (and as many bytes at equal size). The other checks remain: two copies per "
        "the policy, dry run, approval, and the Google original downloaded again right "
        "before the trash. If Google's version is better, that one is kept.",
    "Ressemblance minimale": "Minimum resemblance",
    "Source Takeout {} : aucun des {} premiers fichiers n'est lisible, le reste de cette "
    "source est ignoré.":
        "Takeout source {}: none of the first {} files can be read, the rest of this source "
        "is skipped.",
    "bouton « {} » introuvable dans la boîte": "button \"{}\" not found in the dialog",
    "bouton de mise en corbeille non reconnu (boutons vus : {})":
        "trash button not recognised (buttons seen: {})",
    "bouton de confirmation non reconnu (boutons de la boîte : {})":
        "confirmation button not recognised (buttons of the dialog: {})",
    "visionneuse non reconnue (boutons vus : {})": "viewer not recognised (buttons seen: {})",
}
