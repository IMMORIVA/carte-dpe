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
import json
import re
import sys
import time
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


def main():
    lignes = []
    for cp in CODES_POSTAUX:
        l = telecharger(cp)
        print(f"{cp} : {len(l)} DPE (tous types de bâtiments)")
        lignes.extend(l)
    points = construire_points(lignes, CODES_POSTAUX)
    if not points:
        sys.exit("Aucun point obtenu : données existantes conservées.")
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    contenu = {
        "genere": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "codes_postaux": CODES_POSTAUX,
        "points": points,
    }
    SORTIE.write_text(json.dumps(contenu, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(points)} maisons (adresses uniques) écrites dans {SORTIE}")


if __name__ == "__main__":
    main()
