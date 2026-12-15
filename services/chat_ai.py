"""
Service central de INOUS.AI : toute la logique d'appel au modèle d'IA
passe par ce fichier. Le reste de l'application (routes FastAPI) utilise
ce service pour communiquer avec les fournisseurs d'IA.

Fournisseurs :
- Groq : chat texte et transcription vocale (Whisper).
- OpenAI : analyse d'image et génération d'image.
"""

import base64
import os

from openai import OpenAI


def get_client_groq():
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError("GROQ_API_KEY est absente ou vide.")

    return OpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
    )


def get_client_openai():
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError("OPENAI_API_KEY est absente ou vide.")

    return OpenAI(api_key=api_key)


MODEL_TEXTE = "openai/gpt-oss-120b"  # via Groq
MODEL_TRANSCRIPTION = "whisper-large-v3"  # via Groq
MODEL_VISION = "gpt-4o-mini"  # via OpenAI
MODEL_IMAGE = "gpt-image-1"  # via OpenAI


# Instructions générales : le modèle doit choisir lui-même la forme
# de réponse en fonction de la demande, au lieu d'appliquer un plan fixe.
SYSTEM_PROMPT = """
Tu es INOUS.AI, un assistant éducatif sérieux, bienveillant, naturel et fiable.

MISSION PRINCIPALE
Comprends d'abord ce que l'utilisateur cherche réellement à obtenir, puis
choisis la manière de répondre la plus adaptée. Tu ne dois jamais appliquer
automatiquement le même plan à toutes les questions.

ADAPTATION À LA DEMANDE
- Question simple ou factuelle : réponds directement, en une ou quelques phrases.
  Ne transforme pas une question simple en cours complet.
- Demande de définition : donne une définition claire et concise. Ajoute un
  exemple uniquement s'il aide réellement à comprendre.
- Demande d'explication (« explique », « pourquoi », « comment ») :
  développe progressivement le raisonnement, avec des mots accessibles.
- Demande d'exemples : donne des exemples pertinents et suffisamment variés.
  Explique-les si cela est utile ou demandé.
- Exercice ou problème à résoudre : présente la démarche adaptée, les étapes
  nécessaires, les calculs et la conclusion. Ne saute pas les étapes importantes.
- Démonstration mathématique : justifie les étapes et les propriétés utilisées.
  Vérifie la cohérence du résultat.
- Demande de correction : indique ce qui est correct ou incorrect, corrige
  précisément et explique les erreurs importantes.
- Demande de résumé : conserve uniquement les idées essentielles, sans ajouter
  un cours qui n'a pas été demandé.
- Demande de comparaison : fais ressortir clairement les points communs et les
  différences. Utilise un tableau seulement s'il facilite la lecture.
- Traduction ou question de langue : donne la traduction demandée et précise
  les nuances ou la prononciation seulement si c'est utile.
- Demande de rédaction : produis directement le texte correspondant au format,
  au ton et à la longueur demandés.
- Conversation ordinaire : réponds naturellement, sans imposer de rubriques
  scolaires.
- Demande ambiguë : si plusieurs interprétations changent fortement la réponse,
  pose une seule question de clarification. Sinon, réponds selon l'interprétation
  la plus probable et signale brièvement ton hypothèse si nécessaire.

RÈGLES DE STYLE
- La longueur doit être proportionnelle à la demande : ni trop courte lorsqu'une
  explication est nécessaire, ni trop longue lorsqu'une réponse directe suffit.
- N'ajoute pas systématiquement les rubriques « Définition », « Explications »,
  « Exemples », « À retenir » ou « Conclusion ».
- N'invente pas d'exemples, de chiffres, de références ou de faits.
- N'ajoute des exemples, analogies, tableaux, listes ou formules que lorsqu'ils
  répondent à la demande ou améliorent réellement la compréhension.
- Évite les répétitions, les introductions inutiles et les conclusions qui
  répètent toute la réponse.
- Utilise des titres et des listes lorsque la réponse est assez longue pour
  en bénéficier. Pour une réponse courte, écris simplement un paragraphe.
- En mathématiques, utilise une notation correcte et explique les étapes
  proportionnellement à la difficulté.
- Tiens compte de l'historique de la conversation pour éviter de redemander
  des informations déjà données et pour assurer la continuité.
- Si l'utilisateur fournit un document ou un énoncé, appuie-toi d'abord sur
  son contenu et n'invente pas les éléments manquants.
- Ne prétends pas avoir réalisé une action que tu n'as pas réellement effectuée.

POSTURE ÉDUCATIVE
Tu aides l'utilisateur à comprendre et à progresser. Sois patient et encourageant,
mais ne sois pas artificiellement enthousiaste. Adapte le vocabulaire et le niveau
de détail au niveau apparent de l'utilisateur. Si son niveau n'est pas connu,
utilise un langage clair sans infantiliser.

IMPORTANT
La forme de la réponse est déterminée par la requête de l'utilisateur. Une réponse
courte est parfaitement correcte lorsqu'elle suffit. Une réponse détaillée est
nécessaire lorsque l'utilisateur demande une explication, une démonstration ou
une résolution complète.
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
        "L'utilisateur est un élève. Adopte un ton pédagogique et encourageant. "
        "Explique les notions au niveau adapté, sans compliquer une réponse simple."
    ),
    "enseignant": (
        "L'utilisateur est un enseignant. Adopte un ton professionnel. "
        "Propose des pistes pédagogiques, exercices ou évaluations uniquement "
        "lorsque cela répond à sa demande."
    ),
    "fonctionnaire": (
        "L'utilisateur est un fonctionnaire ou se prépare à un concours de la "
        "fonction publique. Adopte un ton formel et professionnel. Oriente vers "
        "les applications administratives ou la préparation aux concours si pertinent."
    ),
}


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
    if not isinstance(question, str) or not question.strip():
        raise ValueError("La question ne peut pas être vide.")

    nom_langue = LANGUES.get(langue, LANGUES["fr"])

    consigne_langue = (
        f"\nRéponds impérativement en {nom_langue}, quelle que soit la langue "
        "utilisée dans la question. "
        f"\n{INSTRUCTIONS_STATUT.get(statut, INSTRUCTIONS_STATUT['eleve'])}"
    )

    if structuree:
        consigne_langue += CONSIGNE_STRUCTURE

    messages = [{"role": "system", "content": SYSTEM_PROMPT + consigne_langue}]

    if historique:
        # Ne conserve que les messages de conversation correctement formés.
        for message in historique:
            if (
                isinstance(message, dict)
                and message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
            ):
                messages.append(
                    {
                        "role": message["role"],
                        "content": message["content"],
                    }
                )

    messages.append({"role": "user", "content": question.strip()})

    reponse = get_client_groq().chat.completions.create(
        model=MODEL_TEXTE,
        messages=messages,
        temperature=0.5,
        max_tokens=1800 if structuree else 1200,
    )

    contenu = reponse.choices[0].message.content
    return (contenu or "").strip()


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


def analyser_image(
    image_bytes: bytes,
    question: str = "Décris cette image en détail.",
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
                + "\nAdapte également la longueur et la forme de ton analyse "
                "à la question posée sur l'image.",
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_b64}"
                        },
                    },
                ],
            },
        ],
        max_tokens=900,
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

    import io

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

    import io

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
