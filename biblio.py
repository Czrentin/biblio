#!/usr/bin/env python3
"""biblio — compresse, tague et range les PDF de Téléchargements vers Livres/.

Usage :
    python3 biblio/biblio.py            # traite tous les PDF de ~/Downloads
    python3 biblio/biblio.py fichier.pdf [...]   # traite des fichiers précis
    python3 biblio/biblio.py -j 4       # 4 fichiers en parallèle

Pour chaque PDF :
  1. compression Ghostscript adaptative : meilleure qualité possible
     sous la limite de taille (LIMITE_MO)
  2. métadonnées Titre / Auteur écrites dans le PDF (auteur via series.json)
  3. rangement dans Livres/<Série>/, original mis à la corbeille
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pypdf import PdfReader, PdfWriter

LIVRES = Path(__file__).resolve().parent.parent
DOWNLOADS = Path.home() / "Downloads"
SERIES_JSON = Path(__file__).resolve().parent / "series.json"

LIMITE_MO = 100  # marge de sécurité sous la limite réelle de 105 Mo

# Presets (échelle, qualité JPEG), du meilleur au plus compressé.
# échelle 1.0 = pixels intacts, réencodage JPEG seul ; 0.7 = images
# rééchantillonnées à 70 % de leur résolution réelle. Le premier preset
# qui passe sous LIMITE_MO gagne.
PRESETS = [
    (1.0, 92),
    (1.0, 88),
    (1.0, 85),
    (0.85, 85),
    (0.7, 82),
    (0.6, 78),
    (0.5, 72),
]


def taille_mo(p: Path) -> float:
    return p.stat().st_size / 1_048_576


def nettoyer(nom: str) -> str:
    """Nettoie un nom de fichier : underscores -> espaces, espaces multiples."""
    return re.sub(r"\s+", " ", nom.replace("_", " ")).strip()


def parser_nom(pdf: Path):
    """"Dragon Ball (Perfect Edition) T06.pdf" -> (série, n° de tome).

    La série = tout ce qui précède un numéro de tome (T06, Tome 6, - 06…).
    Sans numéro détecté : (nom complet, None).
    """
    nom = nettoyer(pdf.stem)
    m = re.search(r"\s*[-–]?\s*(?:T(?:ome)?|vol(?:ume)?)?\s*\.?\s*(\d+)\s*$",
                  nom, flags=re.IGNORECASE)
    if m and m.start() > 0:
        return nom[: m.start()].strip(" -–"), int(m.group(1))
    return nom, None


def titre_livre(serie: str, tome: int | None) -> str:
    return f"{serie} T{tome:02d}" if tome is not None else serie


def charger_series() -> dict:
    if SERIES_JSON.exists():
        return json.loads(SERIES_JSON.read_text())
    return {}


def sauver_series(d: dict):
    SERIES_JSON.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n")


def dpi_effectif(pdf: Path) -> int | None:
    """Résolution réelle des images, mesurée sur quelques pages.

    Les scans déclarent souvent 72 dpi nominal (1 px = 1 pt) : le
    rééchantillonnage par dpi absolu ne se déclencherait jamais. On mesure
    donc pixels / taille de page pour rééchantillonner en proportion.
    """
    try:
        reader = PdfReader(pdf)
        n = len(reader.pages)
        dpis = []
        for i in {n // 4, n // 2, (3 * n) // 4}:
            page = reader.pages[i]
            largeur_pouces = float(page.mediabox.width) / 72
            for img in page.images[:1]:
                dpis.append(img.image.size[0] / largeur_pouces)
        return round(sorted(dpis)[len(dpis) // 2]) if dpis else None
    except Exception:
        return None


def compresser(src: Path, dst: Path, dpi: int | None, qualite: int) -> bool:
    cmd = [
        "gs", "-q", "-dBATCH", "-dNOPAUSE", "-dSAFER",
        "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5",
        "-dAutoRotatePages=/None",
        # force le réencodage des JPEG existants (sinon gs les copie tels quels)
        "-dPassThroughJPEGImages=false", "-dPassThroughJPXImages=false",
        "-dAutoFilterColorImages=false", "-dAutoFilterGrayImages=false",
        "-dColorImageFilter=/DCTEncode", "-dGrayImageFilter=/DCTEncode",
        f"-dJPEGQ={qualite}",
    ]
    if dpi:
        cmd += [
            "-dDownsampleColorImages=true",
            "-dColorImageDownsampleType=/Bicubic",
            f"-dColorImageResolution={dpi}",
            "-dColorImageDownsampleThreshold=1.0",
            "-dDownsampleGrayImages=true",
            "-dGrayImageDownsampleType=/Bicubic",
            f"-dGrayImageResolution={dpi}",
            "-dGrayImageDownsampleThreshold=1.0",
        ]
    cmd += [f"-sOutputFile={dst}", str(src)]
    return subprocess.run(cmd, capture_output=True).returncode == 0 and dst.exists()


def compresser_adaptatif(src: Path, dst: Path) -> str:
    """Essaie les presets du meilleur au pire, garde le premier sous la limite.

    Si même le meilleur preset produit un fichier plus gros que l'original
    et que l'original passe déjà sous la limite, on garde l'original tel quel.
    """
    reel = dpi_effectif(src)
    for echelle, q in PRESETS:
        if echelle < 1.0 and reel is None:
            continue  # dpi réel inconnu : on s'en tient au réencodage seul
        dpi = round(reel * echelle) if echelle < 1.0 else None
        if compresser(src, dst, dpi, q):
            if taille_mo(dst) <= LIMITE_MO:
                if taille_mo(dst) >= taille_mo(src) and taille_mo(src) <= LIMITE_MO:
                    shutil.copy2(src, dst)
                    return "original conservé (déjà optimal)"
                detail = f"JPEG {q}" if dpi is None else f"JPEG {q}, images à {int(echelle * 100)} %"
                return detail
        dst.unlink(missing_ok=True)
    raise RuntimeError(f"impossible de passer sous {LIMITE_MO} Mo")


def ecrire_metadata(pdf: Path, titre: str, auteur: str | None):
    reader = PdfReader(pdf)
    writer = PdfWriter()
    writer.append(reader)
    meta = {"/Title": titre}
    if auteur:
        meta["/Author"] = auteur
    writer.add_metadata(meta)
    tmp = pdf.with_suffix(".tmp.pdf")
    with open(tmp, "wb") as f:
        writer.write(f)
    tmp.replace(pdf)


def corbeille(p: Path):
    script = f'tell application "Finder" to delete POSIX file "{p}"'
    subprocess.run(["osascript", "-e", script], capture_output=True)


def traiter(p: Path, serie: str, auteur: str | None, titre: str) -> str:
    """Compresse, tague et range un PDF. Renvoie la ligne de bilan."""
    dest_dir = LIVRES / serie
    dest = dest_dir / f"{titre}.pdf"
    if dest.exists():
        return f"⏭  {titre} : existe déjà dans {serie}/, ignoré"
    taille_avant = taille_mo(p)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        reglage = compresser_adaptatif(p, tmp)
        ecrire_metadata(tmp, titre, auteur)
        dest_dir.mkdir(exist_ok=True)
        shutil.move(str(tmp), dest)
        corbeille(p)
        return (f"✓ {p.name} ({taille_avant:.0f} Mo) → "
                f"{dest.relative_to(LIVRES)} ({taille_mo(dest):.0f} Mo, {reglage})")
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return f"✗ {p.name} : échec : {e} — original intact"


def main():
    parser = argparse.ArgumentParser(
        description="Compresse, tague et range les PDF de ~/Downloads.")
    parser.add_argument("fichiers", nargs="*", type=Path,
                        help="PDF à traiter (défaut : tous ceux de ~/Downloads)")
    parser.add_argument("-j", "--jobs", type=int,
                        default=max(1, (os.cpu_count() or 2) // 2),
                        help="nombre de fichiers traités en parallèle "
                             "(défaut : moitié des cœurs)")
    args = parser.parse_args()

    if args.fichiers:
        pdfs = [p.expanduser().resolve() for p in args.fichiers]
    else:
        pdfs = sorted(DOWNLOADS.glob("*.pdf"))

    pdfs = [p for p in pdfs if p.exists()]
    if not pdfs:
        print("Aucun PDF à traiter dans ~/Downloads.")
        return

    series = charger_series()

    detectes = [(p, *parser_nom(p)) for p in pdfs]

    # Confirme série et auteur une seule fois par série détectée
    corrections = {}  # série détectée -> (série confirmée, auteur)
    for serie in dict.fromkeys(s for _, s, _ in detectes):
        print(f"\nSérie détectée : « {serie} »")
        rep = input(f"  Série [{serie}] : ").strip()
        confirmee = rep or serie
        auteur = series.get(confirmee)
        rep = input(f"  Auteur [{auteur or '?'}] : ").strip()
        auteur = rep or auteur
        if auteur:
            series[confirmee] = auteur
        corrections[serie] = (confirmee, auteur)
    sauver_series(series)

    plan = [[p, *corrections[s], titre_livre(corrections[s][0], tome)]
            for p, s, tome in detectes]

    # Récap + confirmation
    print(f"\n{len(plan)} PDF à traiter :\n")
    for p, serie, auteur, titre in plan:
        print(f"  • {p.name}  ({taille_mo(p):.0f} Mo)")
        print(f"      titre : {titre}   série : {serie}   auteur : {auteur or '?'}")
    if input("\nOn y va ? [O/n] ").strip().lower() in ("n", "non"):
        print("Annulé.")
        return

    jobs = max(1, min(args.jobs, len(plan)))
    print(f"\nTraitement ({jobs} en parallèle)…\n")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futurs = [pool.submit(traiter, *entree) for entree in plan]
        for futur in as_completed(futurs):
            print(f"  {futur.result()}")

    print("\nTerminé.")


if __name__ == "__main__":
    main()
