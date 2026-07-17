# biblio — traitement des livres PDF

Compresse, tague et range les PDF déposés dans `~/Downloads`.

## Utilisation

```sh
python3 ~/Documents/Livres/biblio/biblio.py
```

Ou sur des fichiers précis :

```sh
python3 ~/Documents/Livres/biblio/biblio.py ~/Downloads/monlivre.pdf
```

Les fichiers sont traités **en parallèle** (par défaut : moitié des cœurs
du Mac). L'option `-j` règle le nombre de traitements simultanés :

```sh
python3 ~/Documents/Livres/biblio/biblio.py -j 4
```

Pour chaque série détectée, le script demande **une fois** de confirmer le
nom de la série et l'auteur (entrée = garder la valeur proposée, les
auteurs connus viennent de `series.json`). Les titres sont ensuite générés
automatiquement : `<Série> TXX` (numéro de tome sur deux chiffres), ou
juste `<Série>` s'il n'y a pas de numéro. Un récap s'affiche avant
traitement. Les underscores des noms de fichiers sont convertis en espaces.

## Ce qu'il fait

1. **Compression adaptative** : vise la meilleure qualité possible sous
   **100 Mo** (limite `LIMITE_MO`). Il essaie d'abord un simple réencodage
   JPEG qualité 92 (pixels intacts), et ne rééchantillonne les images que
   si nécessaire pour passer sous la limite.
2. **Métadonnées** : écrit Titre et Auteur dans le PDF. La série est
   déduite du nom de fichier (`Kingdom - Tome 12.pdf` → série `Kingdom`),
   l'auteur vient de `series.json` (enrichi automatiquement quand tu
   réponds au prompt).
3. **Rangement** : déplace le résultat dans `Livres/<Série>/<Titre>.pdf`
   (le fichier est renommé d'après le titre) et met l'original de
   Téléchargements à la corbeille (récupérable).

## Réglages

Dans `biblio.py` :
- `LIMITE_MO` : taille maximale visée (100 Mo par défaut)
- `PRESETS` : la gamme qualité/rééchantillonnage essayée dans l'ordre

## Dépendances

- Ghostscript (`brew install ghostscript`) — déjà installé
- pypdf (`python3 -m pip install --user pypdf`) — déjà installé

## Astuce

Pour lancer simplement `biblio` depuis n'importe où, ajoute dans `~/.zshrc` :

```sh
alias biblio='python3 ~/Documents/Livres/biblio/biblio.py'
```
