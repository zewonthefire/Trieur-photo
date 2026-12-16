# Doublons, conflits de noms et fichiers associés

Code : `src/trieur/core/hashing.py`, `src/trieur/core/duplicates.py`,
`src/trieur/core/planner.py`. Tests : `tests/test_preview.py`, `tests/test_executor.py`.

## Définition

Deux fichiers sont des doublons exacts **si et seulement si** leurs SHA-256 complets sont
égaux. Le nom, la date ou les métadonnées ne suffisent jamais.

## Détection en trois passes

1. **Taille.** Les fichiers (sources et destination existante) sont groupés par taille.
   Une taille unique n'est jamais hachée.
2. **Empreinte partielle.** SHA-256 du premier et du dernier Mio de chaque candidat.
3. **Empreinte complète.** SHA-256 en flux par blocs de 1 Mio (jamais de fichier entier en
   mémoire) pour les candidats restants. Résultat mis en cache.

La destination existante est indexée en lecture seule : un fichier déjà trié lors d'une
exécution précédente est reconnu, même sous un autre nom.

## Situations distinguées

| Statut | Définition | Traitement |
|---|---|---|
| Unique | aucun autre fichier de même contenu | rangé normalement |
| Original | le représentant d'un groupe d'identiques | rangé normalement |
| Identique | même SHA-256 qu'un autre fichier source | selon l'option choisie |
| Déjà en destination | même SHA-256 qu'un fichier déjà présent en destination | jamais recopié |
| Conflit de nom | même chemin de destination, contenu différent | suffixe `_001`, `_002`… |
| Variante probable | même date à la seconde, même appareil, contenu différent | conservée, signalée |

Dans un groupe d'identiques, l'original est choisi de façon déterministe : le fichier déjà
en destination, sinon la meilleure fiabilité de date, puis le chemin le plus court, puis
l'ordre alphabétique. Deux aperçus identiques donnent le même plan.

## Options

| Option | Effet |
|---|---|
| Ignorer les identiques (défaut) | seul l'original est copié/déplacé ; les autres restent intacts à leur place |
| Tout conserver | chaque copie est rangée, avec suffixe si le nom est pris |
| Dossier `_Duplicates` | les copies vont dans `_Duplicates\AAAA\MM\` à la racine de la destination |

Le renommage automatique des conflits est toujours actif (l'autre choix serait
d'écraser). **Aucune option ne supprime un doublon source.**

## Renommage

`IMG_1234.jpg`, `IMG_1234_001.jpg`, `IMG_1234_002.jpg`. La comparaison des noms ignore la
casse et la normalisation Unicode (NFC), comme NTFS. Les noms déjà présents en destination
sont réservés. À l'exécution, le renommage final utilise une primitive qui échoue si la
cible existe : un fichier apparu entre l'aperçu et l'exécution n'est jamais écrasé, le
fichier concerné est simplement signalé en erreur.

## Fichiers associés (sidecars)

Un sidecar est un fichier non média du même dossier et de même nom de base que son maître :
`photo.xmp`, `photo.jpg.xmp`, `photo.aae`, `photo.thm` (extensions configurables). Il suit
son maître : même dossier, même suffixe, même décision. Si un RAW et un JPEG portent le même
nom, le sidecar suit le RAW. Un sidecar sans maître est signalé « orphelin » et laissé en
place.

Les paires RAW + JPEG et photo + vidéo (Live Photo) de même nom de base reçoivent le même
suffixe quand elles arrivent dans le même dossier, pour rester côte à côte.
