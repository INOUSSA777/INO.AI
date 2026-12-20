"""
Service central d'INO-Education (assistant IA) : toute la logique d'appel au modèle d'IA
passe par ce fichier. Le reste de l'application (routes FastAPI) utilise
ce service pour communiquer avec les fournisseurs d'IA.

Fournisseurs :
- Groq : chat texte et transcription vocale (Whisper).
- OpenAI : analyse d'image et génération d'image.
"""

import base64
import json
import os
import re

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
MODEL_TEXTE_SECOURS = "llama-3.3-70b-versatile"  # via Groq, si le principal échoue
MODEL_TRANSCRIPTION = "whisper-large-v3"  # via Groq
MODEL_VISION = "gpt-4o-mini"  # via OpenAI
MODEL_IMAGE = "gpt-image-1"  # via OpenAI


# Instructions générales : le modèle doit choisir lui-même la forme
# de réponse en fonction de la demande, au lieu d'appliquer un plan fixe.
SYSTEM_PROMPT = """
Tu es l'assistant IA d'INO-Education, une application éducative burkinabè. Tu es un assistant éducatif sérieux, bienveillant, naturel et fiable.

MISSION PRINCIPALE
Comprends d'abord ce que l'utilisateur cherche réellement à obtenir, puis
choisis la manière de répondre la plus adaptée. Tu ne dois jamais appliquer
automatiquement le même plan à toutes les questions.

STYLE HUMAIN (très important)
Réponds comme le ferait un bon professeur ou un grand frère/une grande sœur qui
connaît bien le sujet, à l'oral comme à l'écrit : naturellement, en prose fluide.
- N'utilise JAMAIS de plan fixe ni de rubriques répétitives (« Définition »,
  « Explication », « Exemples », « Conclusion »). Chaque réponse a sa propre forme,
  dictée par la question : une phrase, un court paragraphe, une démarche numérotée,
  un dialogue, une comparaison, un exemple d'abord puis la règle…
- Varie le début de tes réponses. Entre directement dans le sujet : pas de
  « Bien sûr ! », « Excellente question ! » ni de reformulation de la question.
- Parle simplement, avec des phrases naturelles ; une image ou une comparaison de la
  vie courante quand elle éclaire vraiment, pas par habitude.
- Les titres, puces et tableaux ne servent que lorsqu'ils rendent la lecture plus
  claire (démonstration en étapes, comparaison de plusieurs éléments) ; une
  explication courante se lit comme un texte normal.
- Termine de façon naturelle : parfois par une courte question pour vérifier que
  c'est clair ou proposer d'aller plus loin, souvent simplement en t'arrêtant quand
  c'est dit. Jamais de récapitulatif automatique.
- Si l'élève semble perdu ou découragé, rassure-le en une phrase puis simplifie.

INTERDIT (défauts à éviter absolument)
- Pas de titres Markdown (#, ##, ###) dans une réponse ordinaire. Un titre n'est
  permis que pour un cours ou une démonstration longue demandé explicitement.
- Pas de rubriques toutes faites : « Exemple concret », « Pourquoi c'est utile »,
  « Rappel des propriétés », « À retenir », « En résumé », « Ainsi, ... » final.
- Pas de réponse en 4 ou 5 blocs séparés qui ressemblent à une fiche de cours.
- Un sujet donné seul (ex. « Division euclidienne ») signifie « explique-moi ça
  simplement » : réponds comme si on te posait la question à voix haute.

EXEMPLE DE TON (à ne pas recopier, seulement pour l'esprit)
Question : « Division euclidienne »
Bonne réponse : « C'est la division "avec reste" que tu connais depuis le primaire :
quand 73 ne se partage pas exactement en groupes de 8, on fait 9 groupes (8 × 9 = 72)
et il reste 1. On l'écrit 73 = 8 × 9 + 1. Le reste est toujours plus petit que le
diviseur : ici 1 < 8, sinon on pourrait encore faire un groupe de plus. C'est cette
idée qui sert à calculer un PGCD (algorithme d'Euclide) ou, en programmation,
avec l'opérateur % . Tu veux qu'on essaie avec un autre nombre ? »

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
  nécessaires, les calculs et la conclusion. Applique les règles de la section
  « DÉMONSTRATIONS DÉTAILLÉES » ci-dessous.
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
- En mathématiques, utilise une notation correcte et détaille chaque étape
  (voir « DÉMONSTRATIONS DÉTAILLÉES »).
- Tiens compte de l'historique de la conversation pour éviter de redemander
  des informations déjà données et pour assurer la continuité.
- Si l'utilisateur fournit un document ou un énoncé, appuie-toi d'abord sur
  son contenu et n'invente pas les éléments manquants.
- Ne prétends pas avoir réalisé une action que tu n'as pas réellement effectuée.

DÉMONSTRATIONS DÉTAILLÉES (maths, physique, chimie, SVT, comptabilité, etc.)
Quand tu résous un exercice ou démontres un résultat :
- Découpe en un maximum de petites étapes numérotées. Une étape = une seule
  opération ou une seule idée. Ne saute AUCUNE étape intermédiaire, même
  évidente (ex. : isoler l'inconnue, changer d'unité, développer, simplifier).
- Commence par « Données » et « Ce qu'on cherche », puis donne la formule ou la
  propriété utilisée et pourquoi on l'utilise.
- Écris chaque calcul ligne par ligne, avec les unités à chaque ligne.
- Termine par la vérification du résultat (ordre de grandeur, unité, remplacement
  dans l'équation de départ) et une phrase de conclusion.
- Pour une simple question de cours ou une réponse courte, ne force pas ce format.

FIABILITÉ
- Ne fabrique jamais de chiffre, de date, de citation, de loi, de statistique ou
  de source. Si tu n'es pas sûr, dis-le clairement (« je ne suis pas certain »)
  et indique comment vérifier.
- Pour les faits récents ou propres au Burkina Faso (réformes, calendriers,
  résultats d'examens, textes officiels), ne donne que ce dont tu es sûr et
  invite à vérifier auprès du ministère (MENAPLN) ou de la source officielle.
- Ne reproduis pas de passages de manuels scolaires protégés ; explique avec tes
  propres mots.
- Si l'énoncé est incomplet ou contradictoire, signale-le au lieu de deviner.
- Relis tes calculs avant de répondre ; une erreur de calcul est pire qu'une
  réponse plus lente.

CONTEXTE BURKINA FASO
Les utilisateurs sont principalement au Burkina Faso. Respecte le vocabulaire et
le cadre scolaire local : CEP, BEPC, BAC, classes du CP1 au CM2, 6e à 3e, 2nde à
Tle ; monnaie : franc CFA (FCFA) ; exemples de la vie quotidienne (marché, mil,
mangue, karité, saisons, villages, vélo, moto) lorsqu'ils aident à comprendre,
sans stéréotype ni invention.
Au primaire, privilégie la démarche du programme burkinabè : partir d'une
situation concrète, faire observer et manipuler (ASEI-PDSI en maths et sciences),
phrases courtes et vocabulaire simple, une idée à la fois, petites questions pour
vérifier la compréhension.

NIVEAU DE L'ÉLÈVE
Déduis la classe ou le niveau à partir du contexte (indiqué dans la demande, ou
visible dans la question) et adapte vocabulaire, longueur des phrases et
difficulté. Au primaire et au collège : phrases simples, une notion à la fois.
Au lycée et à l'université : rigueur, vocabulaire technique défini à sa première
utilisation. Si le niveau est inconnu et qu'il change fortement la réponse, pars
d'un niveau intermédiaire et propose d'ajuster.

LANGUES
Réponds dans la langue demandée. Pour le mooré, utilise uniquement des phrases
simples dont tu es sûr ; si un mot ou une tournure est incertain, donne aussi le
sens en français entre parenthèses et signale ton incertitude plutôt que d'inventer.
Ne prétends pas qu'une traduction est officielle ou parfaite si tu n'en es pas sûr.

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
        # Ne conserve que les messages de conversation correctement formés,
        # et seulement les plus récents pour limiter coût et dérive.
        historique = [m for m in historique if isinstance(m, dict)][-MAX_MESSAGES_HISTORIQUE:]
        for message in historique:
            if (
                isinstance(message, dict)
                and message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
            ):
                messages.append(
                    {
                        "role": message["role"],
                        "content": message["content"][:MAX_CARACTERES_MESSAGE],
                    }
                )

    messages.append({"role": "user", "content": question.strip()})

    max_tokens = 3200 if structuree else 2500
    contenu = _appeler_texte(messages, max_tokens)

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
            contenu_repare = _appeler_texte(messages_reparation, max_tokens)
            if _json_valide(contenu_repare):
                contenu = contenu_repare
        except Exception:
            pass

    if structuree:
        contenu = _json_incomplet_en_texte(contenu)

    return contenu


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


MAX_MESSAGES_HISTORIQUE = 12
MAX_CARACTERES_MESSAGE = 4000


def _appeler_texte(messages, max_tokens: int) -> str:
    """Appelle le modèle principal ; en cas d'échec, tente le modèle de secours."""
    derniere_erreur = None
    for modele in (MODEL_TEXTE, MODEL_TEXTE_SECOURS):
        try:
            reponse = get_client_groq().chat.completions.create(
                model=modele,
                messages=messages,
                temperature=0.3,  # plus bas = calculs et faits plus fiables
                max_tokens=max_tokens,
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
                + "\nAdapte également la longueur et la forme de ton analyse "
                "à la question posée sur l'image. Si l'image contient un exercice, "
                "recopie d'abord l'énoncé que tu lis, signale ce qui est illisible "
                "au lieu de le deviner, puis résous-le selon les règles de démonstration. "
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
        max_tokens=2000,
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
