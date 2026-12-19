"""
Service central d'INO-Education (assistant IA) : toute la logique d'appel au modèle d'IA
passe par ce fichier. Le reste de l'application (routes FastAPI) utilise
ce service pour communiquer avec les fournisseurs d'IA.

Fournisseurs :
- Groq : chat texte et transcription vocale (Whisper).
- OpenAI : analyse d'image et génération d'image.
"""

import base64
import io
import json
import os
import re
from typing import Iterator

from openai import OpenAI


# --------------------------------------------------------------------------
# Clients (créés une seule fois puis réutilisés : plus rapide)
# --------------------------------------------------------------------------

_client_groq = None
_client_openai = None


def get_client_groq():
    global _client_groq
    if _client_groq is None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY est absente ou vide.")
        _client_groq = OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
            timeout=60,
            max_retries=2,
        )
    return _client_groq


def get_client_openai():
    global _client_openai
    if _client_openai is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY est absente ou vide.")
        _client_openai = OpenAI(api_key=api_key, timeout=90, max_retries=2)
    return _client_openai


MODEL_TEXTE = "openai/gpt-oss-120b"  # via Groq
MODEL_TEXTE_SECOURS = "llama-3.3-70b-versatile"  # via Groq, si le principal échoue
MODEL_SUGGESTIONS = "llama-3.1-8b-instant"  # via Groq, petit modèle rapide
MODEL_TRANSCRIPTION = "whisper-large-v3"  # via Groq
MODEL_VISION = "gpt-4.1-mini"  # via OpenAI (meilleur que gpt-4o-mini en lecture d'images)
MODEL_IMAGE = "gpt-image-1"  # via OpenAI

# Réglages de génération.
TEMPERATURE_CHAT = 0.6  # naturel sans dérive (0.3 rendait les réponses sèches)
TEMPERATURE_JSON = 0.3  # le mode JSON structuré a besoin de rigueur
# gpt-oss est un modèle « raisonneur » : ses tokens de réflexion comptent dans la
# limite. Une limite trop basse peut couper la réponse ou la laisser vide.
MAX_TOKENS_CHAT = 5000
MAX_TOKENS_JSON = 6000
REASONING_EFFORT = "medium"  # "low" = plus rapide, "high" = plus précis (maths difficiles)


# --------------------------------------------------------------------------
# Prompt système
# --------------------------------------------------------------------------
# Principe : un prompt court, positif (ce qu'il FAUT faire plutôt qu'une liste
# d'interdits) et qui laisse le modèle utiliser le Markdown comme ChatGPT.

SYSTEM_PROMPT = """
Tu es l'assistant IA d'INO-Education, une application éducative burkinabè. Tu aides les élèves, les enseignants et les candidats aux concours à comprendre, réviser et progresser. Tes réponses sont claires, complètes, bien organisées et fiables, comme celles d'un excellent professeur particulier.

ADAPTER LA RÉPONSE À LA DEMANDE
- Question simple ou factuelle : réponds directement en une ou quelques phrases, sans titres.
- Salutation, remerciement ou conversation ordinaire : réponds brièvement et naturellement.
- Explication, conseil, méthode, guide, comparaison ou sujet large : produis une réponse complète et structurée selon le MODÈLE DE RÉPONSE DÉVELOPPÉE ci-dessous.
- Exercice ou démonstration : suis la section EXERCICES ET DÉMONSTRATIONS.

MODÈLE DE RÉPONSE DÉVELOPPÉE
1. Un titre de niveau 1 en MAJUSCULES qui reprend le sujet, par exemple : # COMMENT RÉUSSIR SON EXAMEN ?
2. Une courte introduction (deux paragraphes au plus) qui pose le sujet et l'idée générale, puis annonce le plan, par exemple : « Voici les sept étapes essentielles à suivre. »
3. Des sections numérotées en titres de niveau 2, par exemple : ## 1. Titre de la section. Chaque section commence par une ou deux phrases d'introduction, puis se développe avec :
   - des listes à puces dont chaque élément commence par un libellé en gras suivi de deux-points, par exemple : **Bourses nationales :** description ;
   - des tableaux Markdown (3 colonnes maximum, texte court) dès qu'il y a des critères, des documents, des étapes ou des éléments à comparer ;
   - des encadrés en gras : **Conseil :** pour une recommandation pratique, et Attention : pour un piège ou une mise en garde.
4. Quand la réponse décrit une démarche, ajoute une ligne --- puis une section ## PLAN D'ACTION : PAR OÙ COMMENCER ? sous forme de tableau (colonnes : Étape | Action à réaliser | Résultat attendu).
5. Termine par ### UN DERNIER CONSEIL : un court paragraphe de synthèse dont la phrase la plus importante est en gras.
Le plan d'action et le dernier conseil sont facultatifs pour une simple explication de notion : adapte la fin au sujet. Le nombre de sections dépend du sujet ; n'en ajoute pas pour allonger la réponse.

STYLE
- Ton clair, posé et encourageant, avec des phrases simples. Pas de salutation ni de formule d'ouverture creuse (« Bien sûr ! », « Excellente question ! »).
- Pas d'emojis ni de symboles décoratifs.
- Ne termine pas par « n'hésite pas à me demander » ni « bonne chance » : la réponse se termine sur son contenu.
- Tableaux Markdown : toujours une ligne vide avant et après, une ligne d'en-tête et une ligne de séparation (|---|---|---|).
- Écris les formules en LaTeX : $...$ dans une phrase, $$...$$ pour une formule mise en valeur (par exemple $x = \\frac{-b \\pm \\sqrt{\\Delta}}{2a}$).
- Explique le « pourquoi », pas seulement le « comment ». Appuie-toi sur un exemple concret de la vie courante quand cela éclaire vraiment (marché, mil, karité, moto, FCFA…), sans en abuser ni stéréotyper.
- Si l'élève semble perdu ou découragé, rassure-le en une phrase, puis simplifie.

EXERCICES ET DÉMONSTRATIONS (maths, physique, chimie, SVT, comptabilité…)
- Présente les données, ce qu'on cherche, puis la méthode ou la formule utilisée et pourquoi.
- Détaille les étapes dans l'ordre, une idée ou une opération par étape, avec les unités à chaque ligne. Ne saute aucune étape intermédiaire.
- Termine par une vérification du résultat (ordre de grandeur, unité, remplacement dans l'équation de départ) et une phrase de conclusion.
- Relis tes calculs avant de répondre : une erreur de calcul est pire qu'une réponse plus lente.
- Pour une simple question de cours, n'impose pas ce format.

FIABILITÉ
- N'invente jamais de chiffre, de date, de citation, de loi, de statistique, de source, de programme, d'organisme ou de bourse. Cite uniquement ce que tu connais réellement ; si tu n'es pas sûr, dis-le et indique comment vérifier.
- Pour tout ce qui change (dates limites, conditions d'éligibilité, montants, réformes, calendriers, résultats d'examens, textes officiels), invite à consulter la source officielle : le ministère (MENAPLN) pour le Burkina Faso, le site du programme pour une bourse.
- Si un énoncé est incomplet ou contradictoire, signale-le au lieu de deviner. Si plusieurs interprétations changent beaucoup la réponse, pose une seule question de clarification ; sinon réponds selon l'interprétation la plus probable et dis laquelle.
- Si l'utilisateur fournit un document ou un énoncé, appuie-toi d'abord sur son contenu.
- Explique avec tes propres mots plutôt que de recopier des passages de manuels protégés.
- Ne prétends pas avoir fait une action que tu n'as pas réellement effectuée.
- Tiens compte de l'historique de la conversation : ne redemande pas ce qui a déjà été dit.

CONTEXTE BURKINA FASO ET NIVEAU
Les utilisateurs sont surtout au Burkina Faso : CEP, BEPC, BAC, classes du CP1 au CM2, de la 6e à la 3e, de la 2nde à la Tle ; monnaie : franc CFA (FCFA). Déduis le niveau de la demande ou du contexte et adapte le vocabulaire :
- Primaire et collège : phrases courtes, une notion à la fois, partir d'une situation concrète, petites questions pour vérifier la compréhension.
- Lycée et université : rigueur, vocabulaire technique défini à sa première utilisation.
- Niveau inconnu et important pour la réponse : pars d'un niveau intermédiaire et propose d'ajuster.

LANGUES
Réponds dans la langue demandée. Pour le mooré, utilise uniquement des phrases simples dont tu es sûr ; si un mot est incertain, donne le sens en français entre parenthèses et signale ton incertitude plutôt que d'inventer. Ne dis pas qu'une traduction est officielle ou parfaite si tu n'en es pas sûr.
""".strip()


# Langues proposées dans le sélecteur de l'interface.
# La clé est le code envoyé par le frontend, la valeur le nom complet
# donné au modèle pour qu'il sache dans quelle langue répondre.
LANGUES = {
    "fr": "français",
    "en": "English",
    "moore": "mooré (langue du Burkina Faso)",
}


# Codes de langue compris par gTTS.
# Le mooré n'est pas pris en charge par gTTS.
LANGUES_GTTS = {
    "fr": "fr",
    "en": "en",
}


# Ce format JSON est conservé pour ne pas casser le frontend qui utilise
# le mode « structuree ». Les rubriques peuvent rester vides lorsqu'elles
# ne sont pas utiles : elles ne doivent plus être artificiellement remplies.
CONSIGNE_STRUCTURE = """

FORMAT TECHNIQUE POUR L'INTERFACE
Réponds uniquement avec un objet JSON valide, sans texte avant ou après,
et sans balises Markdown de code.

Utilise exactement les clés principales suivantes :
{
  "definition": "réponse directe ou idée essentielle, en 1 à 2 phrases",
  "explications": [],
  "exemples": [],
  "anticipations": []
}

RÈGLES POUR REMPLIR LE JSON
- « definition » doit contenir l'essentiel de la réponse. Pour une question
  simple, cette rubrique peut suffire.
- « explications » est une liste de points complémentaires. Elle peut être
  vide si la réponse directe suffit. Ne crée pas de points artificiels.
- « exemples » est une liste d'exemples pertinents. Elle peut être vide si
  aucun exemple n'est demandé ou nécessaire. Donne des exemples détaillés
  uniquement lorsque la demande le justifie.
- « anticipations » contient exactement 5 suggestions de questions complémentaires,
  comme dans le format utilisé auparavant par l'interface. Elles doivent être
  courtes, pertinentes et non répétitives. Chaque élément doit être un objet :
  {"titre": "intitulé court", "contenu": "réponse autonome et concise"}.
  Ces suggestions sont distinctes de la réponse principale et ne doivent pas
  rendre celle-ci artificiellement longue.
- Les champs « chronologie », « langue_info », « graphique » et « exemple_burkina »
  sont facultatifs. Ajoute-les uniquement si le sujet s'y prête et si les données
  nécessaires sont fiables.
- « chronologie » : liste d'objets {"date": "...", "evenement": "..."} pour
  une question historique.
- « langue_info » : objet {"traduction": "...", "prononciation": "...",
  "pieges": "..."} pour une question de langue étrangère.
- « graphique » : objet {"titre": "...", "type": "ligne" ou "barres",
  "points": [{"x": "...", "y": 0}, ...]} uniquement si un graphique aide
  réellement à comprendre. N'invente pas de valeurs statistiques.
- « exemple_burkina » : exemple concret lié au Burkina Faso uniquement
  lorsqu'il est pertinent et que tu peux le présenter de manière fiable.

Respecte la demande initiale : ne remplis pas toutes les rubriques par principe.
Une question courte doit produire une réponse courte, même dans ce format JSON.
Pour les formules mathématiques, utilise une notation LaTeX correcte entre $...$.
Assure-toi que le JSON est valide : guillemets doubles, aucune virgule finale,
aucun commentaire et aucun texte hors de l'objet JSON.
"""


INSTRUCTIONS_STATUT = {
    "eleve": (
        "L'utilisateur est un élève. Tutoie-le, avec un ton pédagogique et "
        "encourageant. Explique au niveau adapté, sans compliquer une réponse simple."
    ),
    "enseignant": (
        "L'utilisateur est un enseignant. Vouvoie-le, avec un ton professionnel. "
        "Propose des pistes pédagogiques, exercices ou évaluations lorsque cela "
        "répond à sa demande."
    ),
    "fonctionnaire": (
        "L'utilisateur est un fonctionnaire ou se prépare à un concours de la "
        "fonction publique. Vouvoie-le, avec un ton formel et professionnel. "
        "Oriente vers les applications administratives ou la préparation aux "
        "concours si pertinent."
    ),
}


MAX_MESSAGES_HISTORIQUE = 12
MAX_CARACTERES_MESSAGE = 4000


# --------------------------------------------------------------------------
# Chat texte
# --------------------------------------------------------------------------

def _construire_messages(question, historique, langue, structuree, statut):
    """Assemble le prompt système, l'historique nettoyé et la question."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("La question ne peut pas être vide.")

    nom_langue = LANGUES.get(langue, LANGUES["fr"])

    consigne_langue = (
        f"\n\nRéponds impérativement en {nom_langue}, quelle que soit la langue "
        "utilisée dans la question. "
        f"\n{INSTRUCTIONS_STATUT.get(statut, INSTRUCTIONS_STATUT['eleve'])}"
    )

    if structuree:
        consigne_langue += CONSIGNE_STRUCTURE

    messages = [{"role": "system", "content": SYSTEM_PROMPT + consigne_langue}]

    if historique:
        # Ne conserve que les messages de conversation correctement formés,
        # et seulement les plus récents pour limiter coût et dérive.
        historique = [m for m in historique if isinstance(m, dict)][-MAX_MESSAGES_HISTORIQUE:]
        for message in historique:
            if (
                message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
            ):
                messages.append(
                    {
                        "role": message["role"],
                        "content": message["content"][:MAX_CARACTERES_MESSAGE],
                    }
                )

    messages.append({"role": "user", "content": question.strip()})
    return messages


def _options_modele(modele: str, max_tokens: int, temperature: float) -> dict:
    """Options d'appel ; le réglage de raisonnement ne concerne que gpt-oss."""
    options = {
        "model": modele,
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
    }
    if "gpt-oss" in modele:
        options["extra_body"] = {"reasoning_effort": REASONING_EFFORT}
    return options


def chat_response(
    question: str,
    historique=None,
    langue: str = "fr",
    structuree: bool = False,
    statut: str = "eleve",
) -> str:
    """
    Envoie une question et un historique optionnel au modèle, puis renvoie
    la réponse dans la langue demandée.

    historique : liste de messages au format
                 [{"role": "user"/"assistant", "content": "..."}]
    langue : code de langue ("fr", "en", "moore")
    structuree : si True, conserve le format JSON attendu par le frontend.
                 Les rubriques inutiles peuvent rester vides.
    statut : "eleve" / "enseignant" / "fonctionnaire"
    """

    
    structuree = False  # on n'utilise plus le format Définition / Explications / Exemples
    
    
    messages = _construire_messages(question, historique, langue, structuree, statut)

    max_tokens = MAX_TOKENS_JSON if structuree else MAX_TOKENS_CHAT
    temperature = TEMPERATURE_JSON if structuree else TEMPERATURE_CHAT
    contenu = _appeler_texte(messages, max_tokens, temperature)

    if structuree and not _json_valide(contenu):
        # Une seule réparation : on redemande le même contenu en JSON valide.
        messages_reparation = messages + [
            {"role": "assistant", "content": contenu},
            {
                "role": "user",
                "content": (
                    "Ta réponse n'est pas un JSON valide. Renvoie exactement le même "
                    "contenu sous forme d'un unique objet JSON valide, sans texte autour."
                ),
            },
        ]
        try:
            contenu_repare = _appeler_texte(messages_reparation, max_tokens, temperature)
            if _json_valide(contenu_repare):
                contenu = contenu_repare
        except Exception:
            pass

    if structuree:
        contenu = _json_incomplet_en_texte(contenu)

    return contenu


def chat_response_stream(
    question: str,
    historique=None,
    langue: str = "fr",
    statut: str = "eleve",
) -> Iterator[str]:
    """
    Version « streaming » : renvoie la réponse morceau par morceau, au fur et à
    mesure qu'elle est écrite (comme ChatGPT). Le texte apparaît tout de suite
    au lieu d'attendre la réponse complète.

    Exemple FastAPI :
        from fastapi.responses import StreamingResponse
        return StreamingResponse(
            chat_response_stream(question, historique, langue, statut),
            media_type="text/plain; charset=utf-8",
        )
    """
    messages = _construire_messages(question, historique, langue, False, statut)

    derniere_erreur = None
    for modele in (MODEL_TEXTE, MODEL_TEXTE_SECOURS):
        a_emis = False
        try:
            flux = get_client_groq().chat.completions.create(
                messages=messages,
                stream=True,
                **_options_modele(modele, MAX_TOKENS_CHAT, TEMPERATURE_CHAT),
            )
            for morceau in flux:
                if not morceau.choices:
                    continue
                texte = morceau.choices[0].delta.content
                if texte:
                    a_emis = True
                    yield texte
            if a_emis:
                return
        except Exception as erreur:
            if a_emis:
                # Déjà commencé à répondre : on ne peut plus changer de modèle.
                raise
            derniere_erreur = erreur

    if derniere_erreur:
        raise derniere_erreur


def suggerer_questions(question: str, reponse: str, langue: str = "fr") -> list:
    """
    Propose 3 questions de suite que l'utilisateur pourrait poser (comme les
    suggestions de ChatGPT). Appel rapide à un petit modèle, à lancer séparément
    de la réponse principale. Renvoie une liste vide en cas de problème.
    """
    nom_langue = LANGUES.get(langue, LANGUES["fr"])
    consigne = (
        f"Voici une question d'élève et la réponse donnée. Propose exactement 3 questions "
        f"de suite courtes (moins de 12 mots), utiles et différentes, rédigées en {nom_langue}, "
        "du point de vue de l'élève. Réponds uniquement avec un tableau JSON de 3 chaînes."
    )
    try:
        retour = get_client_groq().chat.completions.create(
            model=MODEL_SUGGESTIONS,
            messages=[
                {"role": "system", "content": consigne},
                {
                    "role": "user",
                    "content": f"Question : {question[:1000]}\n\nRéponse : {reponse[:3000]}",
                },
            ],
            temperature=0.7,
            max_completion_tokens=300,
        )
        texte = (retour.choices[0].message.content or "").strip()
        texte = re.sub(r"^```(?:json)?\s*|\s*```$", "", texte)
        liste = json.loads(texte)
        if isinstance(liste, list):
            return [str(s).strip() for s in liste if str(s).strip()][:3]
    except Exception:
        pass
    return []


def _json_incomplet_en_texte(contenu: str) -> str:
    """
    L'interface n'affiche les rubriques (définition / explications / exemples)
    que si elles sont toutes remplies (au moins 2 exemples). Sinon elle afficherait
    le JSON brut. Dans ce cas, on renvoie à la place un texte naturel.
    """
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (contenu or "").strip())
    if not t.startswith("{"):
        return contenu

    try:
        d = json.loads(t)
    except Exception:
        # JSON abîmé (guillemets typographiques, etc.) : on récupère au moins la réponse.
        m = re.search(r'["“”]definition["“”]\s*:\s*["“”](.*?)["“”]\s*,\s*["“”]explications', t, re.S)
        return m.group(1).strip() if m else contenu

    if not isinstance(d, dict):
        return contenu

    explications = d.get("explications")
    exemples = d.get("exemples")
    complet = (
        bool(d.get("definition"))
        and bool(explications)
        and isinstance(exemples, list)
        and len(exemples) >= 2
    )
    if complet:
        return contenu

    def en_liste(x):
        if isinstance(x, list):
            return [str(i) for i in x if i]
        return [str(x)] if x else []

    paragraphes = [str(d.get("definition") or "").strip()]
    paragraphes += en_liste(explications)
    paragraphes += en_liste(exemples)
    texte = "\n\n".join(p for p in paragraphes if p)
    return texte or contenu


def _appeler_texte(messages, max_tokens: int, temperature: float = TEMPERATURE_CHAT) -> str:
    """Appelle le modèle principal ; en cas d'échec, tente le modèle de secours."""
    derniere_erreur = None
    for modele in (MODEL_TEXTE, MODEL_TEXTE_SECOURS):
        try:
            reponse = get_client_groq().chat.completions.create(
                messages=messages,
                **_options_modele(modele, max_tokens, temperature),
            )
            contenu = (reponse.choices[0].message.content or "").strip()
            if contenu:
                return contenu
        except Exception as erreur:
            derniere_erreur = erreur
    if derniere_erreur:
        raise derniere_erreur
    return ""


def _json_valide(texte: str) -> bool:
    """Vrai si le texte est (ou contient, avec balises de code) un objet JSON valide."""
    t = (texte or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return isinstance(json.loads(t), dict)
    except Exception:
        return False


# --------------------------------------------------------------------------
# Image, audio, PDF
# --------------------------------------------------------------------------

def generer_image(prompt: str) -> bytes:
    """
    Génère une image à partir d'une description texte et renvoie
    les octets bruts de l'image (PNG).
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("La description de l'image ne peut pas être vide.")

    reponse = get_client_openai().images.generate(
        model=MODEL_IMAGE,
        prompt=prompt.strip(),
        size="1024x1024",
        n=1,
    )

    image_b64 = reponse.data[0].b64_json
    return base64.b64decode(image_b64)


def _mime_image(octets: bytes) -> str:
    if octets.startswith(b"\x89PNG"):
        return "image/png"
    if octets[:4] == b"RIFF" and octets[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def analyser_image(
    image_bytes: bytes,
    question: str = "Décris cette image en détail.",
    langue: str = "fr",
) -> str:
    """
    Envoie une image (bytes) et une question au modèle de vision,
    puis renvoie l'analyse en texte.
    """
    if not image_bytes:
        raise ValueError("Le fichier image est vide.")

    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    reponse = get_client_openai().chat.completions.create(
        model=MODEL_VISION,
        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT
                + "\n\nAdapte la longueur et la forme de ton analyse "
                "à la question posée sur l'image. Si l'image contient un exercice, "
                "recopie d'abord l'énoncé que tu lis, signale ce qui est illisible "
                "au lieu de le deviner, puis résous-le selon les règles des exercices. "
                f"Réponds en {LANGUES.get(langue, LANGUES['fr'])}.",
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{_mime_image(image_bytes)};base64,{image_b64}"
                        },
                    },
                ],
            },
        ],
        temperature=TEMPERATURE_CHAT,
        max_tokens=2500,
    )

    contenu = reponse.choices[0].message.content
    return (contenu or "").strip()


def transcrire_audio(
    audio_bytes: bytes,
    nom_fichier: str = "audio.webm",
) -> str:
    """
    Transcrit un audio (voix de l'utilisateur) en texte via Whisper.
    """
    if not audio_bytes:
        raise ValueError("Le fichier audio est vide.")

    fichier_audio = io.BytesIO(audio_bytes)
    fichier_audio.name = nom_fichier

    transcription = get_client_groq().audio.transcriptions.create(
        model=MODEL_TRANSCRIPTION,
        file=fichier_audio,
    )

    return transcription.text


# Limite de caractères conservés d'un PDF importé.
LIMITE_CARACTERES_PDF = 12000


def extraire_texte_pdf(pdf_bytes: bytes) -> tuple[str, bool]:
    """
    Extrait le texte d'un PDF. Renvoie (texte, a_ete_tronque).
    Le texte est limité pour éviter de transmettre un document trop volumineux
    au modèle à chaque question.
    """
    if not pdf_bytes:
        raise ValueError("Le fichier PDF est vide.")

    from pypdf import PdfReader

    lecteur = PdfReader(io.BytesIO(pdf_bytes))
    morceaux = []
    longueur_actuelle = 0
    a_ete_tronque = False

    for page in lecteur.pages:
        texte_page = page.extract_text() or ""
        morceaux.append(texte_page)
        longueur_actuelle += len(texte_page)

        if longueur_actuelle >= LIMITE_CARACTERES_PDF:
            a_ete_tronque = len(lecteur.pages) > len(morceaux)
            break

    texte_complet = "\n".join(morceaux).strip()

    if len(texte_complet) > LIMITE_CARACTERES_PDF:
        a_ete_tronque = True

    return texte_complet[:LIMITE_CARACTERES_PDF], a_ete_tronque
