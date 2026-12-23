"""Documents par classe : cours, exercices, corrections, annales, fiches.

Les fichiers sont conservés dans Supabase Storage (bucket privé) et leurs
informations dans la table documents_classe. Tout est lu et écrit avec le jeton
de l'utilisateur : ce sont les règles RLS de Supabase qui réservent l'ajout, la
modification et la suppression à l'administrateur.
"""
import os
import re

import requests

BUCKET = "documents-classes"
TYPES = ("cours", "exercice", "correction", "annale", "fiche", "autre")
RE_ID = re.compile(r"^[0-9a-fA-F-]{36}$")
RE_CHEMIN = re.compile(r"^docs/[0-9a-fA-F-]{36}\.[a-z0-9]{1,8}$")
TEXTES = {
    "classe": 40,
    "serie": 20,
    "matiere": 80,
    "chapitre": 150,
    "titre": 200,
    "nom_fichier": 255,
    "mime": 100,
    "examen": 60,
}


class ErreurSession(Exception):
    """Jeton expiré ou refusé : l'utilisateur doit se reconnecter."""


class ErreurDroits(Exception):
    """Action réservée à l'administrateur."""


class ErreurDonnees(Exception):
    """Données envoyées incorrectes."""


def _base() -> str:
    return os.getenv("SUPABASE_URL", "").rstrip("/")


def _entetes(jeton: str, representation: bool = False) -> dict:
    entetes = {
        "apikey": os.getenv("SUPABASE_ANON_KEY", ""),
        "Authorization": f"Bearer {jeton}",
        "Content-Type": "application/json",
    }
    if representation:
        entetes["Prefer"] = "return=representation"
    return entetes


def _verifier(r) -> None:
    if r.status_code < 400:
        return
    texte = (r.text or "").lower()
    if r.status_code == 401 or "jwt expired" in texte:
        raise ErreurSession()
    if r.status_code == 403 or "row-level security" in texte:
        raise ErreurDroits("Action réservée à l'administrateur.")
    raise RuntimeError(f"Supabase {r.status_code} : {(r.text or '')[:300]}")


def _id_valide(doc_id: str) -> str:
    if not RE_ID.match(doc_id or ""):
        raise ErreurDonnees("Identifiant de document invalide.")
    return doc_id


def _nettoyer_champs(d: dict, creation: bool) -> dict:
    sortie = {}
    for champ, maxi in TEXTES.items():
        if champ in d:
            valeur = str(d[champ] or "").strip()[:maxi]
            sortie[champ] = valeur or None
    if "type" in d:
        if d["type"] not in TYPES:
            raise ErreurDonnees("Type de document invalide.")
        sortie["type"] = d["type"]
    if "chemin" in d:
        if not RE_CHEMIN.match(str(d["chemin"] or "")):
            raise ErreurDonnees("Chemin de fichier invalide.")
        sortie["chemin"] = d["chemin"]
    if "taille" in d:
        sortie["taille"] = max(0, int(d["taille"] or 0))
    if "annee" in d:
        annee = d["annee"]
        if annee:
            annee = int(annee)
            if not 1900 <= annee <= 2100:
                raise ErreurDonnees("Année invalide.")
        sortie["annee"] = annee or None
    obligatoires = ("classe", "matiere", "titre", "nom_fichier", "type", "chemin") if creation else ("classe", "matiere", "titre")
    for champ in obligatoires:
        if (creation or champ in sortie) and not sortie.get(champ):
            raise ErreurDonnees(f"Le champ « {champ} » est obligatoire.")
    return sortie


def _ligne(jeton: str, doc_id: str):
    r = requests.get(
        f"{_base()}/rest/v1/documents_classe",
        headers=_entetes(jeton),
        params={"id": f"eq.{doc_id}", "select": "*"},
        timeout=10,
    )
    _verifier(r)
    lignes = r.json()
    return lignes[0] if lignes else None


def _supprimer_fichier(jeton: str, chemin: str) -> None:
    try:
        requests.delete(
            f"{_base()}/storage/v1/object/{BUCKET}/{chemin}",
            headers=_entetes(jeton),
            timeout=10,
        )
    except Exception:
        pass  # un fichier orphelin ne gêne pas : la ligne est déjà traitée


def est_admin(jeton: str) -> bool:
    r = requests.post(f"{_base()}/rest/v1/rpc/est_admin", headers=_entetes(jeton), json={}, timeout=8)
    _verifier(r)
    return r.json() is True


def lister(jeton: str) -> list:
    r = requests.get(
        f"{_base()}/rest/v1/documents_classe",
        headers=_entetes(jeton),
        params={"select": "*", "order": "classe.asc,matiere.asc,chapitre.asc,titre.asc", "limit": "2000"},
        timeout=10,
    )
    _verifier(r)
    return r.json()


def creer(jeton: str, donnees: dict) -> dict:
    champs = _nettoyer_champs(donnees, creation=True)
    r = requests.post(
        f"{_base()}/rest/v1/documents_classe",
        headers=_entetes(jeton, True),
        json=champs,
        timeout=10,
    )
    _verifier(r)
    lignes = r.json()
    if not lignes:
        raise ErreurDroits("Action réservée à l'administrateur.")
    return lignes[0]


def modifier(jeton: str, doc_id: str, donnees: dict) -> dict:
    _id_valide(doc_id)
    champs = _nettoyer_champs(donnees, creation=False)
    if not champs:
        raise ErreurDonnees("Rien à modifier.")
    ancien = _ligne(jeton, doc_id) if "chemin" in champs else None
    r = requests.patch(
        f"{_base()}/rest/v1/documents_classe",
        headers=_entetes(jeton, True),
        params={"id": f"eq.{doc_id}"},
        json=champs,
        timeout=10,
    )
    _verifier(r)
    lignes = r.json()
    if not lignes:
        raise ErreurDroits("Document introuvable ou action réservée à l'administrateur.")
    if ancien and ancien.get("chemin") and ancien["chemin"] != champs["chemin"]:
        _supprimer_fichier(jeton, ancien["chemin"])
    return lignes[0]


def supprimer(jeton: str, doc_id: str) -> dict:
    _id_valide(doc_id)
    ancien = _ligne(jeton, doc_id)
    if not ancien:
        raise ErreurDonnees("Document introuvable.")
    r = requests.delete(
        f"{_base()}/rest/v1/documents_classe",
        headers=_entetes(jeton, True),
        params={"id": f"eq.{doc_id}"},
        timeout=10,
    )
    _verifier(r)
    if not r.json():
        raise ErreurDroits("Action réservée à l'administrateur.")
    _supprimer_fichier(jeton, ancien["chemin"])
    return {"ok": True}


def lien(jeton: str, doc_id: str) -> dict:
    _id_valide(doc_id)
    ligne = _ligne(jeton, doc_id)
    if not ligne:
        raise ErreurDonnees("Document introuvable.")
    r = requests.post(
        f"{_base()}/storage/v1/object/sign/{BUCKET}/{ligne['chemin']}",
        headers=_entetes(jeton),
        json={"expiresIn": 3600},
        timeout=10,
    )
    _verifier(r)
    signe = r.json().get("signedURL", "")
    if not signe:
        raise RuntimeError("Lien signé absent de la réponse de Supabase.")
    if signe.startswith("/storage/v1"):
        signe = _base() + signe
    elif signe.startswith("/"):
        signe = f"{_base()}/storage/v1{signe}"
    return {"url": signe, "nom": ligne["nom_fichier"]}
