# Carte des DPE (maisons) mise à jour automatiquement

Chaque lundi, GitHub télécharge les nouveaux DPE de l'ADEME pour les codes postaux
33360, 33270, 33370, 33880 et 33670, régénère la carte et la republie à la même adresse.

## Mise en place (une seule fois, ~10 minutes)

1. Créez un compte gratuit sur https://github.com
2. Cliquez sur **New repository**. Donnez un nom (ex. `carte-dpe`), choisissez **Public**
   (obligatoire pour GitHub Pages gratuit), puis **Create repository**.
3. Décompressez ce dossier. Dans le dépôt, cliquez sur **Add file > Upload files** et
   glissez-y TOUT le contenu : `docs/`, `scripts/`, `requirements.txt`, `README.md`
   et le dossier `.github/`.
   - Le dossier `.github` est caché sur Mac (Cmd + Maj + point) et parfois sur Windows.
   - S'il ne se téléverse pas : **Add file > Create new file**, tapez comme nom
     `.github/workflows/maj-carte.yml` (les `/` créent les dossiers) et collez le contenu
     du fichier de même nom.
   - Cliquez sur **Commit changes**.
4. **Settings > Pages > Build and deployment > Source : GitHub Actions**.
5. Onglet **Actions > Mise à jour de la carte DPE > Run workflow** pour lancer la première
   mise à jour (1 à 3 minutes). Si GitHub demande d'activer les workflows, acceptez.
6. La carte est ensuite disponible sur `https://VOTRE-PSEUDO.github.io/carte-dpe/`.

Ensuite, plus rien à faire : la mise à jour se relance seule chaque lundi.
Vous pouvez aussi la relancer à tout moment à l'étape 5.

## Fichiers

- `scripts/maj_donnees.py` : interroge l'API ADEME et écrit `docs/data.json`.
- `docs/index.html` : la carte (Leaflet + OpenStreetMap), avec filtres.
- `.github/workflows/maj-carte.yml` : la planification hebdomadaire.
- `docs/data.json` : données d'exemple (code postal 33360), remplacées dès le premier lancement.

## Modifier les codes postaux

Éditez la liste `CODES_POSTAUX` en haut de `scripts/maj_donnees.py` (et `DEPARTEMENT`
si besoin), puis relancez le workflow.

## En cas de problème

- **Le workflow est en échec (croix rouge)** : ouvrez-le dans l'onglet Actions et copiez-moi
  le message d'erreur. Si l'API ADEME est indisponible, la carte garde les anciennes
  données, rien n'est effacé. Il suffit de relancer plus tard.
- **La carte est vide** : attendez la fin du premier workflow, puis rechargez la page.

## Confidentialité

Les données viennent de l'open data de l'ADEME, mais la carte publiée est accessible à
toute personne qui connaît son adresse web (la page demande aux moteurs de recherche de
ne pas l'indexer, ce qui ne l'empêche pas d'être visible). N'y mettez pas de données
supplémentaires. Si vous utilisez ces adresses pour du démarchage, le RGPD s'applique.
