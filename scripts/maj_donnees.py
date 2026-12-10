#!/usr/bin/env python3
"""
Met à jour docs/data.json : maisons ayant un DPE (ADEME, logements existants
depuis juillet 2021) pour une liste de codes postaux.

Les paramètres d'appel reprennent l'URL générée par l'export du site
data.ademe.fr (filtres code_departement_ban_eq et code_postal_ban_search).

Sécurité : si l'API échoue ou ne renvoie rien, le script s'arrête avec une
erreur et NE TOUCHE PAS au fichier existant (la carte garde ses anciennes données).

Dépendances : pip install -r requirements.txt
"""
import codecs
import csv
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import zlib
from datetime import datetime, timezone
from pathlib import Path

import requests
from pyproj import Transformer

API = "https://data.ademe.fr/data-fair/api/v1/datasets/dpe03existant/lines"
CODES_POSTAUX = ["33360", "33270", "33370", "33880", "33670"]
DEPARTEMENT = "33"
SORTIE = Path(__file__).resolve().parent.parent / "docs" / "data.json"

CHAMPS = [
    "numero_dpe", "date_etablissement_dpe", "etiquette_dpe", "etiquette_ges",
    "type_batiment", "annee_construction", "periode_construction",
    "surface_habitable_logement", "adresse_ban", "code_postal_ban",
    "coordonnee_cartographique_x_ban", "coordonnee_cartographique_y_ban",
    "type_energie_principale_chauffage", "type_generateur_chauffage_principal",
]


def telecharger(cp: str) -> list[dict]:
    """Toutes les lignes (tous types de bâtiments) d'un code postal."""
    params = {
        "draft": "false",
        "size": 10000,
        "sort": "-date_etablissement_dpe",
        "code_departement_ban_eq": DEPARTEMENT,
        "code_postal_ban_search": cp,
        "select": ",".join(CHAMPS),
    }
    url, lignes = API, []
    session = requests.Session()
    session.headers["User-Agent"] = "carte-dpe/1.0 (mise a jour hebdomadaire)"
    while url:
        for tentative in range(5):
            try:
                r = session.get(url, params=params, timeout=90)
                if r.status_code == 200:
                    break
                print(f"  HTTP {r.status_code}, nouvelle tentative…", file=sys.stderr)
            except requests.RequestException as e:
                print(f"  Erreur réseau ({e}), nouvelle tentative…", file=sys.stderr)
            time.sleep(2 ** tentative)
        else:
            sys.exit(f"Échec de l'API pour {cp} : abandon, données existantes conservées.")
        data = r.json()
        lignes.extend(data.get("results", []))
        url, params = data.get("next"), None  # 'next' contient déjà tous les paramètres
    return lignes


def _nombre(v):
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def _reparer_texte(t: str) -> str:
    """Corrige les accents mal encodés présents dans certaines adresses sources (ex. 'CÃ nac')."""
    if "Ã" in t or "Â" in t:
        try:
            return t.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return t.replace("Ã ", "é")  # cas observé : « CÃ nac » = « Cénac » dont un octet a été perdu
    return t


def construire_points(lignes: list[dict], codes: list[str]) -> list[dict]:
    """Garde les maisons des codes postaux voulus, une ligne par adresse (DPE le plus récent)."""
    transfo = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    par_adresse: dict[str, dict] = {}
    for l in lignes:
        if str(l.get("code_postal_ban")) not in codes:
            continue
        if (l.get("type_batiment") or "").strip().lower() != "maison":
            continue
        adresse = _reparer_texte((l.get("adresse_ban") or "").strip())
        x, y = _nombre(l.get("coordonnee_cartographique_x_ban")), _nombre(l.get("coordonnee_cartographique_y_ban"))
        if not adresse or x is None or y is None:
            continue
        if not re.search(r"\b\d{5}\b", adresse):
            continue  # adresse réduite au nom de la commune : point placé au centre du village, trompeur
        date = str(l.get("date_etablissement_dpe") or "")[:10]
        cle = adresse.upper()
        if cle in par_adresse and par_adresse[cle]["d"] >= date:
            continue
        lon, lat = transfo.transform(x, y)
        m = re.search(r"\b\d{5}\s+(.+)$", adresse)
        annee = _nombre(l.get("annee_construction"))
        surface = _nombre(l.get("surface_habitable_logement"))
        par_adresse[cle] = {
            "n": l.get("numero_dpe"),
            "a": adresse,
            "c": m.group(1).strip() if m else "",
            "cp": str(l.get("code_postal_ban")),
            "d": date,
            "e": (l.get("etiquette_dpe") or "").strip().upper(),
            "g": (l.get("etiquette_ges") or "").strip().upper(),
            "p": l.get("periode_construction") or "",
            "y": int(annee) if annee else None,
            "s": round(surface, 1) if surface else None,
            "h": l.get("type_energie_principale_chauffage") or "",
            "t": l.get("type_generateur_chauffage_principal") or "",
            "lat": round(lat, 6),
            "lon": round(lon, 6),
        }
    return sorted(par_adresse.values(), key=lambda p: (p["cp"], p["a"]))


# ---------------------------------------------------------------------------
# Ventes DVF (Demandes de valeurs foncières, DGFiP / Etalab) : ventes de maisons des 5 dernières années
# Source : https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres-geolocalisees (Licence Ouverte)
# Mise à jour par la DGFiP en avril et en octobre ; Alsace, Moselle et Mayotte absents.
# ---------------------------------------------------------------------------
# Les fichiers sont nationaux, un par année (« DVF 2022 », …, « DVF 2026 (1er semestre) »), ~600 Mo au total.
# L'ancien découpage par département (files.data.gouv.fr/geo-dvf/latest/csv/...) a été supprimé par le producteur.
# On retrouve les adresses actuelles via l'API de data.gouv.fr (l'identifiant du jeu de données, lui, est stable).
DVF_DATASET_API = "https://www.data.gouv.fr/api/1/datasets/5cc1b94a634f4165e96436c1/"
UA = {"User-Agent": "carte-dpe/1.0 (mise a jour hebdomadaire)"}


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return s.strip()


def ressources_dvf() -> dict[int, dict]:
    """Une ressource (fichier) par année, d'après le catalogue data.gouv.fr."""
    r = requests.get(DVF_DATASET_API, timeout=60, headers=UA)
    r.raise_for_status()
    par_annee = {}
    for x in r.json().get("resources", []):
        titre = x.get("title") or ""
        print(f"  ressource DVF : {titre} | {x.get('format')} | {x.get('filesize')} octets | {x.get('last_modified')}")
        m = re.match(r"^\s*DVF\s+(20\d\d)\b", titre)
        if m and "unique" not in titre.lower():
            par_annee[int(m.group(1))] = x
    return par_annee


def _octets(r):
    """Octets du fichier, décompressés au fil de l'eau s'il est au format gzip (même en plusieurs blocs)."""
    gz, d = None, None
    for morceau in r.iter_content(chunk_size=1 << 20):
        if gz is None:
            gz = morceau[:2] == b"\x1f\x8b"
            d = zlib.decompressobj(16 + zlib.MAX_WBITS) if gz else None
        if not gz:
            yield morceau
            continue
        while morceau:
            yield d.decompress(morceau)
            if d.eof:
                morceau, d = d.unused_data, zlib.decompressobj(16 + zlib.MAX_WBITS)
            else:
                morceau = b""


def _lignes_texte(r):
    """Lignes de texte (UTF-8) prêtes pour csv.DictReader, sans jamais charger le fichier entier en mémoire."""
    decodeur = codecs.getincrementaldecoder("utf-8-sig")()
    reste = ""
    for octets in _octets(r):
        reste += decodeur.decode(octets)
        lignes = reste.split("\n")
        reste = lignes.pop()
        for ligne in lignes:
            yield ligne + "\n"
    reste += decodeur.decode(b"", final=True)
    if reste:
        yield reste


def lire_dvf(url: str, annee: int) -> list[dict]:
    """Lit un fichier DVF national en continu et garde les ventes qui touchent nos codes postaux
    (toutes les lignes de ces ventes : une vente peut déborder sur une commune voisine)."""
    gardees, groupe, garde, courant = [], [], False, None
    with requests.get(url, stream=True, timeout=(30, 600), headers=UA, allow_redirects=True) as r:
        r.raise_for_status()
        for l in csv.DictReader(_lignes_texte(r)):
            if l.get("id_mutation") != courant:      # les lignes d'une même vente se suivent dans le fichier
                if garde:
                    gardees.extend(groupe)
                groupe, garde, courant = [], False, l.get("id_mutation")
            groupe.append(l)
            if l.get("code_postal") in CODES_POSTAUX:
                garde = True
        if garde:
            gardees.extend(groupe)
    return gardees


def telecharger_dvf(annee: int, ressource: dict) -> list[dict]:
    urls = [ressource.get("url")]
    if ressource.get("id"):
        urls.append(f"https://www.data.gouv.fr/fr/datasets/r/{ressource['id']}")   # adresse de secours (redirige vers le dernier fichier)
    derniere = None
    for tentative in range(3):
        for url in [u for u in urls if u]:
            try:
                return lire_dvf(url, annee)
            except Exception as e:          # réseau, fichier tronqué, redirection…
                derniere = e
                print(f"  DVF {annee} : échec ({e}) sur {url}", file=sys.stderr)
        time.sleep(5 * (tentative + 1))
    raise RuntimeError(f"DVF {annee} : téléchargement impossible ({derniere})")


def agreger_ventes(lignes: list[dict]) -> list[dict]:
    """Une ligne par vente de maison (mutation). Les lignes DVF sont par parcelle et par local."""
    par_mutation: dict[str, list[dict]] = {}
    for l in lignes:
        if l.get("id_mutation"):
            par_mutation.setdefault(l["id_mutation"], []).append(l)
    ventes = []
    for lignes_m in par_mutation.values():
        if not _norm(lignes_m[0].get("nature_mutation")).startswith("vente"):
            continue
        types = {_norm(l.get("type_local")) for l in lignes_m if l.get("type_local")}
        if "maison" not in types or types - {"maison", "dependance"}:
            continue  # pas de maison, ou lot mixte (appartement, local pro…) dont le prix serait trompeur
        # prix : la valeur foncière est répétée sur chaque ligne de la vente ; on additionne les valeurs DISTINCTES
        # (une vente en plusieurs dispositions à prix différents donne bien le total, sans double compte)
        prix = sum({v for v in (_nombre(l.get("valeur_fonciere")) for l in lignes_m) if v})
        if prix <= 0:
            continue
        maisons, vues = [], set()
        for l in lignes_m:
            if _norm(l.get("type_local")) == "maison":
                cle = (l.get("id_parcelle"), l.get("surface_reelle_bati"), l.get("nombre_pieces_principales"))
                if cle not in vues:
                    vues.add(cle)
                    maisons.append(l)
        bati = sum(_nombre(l.get("surface_reelle_bati")) or 0 for l in maisons)
        terrain, vues_t = 0.0, set()
        for l in lignes_m:
            cle = (l.get("id_parcelle"), l.get("code_nature_culture"), l.get("surface_terrain"))
            if cle not in vues_t:
                vues_t.add(cle)
                terrain += _nombre(l.get("surface_terrain")) or 0
        coords = [(_nombre(l.get("latitude")), _nombre(l.get("longitude"))) for l in maisons]
        coords = [c for c in coords if c[0] is not None and c[1] is not None]
        if not coords:
            continue
        m0 = maisons[0]
        numero = str(m0.get("adresse_numero") or "").strip()
        adresse = " ".join(x for x in [numero + str(m0.get("adresse_suffixe") or "").strip(), (m0.get("adresse_nom_voie") or "").strip()] if x)
        pieces = _nombre(m0.get("nombre_pieces_principales"))
        ventes.append({
            "d": str(m0.get("date_mutation") or "")[:10],
            "p": int(round(prix)),
            "s": int(round(bati)) if bati else None,
            "t": int(round(terrain)) if terrain else None,
            "r": int(pieces) if pieces else None,
            "n": len(maisons),
            "a": adresse,
            "u": int(numero) if numero.isdigit() else None,
            "c": (m0.get("nom_commune") or "").strip(),
            "cp": str(m0.get("code_postal") or ""),
            "lat": round(sum(c[0] for c in coords) / len(coords), 6),
            "lon": round(sum(c[1] for c in coords) / len(coords), 6),
        })
    return sorted(ventes, key=lambda v: v["d"], reverse=True)


def recuperer_ventes(ancien: dict) -> tuple[list[dict], str]:
    """Renvoie (ventes, signature des fichiers). Les fichiers ne changent qu'en avril et en octobre :
    si la signature est la même que la dernière fois, on réutilise les ventes déjà calculées."""
    ressources = ressources_dvf()
    if not ressources:
        raise RuntimeError("aucun fichier DVF annuel trouvé dans le catalogue data.gouv.fr")
    signature = hashlib.sha1(json.dumps(
        [(a, r.get("id"), r.get("last_modified"), r.get("filesize")) for a, r in sorted(ressources.items())]
    ).encode()).hexdigest()
    if ancien.get("ventes") and ancien.get("ventes_source") == signature and not os.environ.get("FORCER_DVF"):
        print("DVF : fichiers inchangés depuis la dernière mise à jour, ventes conservées.")
        return ancien["ventes"], signature
    lignes = []
    for annee, ressource in sorted(ressources.items()):
        l = telecharger_dvf(annee, ressource)
        print(f"DVF {annee} : {len(l)} lignes pour nos codes postaux")
        lignes.extend(l)
    return agreger_ventes(lignes), signature


def main():
    lignes = []
    for cp in CODES_POSTAUX:
        l = telecharger(cp)
        print(f"{cp} : {len(l)} DPE (tous types de bâtiments)")
        lignes.extend(l)
    points = construire_points(lignes, CODES_POSTAUX)
    if not points:
        sys.exit("Aucun point obtenu : données existantes conservées.")

    # Ventes DVF : un échec ne doit jamais bloquer la mise à jour des DPE ; on garde alors les ventes précédentes
    try:
        ancien = json.loads(SORTIE.read_text(encoding="utf-8"))
    except Exception:
        ancien = {}
    ventes, source = ancien.get("ventes", []), ancien.get("ventes_source", "")
    try:
        ventes, source = recuperer_ventes(ancien)
        if not ventes:
            raise RuntimeError("aucune vente trouvée")
        print(f"{len(ventes)} ventes de maisons (DVF)")
    except Exception as e:
        print(f"ATTENTION : ventes DVF non mises à jour ({e}). Les ventes précédentes sont conservées.", file=sys.stderr)
        ventes, source = ancien.get("ventes", []), ancien.get("ventes_source", "")  # signature inchangée : nouvel essai au prochain lancement

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    contenu = {
        "genere": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "codes_postaux": CODES_POSTAUX,
        "points": points,
        "ventes": ventes,
        "ventes_source": source,
    }
    SORTIE.write_text(json.dumps(contenu, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(points)} maisons (adresses uniques) et {len(ventes)} ventes écrites dans {SORTIE}")


if __name__ == "__main__":
    main()
