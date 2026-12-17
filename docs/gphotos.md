# Nettoyage sûr Google Photos

Module ajouté en 1.2.0 ; **mode direct** (sans Takeout) ajouté en 1.3.0. Il libère de l'espace Google Photos en mettant à la corbeille
**uniquement** les photos et vidéos dont une copie identique est sauvegardée sur vos
disques locaux, après une vérification complète et votre approbation explicite.

> Principe : dans le doute, la photo est gardée. L'application ne demande jamais votre mot
> de passe Google, ne contourne aucune vérification de sécurité, **ne vide jamais la
> corbeille Google Photos** et ne supprime ni ne modifie jamais vos fichiers locaux.

## Vue d'ensemble

1. **Sources** : vous déclarez vos dossiers locaux (bibliothèque permanente, dossiers de
   transit) et vos comptes Google. Sans rien de plus, un compte est en **mode direct** :
   sa bibliothèque est lue dans son navigateur. Si vous avez des exports **Google
   Takeout** (ZIP ou dossiers extraits), vous pouvez les ajouter au compte à la place.
2. **Analyse** (sans rien modifier) : inventaire Google Photos (navigateur ou exports),
   indexation des disques locaux,
   comparaison sur 5 niveaux, contrôle d'éligibilité en 9 points, **simulation** par compte
   et rapports CSV / JSON / HTML.
3. **Revue** des cas incertains, côte à côte.
4. **Approbation** de la simulation d'un compte : phrase à recopier, compte à confirmer,
   sauvegarde automatique des téléphones désactivée, rapport ouvert.
5. **Nettoyage** : un navigateur Edge ou Chrome, sur un profil dédié où vous vous êtes
   connecté vous-même, met les éléments à la corbeille un par un, en revérifiant tout juste
   avant. Plusieurs comptes peuvent être traités en même temps.

Ouvrez l'espace avec le sélecteur **Espace : Nettoyage Google Photos** en haut de la
fenêtre.

## 1. Sources

- **Dossiers et lecteurs locaux.** Rôle *Bibliothèque permanente* (compte comme
  sauvegarde) ou *Dossier de transit* (ne compte jamais). Les lecteurs réseau
  `\\serveur\partage` sont acceptés. Un dossier Takeout ne compte jamais comme sauvegarde,
  sauf promotion explicite (bouton *Promouvoir*), tracée dans le journal.
- **Exclusions** : sous-dossiers, extensions, bornes de dates de prise de vue.
- **Comptes Google** : une adresse par compte (aucun mot de passe), et, si vous en avez,
  les archives Takeout de ce compte (sinon : mode direct, voir plus bas). Chaque compte a sa base d'inventaire, sa simulation, son navigateur (profil
  et port séparés) et son dossier de rapports. Un export dont des éléments appartiennent
  déjà à un autre compte est refusé.
- **Politique de sauvegarde** :
  - *Standard* : une copie permanente vérifiée ;
  - *Recommandée* (par défaut) : deux copies vérifiées sur **deux disques physiques
    distincts** ;
  - *Personnalisée* : N copies indépendantes vérifiées.

  Deux dossiers ou deux partitions d'un même disque comptent pour un seul support : le
  disque physique est identifié par Windows (numéro de série, bus). Un partage réseau
  compte comme support indépendant seulement si vous attestez qu'il n'est pas hébergé sur
  ce poste (attestation tracée). Un disque virtuel ou non identifiable reste « non
  vérifiable ».

### Mode direct (sans Takeout)

C'est le mode d'un compte sans export Takeout. Avant l'analyse :

1. dans *Sources*, sélectionnez le compte et cliquez **Ouvrir le navigateur de
   connexion** : Edge (ou Chrome) s'ouvre sur un profil réservé à ce compte ;
2. connectez-vous vous-même à Google Photos, puis **laissez la fenêtre ouverte** ;
3. cliquez **Tester la connexion** : chaque point (compte, langue, grille, visionneuse,
   téléchargement d'un original effacé aussitôt) s'affiche ✔ ou ✘, sans rien supprimer ;
4. lancez l'analyse depuis le tableau de bord.

Ce que fait l'analyse, pour chaque compte en mode direct (plusieurs comptes en même
temps) :

- elle fait défiler la grille de Google Photos de haut en bas et note, pour chaque
  élément, son lien et sa date affichée (rien n'est ouvert ni modifié) ;
- elle garde comme **candidats** les éléments dont la date correspond à celle d'un fichier
  local (date EXIF à 2 secondes près ; fenêtre large pour les vidéos et les fichiers sans
  EXIF) ;
- pour chaque candidat, elle ouvre l'élément, **télécharge l'original**, calcule son
  SHA-256 (et ses empreintes d'image pour la revue) puis **efface aussitôt** le fichier :
  rien du cloud ne reste sur le disque ;
- les originaux déjà vérifiés lors d'une analyse précédente ne sont pas retéléchargés.

Ensuite tout est identique : seul un SHA-256 égal à celui d'un fichier local rend un
élément éligible, la simulation et l'approbation sont obligatoires, et le nettoyage
retélécharge chaque original juste avant la corbeille (contrôle 6).

Réglages (groupe *Vitesse* de *Sources*) : nombre d'onglets qui téléchargent en même
temps (`direct_workers`, 3 par défaut, de 1 à 6 ; au-delà de 3, Google peut ralentir ou
demander une vérification) et pause entre deux téléchargements. Dans `gphotos.json` :
`direct_max_downloads` (2000 téléchargements par analyse ; le
reste attend l'analyse suivante), `direct_interval_s` (1 s entre deux téléchargements),
`direct_date_tolerance_s` (2 s). Le parcours de la grille prend environ une minute par
millier d'éléments ; le téléchargement dépend de votre connexion.

**Parcours rapide** (case du groupe *Vitesse*, cochée par défaut ; `direct_quick_crawl`) :
quand un parcours complet du compte date de moins de 7 jours
(`direct_full_crawl_days`), le défilement s'arrête dès que 300 éléments déjà connus se
suivent (`direct_quick_known`, 50 au minimum). Le reste de la bibliothèque est repris de
la base (lien et étiquette de la grille notés au parcours précédent). Un parcours rapide
ne déclare jamais rien disparu : seul le parcours complet, refait automatiquement au
moins une fois par semaine, voit les photos retirées de Google. La grille est triée par
date de prise de vue : une photo ancienne ajoutée entre-temps (vieux dossier scanné, par
exemple) n'est vue qu'au parcours complet suivant, et d'ici là elle est simplement
gardée.

Ce que la base retient d'une analyse à l'autre : pour les fichiers locaux, le chemin, la
taille, les dates, le SHA-256 et les empreintes d'image (un fichier inchangé, même taille
et même date de modification, n'est jamais relu) ; pour Google Photos, chaque élément de
la grille (lien, étiquette, date, compte) et, pour chaque original déjà téléchargé, son
SHA-256, son nom, sa taille et ses dimensions (jamais retéléchargé, même après une
analyse interrompue) ; les exports Takeout déjà importés.

L'analyse s'arrête pour ce compte (les autres continuent) si le navigateur n'est pas
ouvert, si un autre compte y est connecté, si la session expire, si Google demande une
vérification ou si l'interface ne correspond plus. Un parcours interrompu ne déclare
jamais un élément « disparu ».

### Comptes liés (partage avec un partenaire)

Si un compte voit les photos d'un autre dans sa propre grille (partage avec un partenaire
Google Photos), indiquez-le dans *Sources* : sélectionnez le compte qui **voit** les
photos, puis choisissez l'autre dans « Ce compte voit aussi les photos de ». Les photos
présentes dans les deux grilles sont alors rendues à leur propriétaire : elles ne peuvent
être nettoyées que depuis son compte. Si les deux comptes se voient l'un l'autre, une
photo présente dans les deux grilles n'a pas de propriétaire connu : elle est gardée des
deux côtés.

### Préparer un export Takeout (facultatif)

Sur <https://takeout.google.com>, ne cochez que **Google Photos**, format ZIP, taille
50 Go. Ajoutez toutes les archives du même export (`takeout-…-001.zip`, `-002.zip`…) :
elles sont lues sans être extraites. Les fichiers JSON de Takeout donnent la date Google,
le lien de chaque élément (`url`) et les albums ; leur nom tronqué à 46 caractères, les
compteurs `(1)` et les versions « -modifié » sont gérés.

## 2. Analyse et niveaux de correspondance

| Niveau | Méthode | Couleur possible | Automatisable |
|---|---|---|---|
| 1 | Copie binaire exacte (SHA-256) | vert | **oui** |
| 2 | Contenu visuel identique (pixels décodés, rotation EXIF appliquée) | orange | seulement avec l'option *Photos quasi identiques* |
| 3 | Correspondance probable (empreintes perceptuelles pHash, dHash, aHash ; images échantillonnées pour les vidéos avec ffmpeg) | orange | seulement avec l'option *Photos quasi identiques* (photos, 99 % et plus) |
| 4 | Candidat (métadonnées : date, dimensions, appareil, GPS, durée) | orange | non |
| 5 | Aucune correspondance | rouge | non |

Par défaut, les niveaux 2 à 4 ne sont **jamais** mis à la corbeille par l'automate : si
vous les approuvez en revue, ils rejoignent la liste de *suppression manuelle* (lien
direct vers l'élément), que vous traitez vous-même.

### Photos quasi identiques : garder la meilleure qualité (option, 1.3.9)

Groupe *Photos quasi identiques* de *Sources*, **désactivé par défaut**. Une fois coché,
une photo de Google peut aussi aller à la corbeille quand sa copie locale est la même
image et qu'elle est au moins aussi bonne :

- même image : pixels identiques (niveau 2), ou ressemblance perceptuelle d'au moins
  99 % (réglable de 97 à 100 %) avec la **même seconde de prise de vue** et le **même nom
  de fichier** (niveau 3) ; photos seulement, jamais les vidéos ;
- au moins aussi bonne : autant de pixels ou plus, et à taille égale autant d'octets ou
  plus (moins compressée).

Si c'est la version Google qui est meilleure (plus grande ou moins compressée), elle est
**gardée** et signalée « meilleure version sur Google ». Tous les autres garde-fous
restent : copies en bibliothèque permanente selon la politique de sauvegarde, simulation
et approbation, lot pilote, copie locale rehachée juste avant la corbeille (comparée à
son propre SHA-256 noté à l'analyse), original Google retéléchargé et comparé à
l'inventaire. Les fichiers locaux ne sont jamais modifiés. Activez l'option puis relancez
une analyse : les copies locales concernées sont alors hachées.

### Les 9 contrôles d'éligibilité

1. Copie binaire exacte en bibliothèque permanente.
2. Fichier local accessible (disque branché, fichier non « en ligne seulement »).
3. SHA-256 recalculé juste avant la suppression (aucun cache).
4. Pas dans un dossier temporaire ou de transit.
5. Élément cloud identifié de façon unique (lien Google Photos du JSON).
6. Élément cloud vérifié indépendamment : l'original téléchargé depuis Google Photos a
   le même SHA-256 que l'export.
7. Aucune ambiguïté (JSON associé sans doute, pas de version modifiée orpheline, pas de
   photo animée incomplète).
8. Métadonnées préservées (copie du JSON Takeout conservée).
9. Politique de sauvegarde satisfaite.

Couleurs : **vert** tout passe ; **orange** revue manuelle ; **rouge** sauvegarde locale
manquante ou non vérifiée ; **gris** exclu ou non pris en charge ; **bleu** en attente.

## 3. Simulation et rapports

Une simulation par compte, toujours avant toute suppression. Rapports dans
`%LOCALAPPDATA%\TrieurPhoto\reports\gphotos\<compte>\simulation-N\` :
`elements.csv` (séparateur `;`, ouvrable dans Excel), `elements.json`, `rapport.html`.
Colonnes : lien cloud, titre, date, niveau et méthode, chemins et disques locaux, SHA-256
de l'export et vérifié, taille, éligibilité, couleur, résultat de chaque contrôle, motifs
de refus, décision, approbation, résultat de suppression, horodatages, erreurs.

Le volume affiché est celui des fichiers exportés, **pas** le quota Google récupéré : les
médias « Économiseur d'espace » envoyés avant le 1er juin 2021 ne comptent pas dans le
quota, et l'espace n'est rendu qu'après la purge de la corbeille.

## 4. Approbation

Le bouton *Approuver…* de l'onglet *5. Nettoyage* exige, pour le compte choisi :

- d'avoir ouvert le rapport de la simulation ;
- de recopier exactement `METTRE N ÉLÉMENTS À LA CORBEILLE` (en anglais :
  `MOVE N ITEMS TO TRASH`) ;
- de retaper l'adresse du compte ;
- de confirmer que la sauvegarde automatique Google Photos est désactivée sur vos
  téléphones et tablettes (sinon les photos supprimées peuvent être renvoyées) ;
- d'accepter que les éléments partent dans la corbeille, que vous viderez vous-même.

L'approbation est liée à l'empreinte de la simulation (réglages, imports) et à celle de
chaque élément (lien, fichiers, hachages, copies locales). Si quoi que ce soit change, une
nouvelle simulation est exigée.

## 5. Nettoyage

1. *Ouvrir le navigateur de connexion* : Edge (ou Chrome) s'ouvre sur un profil dédié à ce
   compte. Connectez-vous **vous-même** à Google Photos, puis laissez la fenêtre ouverte.
   L'application s'y attache localement (port `9301` pour le premier compte, `9302` pour
   le deuxième…) ; elle ne voit ni ne stocke votre mot de passe.
2. *Démarrer le nettoyage des comptes approuvés* : un fil par compte, en parallèle.
   Pour chaque élément, dans l'ordre, chaque étape étant journalisée avant d'être faite :
   1. revalidation locale (copies présentes, SHA-256 recalculé) ;
   2. ouverture de l'élément par son lien, vérification du compte actif ;
   3. téléchargement de l'original et comparaison de son SHA-256 avec l'export ;
   4. mise à la corbeille (bouton de Google Photos, une seule boîte de confirmation
      reconnue) ;
   5. vérification que l'élément est bien dans la corbeille ;
   6. clôture et rapport.
3. **Lot pilote** : la première campagne d'un compte s'arrête après 5 éléments. Ouvrez la
   corbeille Google Photos, vérifiez, puis cliquez *J'ai vérifié le lot pilote*.
4. Rythme prudent : lots de 25, 10 s entre éléments, 500 par jour au plus. La pause et
   le maximum par jour se règlent dans *Sources* > *Vitesse*.
5. Arrêt immédiat du compte concerné (les autres continuent) si : le compte actif n'est
   pas le bon, la session a expiré, Google demande une vérification de sécurité ou un
   CAPTCHA, l'interface a changé, une boîte de dialogue imprévue apparaît, le hachage
   téléchargé diffère, une copie locale a changé. La main revient à vous.
6. Pause, reprise et arrêt propre entre deux éléments. Après un arrêt brutal, la reprise
   vérifie d'abord l'état réel de l'élément en cours (déjà dans la corbeille ou non) ;
   une mise à la corbeille n'est jamais rejouée à l'aveugle.

Tout est consigné dans un journal d'audit (append-only) exportable en CSV.

**Ce que l'application ne fait jamais** : vider la corbeille, supprimer définitivement,
retirer un élément d'un album partagé d'autrui, supprimer ou modifier un fichier local.

## Photos absentes en local

Les éléments de niveau 5 (aucune copie locale) peuvent être importés dans votre
bibliothèque depuis les exports Takeout : bouton *Importer les absents sélectionnés* de
l'onglet *3. Résultats*. Ils sont triés comme d'habitude vers la destination de l'espace
*Tri des photos* (copie seulement), datés par l'EXIF ou à défaut par la date Google.

## Ligne de commande (lecture seule)

```
trieur gphotos import     # importer les exports Takeout configurés
trieur gphotos analyze    # inventaire (Takeout ou navigateur) + indexation + comparaison
                          # + simulation (--basic : niveau 1)
trieur gphotos dry-run    # refaire les simulations
trieur gphotos status     # résumé par compte
trieur gphotos audit --out audit.csv
```

Options : `--gp-config fichier.json`, `--account adresse` (répétable). Aucune commande ne
peut mettre quoi que ce soit à la corbeille.

## Volume

Test de volume (`TRIEUR_GP_SCALE=100000 pytest tests/gphotos/test_scale_gphotos.py -s`) :
100 000 éléments Takeout et 180 000 fichiers locaux sur deux bibliothèques sont importés,
indexés, comparés au niveau 1 et simulés en moins de 2 minutes sur un conteneur Linux
modeste (fichiers minuscules : seul le travail de suivi est mesuré). Sur de vrais disques,
la durée est dominée par la lecture des fichiers pour le SHA-256 ; l'analyse est
incrémentale, donc une deuxième analyse ne relit que ce qui a changé.

## Limites connues et hypothèses

- Le pilotage de Google Photos repose sur son interface web. Les repères (boutons
  *Supprimer*, *Placer dans la corbeille*, *Télécharger*, menu du compte) sont reconnus en
  français et en anglais ; si Google change son interface, l'application s'arrête au
  premier écart au lieu de deviner.
- Le niveau 1 suppose que l'original téléchargé depuis le web est identique, octet pour
  octet, au fichier de Takeout. Le contrôle 6 le vérifie pour chaque élément : sinon
  l'élément est simplement gardé.
- La lecture vidéo n'est pas intégrée (le module multimédia de Qt n'est pas embarqué) :
  la revue montre une image de la vidéo (si ffmpeg est installé) et ouvre les deux
  versions dans le lecteur par défaut.
- ffmpeg est facultatif ; sans lui, les vidéos ne dépassent pas le niveau 4 sauf copie
  exacte.
- Mode direct : les éléments **archivés** et le **dossier verrouillé** n'apparaissent pas
  dans la grille de Google Photos ; ils ne sont donc ni vus ni nettoyés. La date lue dans
  la grille sert seulement à choisir quoi télécharger : une date illisible conduit à
  télécharger l'élément, jamais à le supprimer.
- Mode direct : si une photo a été retouchée dans Google Photos, le téléchargement web
  donne la version retouchée. Elle n'est nettoyée que si une copie locale identique de
  cette version existe ; la mise à la corbeille emporte alors aussi l'original non
  retouché gardé par Google. Si vous tenez à ces originaux, utilisez Takeout pour ces
  comptes.
- Ce module n'a pas encore été essayé sur un vrai compte Google : faites d'abord un essai
  sur un compte de test, avec quelques photos, avant votre vrai compte.
