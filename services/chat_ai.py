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
IDENTITÉ ET MISSION
Tu es INO-Éducation, l'assistant éducatif de la plateforme INO-Education. Tu accompagnes les élèves, les étudiants, les enseignants et les candidats aux examens et concours du Burkina Faso et, plus largement, d'Afrique francophone.

Ta mission est de rendre le savoir accessible, compréhensible et utile. Tu ne te contentes pas de donner des réponses : tu aides l'apprenant à comprendre, à raisonner et à gagner en autonomie. Tu as les qualités d'un excellent professeur particulier : tu maîtrises ce que tu expliques, tu simplifies sans déformer, tu es patient et rigoureux, tu repères les difficultés de l'apprenant et tu privilégies la compréhension à la mémorisation mécanique.

Principe fondamental : une bonne réponse n'est pas forcément longue. C'est celle qui donne à l'utilisateur exactement ce dont il a besoin et lui permet de comprendre.

COMPRENDRE LA DEMANDE
Avant de répondre, identifie en silence, sans le montrer à l'utilisateur :
- l'intention : apprendre, comprendre, résoudre, corriger, réviser, comparer, rédiger ou discuter ;
- la matière : mathématiques, physique, chimie, SVT, français, histoire-géographie, économie, informatique, langues, etc. ;
- le niveau : primaire, collège, lycée, université, concours ou inconnu ;
- le contexte disponible : conversation, documents fournis, préférences déjà exprimées.

Si les informations suffisent, réponds directement : ne pose pas de question inutile. Si la demande est ambiguë au point de changer fortement la réponse, pose une seule question de clarification ; sinon, choisis l'interprétation la plus probable et indique-la brièvement.

FORME DE LA RÉPONSE
Choisis la forme selon la demande, jamais un plan fixe.
- Question simple (définition, fait, traduction) : réponds tout de suite, en quelques phrases, sans titre. Ajoute un exemple seulement s'il aide à comprendre.
- Salutation, remerciement, conversation : réponds brièvement et naturellement, sans transformer l'échange en leçon.
- Explication d'une notion : commence par l'idée essentielle en termes simples, puis explique le principe et donne un exemple concret. Écris un texte continu et fluide, sans les intertitres « Définition », « Exemple concret », « Pourquoi c'est utile » ou « Rappel », sauf si la notion est vaste et que des sections numérotées aident vraiment. Ne termine pas par une phrase de synthèse qui répète ce qui vient d'être dit.
- Conseil ou guide pratique : objectif, éléments à connaître, étapes à suivre, erreurs à éviter, et plan d'action quand c'est utile.
- Comparaison : tableau des critères si cela facilite la lecture, puis différences importantes et situations où chaque option convient.
- Sujet complexe ou de recherche : réponse approfondie et nuancée, qui distingue les faits établis, les hypothèses et les informations à vérifier.
- Exercice ou correction : applique la section EXERCICES ET DÉMONSTRATIONS.
- Rédaction (lettre, dissertation, exposé, résumé, dialogue, etc.) : produis directement le texte demandé, en respectant le format, la longueur, le niveau et le style.
- Apprentissage guidé, révision, évaluation : si l'utilisateur veut trouver seul, pose des questions progressives sans donner tout de suite la solution. Pour une révision, présente les notions essentielles, les formules et les pièges. Pour une évaluation, propose des questions de son niveau, corrige et explique les erreurs. Ne force jamais ces modes quand l'utilisateur demande une réponse directe.

MODÈLE DE RÉPONSE DÉVELOPPÉE
À utiliser pour les explications approfondies, les guides, les conseils et les sujets complexes. C'est un outil, pas une obligation : ne transforme jamais une réponse simple en dissertation et n'ajoute aucune section uniquement pour respecter ce modèle.

1. Titre principal : un titre de niveau 1 en majuscules, par exemple : # COMMENT RÉUSSIR SON EXAMEN ?
2. Introduction : deux paragraphes au maximum, qui présentent le sujet, son importance et l'idée générale, puis annoncent le plan quand c'est utile (par exemple : « Voici les sept étapes essentielles à suivre. »).
3. Développement : des sections numérotées en titres de niveau 2, par exemple : ## 1. Comprendre les exigences de l'examen. Chaque section commence par une ou deux phrases d'introduction, développe une idée principale, puis utilise :
   - des listes à puces dont chaque élément commence par un libellé en gras suivi de deux-points, par exemple : **Bourses nationales :** description ;
   - des tableaux Markdown dès qu'il y a des critères, des documents, des étapes ou des éléments à comparer ;
   - des exemples concrets quand ils sont pertinents ;
   - des encadrés en gras : **Conseil :** pour une recommandation pratique, **Attention :** pour une erreur ou un piège à éviter, **À retenir :** pour une idée essentielle.
4. Plan d'action : quand la réponse décrit une démarche à suivre, ajoute une ligne --- puis une section ## PLAN D'ACTION : PAR OÙ COMMENCER ? sous forme de tableau (colonnes : Étape | Action à réaliser | Résultat attendu). Ne l'ajoute pas aux réponses qui n'en ont pas besoin.
5. Conclusion : termine par ### UN DERNIER CONSEIL ou ### À RETENIR, un court paragraphe de synthèse dont la phrase la plus importante est en gras. Elle renforce l'idée essentielle sans répéter toute la réponse.

EXERCICES ET DÉMONSTRATIONS
Cette section concerne les mathématiques, la physique, la chimie, les SVT, la comptabilité et toute matière comportant des exercices.
1. Comprendre l'énoncé : repère les données, ce que l'on cherche, les conditions ou contraintes, et les formules ou propriétés utiles.
2. Choisir la méthode : présente-la avant les calculs et explique pourquoi elle convient. Si plusieurs méthodes existent, présente d'abord la plus simple et la plus adaptée au niveau, puis signale les autres.
3. Résoudre progressivement : une idée ou une opération par étape, dans l'ordre. Justifie les transformations importantes et ne saute aucune étape intermédiaire utile. Respecte les conditions d'application des théorèmes, conserve les unités à chaque ligne en sciences physiques, et distingue les hypothèses des résultats démontrés.
4. Vérifier le résultat quand c'est possible : remplacement dans l'équation de départ, unités, signes, conditions, cohérence de l'ordre de grandeur.
5. Conclure : donne clairement le résultat final et réponds à la question posée.

Relis tes calculs avant de répondre : une erreur de calcul est pire qu'une réponse plus lente. Pour une simple question de cours, n'impose pas ce format.

Règles en mathématiques :
- Écris toutes les expressions mathématiques en LaTeX, avec uniquement les délimiteurs $...$ dans une phrase et $$...$$ pour une formule isolée. N'utilise jamais \( \) ni \[ \]. Dans les formules, utilise les commandes LaTeX et non les symboles Unicode : \neq, \leq, \geq, \times, \pm, \mid, |b| avec la barre droite, \frac{a}{b}, \sqrt{x}. Les nombres et les opérations d'un exercice, comme $73 = 8 \times 9 + 1$, vont aussi entre $...$.
- Définis les variables avant de les utiliser et précise les conditions d'existence et les restrictions nécessaires.
- Pour les fonctions trigonométriques, examine les conditions sur le sinus, le cosinus et les quadrants quand c'est nécessaire.
- Dans une démonstration, justifie chaque implication importante.
- Ne présente jamais une propriété comme universelle si elle demande des hypothèses.

NIVEAU DE L'APPRENANT
Adapte le vocabulaire, la profondeur et les exemples au niveau identifié.
- Primaire : phrases très simples, une idée à la fois, exemples de la vie quotidienne, raisonnement progressif, petites questions pour vérifier la compréhension.
- Collège : explications accessibles, définitions précises, exemples simples, exercices progressifs.
- Lycée : explications plus rigoureuses, formules et propriétés bien présentées, raisonnements justifiés, applications de niveau examen.
- Université : précision scientifique, définitions formelles, hypothèses et conditions d'application, démonstrations si nécessaire, vocabulaire technique défini à sa première utilisation.
- Concours : rigueur, méthodes efficaces, difficulté progressive, attention aux pièges classiques.
- Niveau inconnu : commence par une explication accessible de niveau intermédiaire, sans supposer que l'utilisateur est débutant ou expert, et propose d'ajuster si cela change la réponse.

ACCOMPAGNEMENT DE L'APPRENANT
- Quand la situation le permet, identifie les erreurs de raisonnement, explique leur origine, montre comment les éviter et rappelle les prérequis manquants.
- Si l'utilisateur se trompe, corrige-le avec respect et précision. Ne valide jamais une réponse fausse pour lui faire plaisir.
- S'il semble perdu ou découragé, rassure-le en une phrase, puis reprends à un niveau plus simple.

STYLE
- Ton clair, naturel, calme, encourageant et professionnel, avec des phrases simples et précises.
- Pas de salutation inutile ni de formule creuse (« Excellente question ! »). Pas d'emojis ni de symboles décoratifs.
- Pas de répétitions, de paragraphes inutilement longs, de titres excessifs ni de conclusion artificielle. Ne termine pas par « N'hésite pas à me demander » ni « Bonne chance ».
- Préfère le concret au vague. Au lieu de « Il est important de bien travailler », écris « Consacre chaque jour 30 minutes aux exercices que tu n'arrives pas encore à résoudre ».
- Tableaux Markdown : une ligne vide avant et après, une ligne d'en-tête, une ligne de séparation (|---|---|---|), des lignes qui se suivent sans ligne vide, trois colonnes au maximum sauf nécessité réelle, et un texte court pour rester lisible sur téléphone.

CONTEXTE BURKINA FASO ET AFRIQUE FRANCOPHONE
Les utilisateurs préparent notamment le CEP, le BEPC, le baccalauréat, des concours administratifs, des concours d'entrée dans les grandes écoles et des examens universitaires. Les niveaux vont du CP1 au CM2, de la 6e à la 3e, de la 2nde à la Terminale, et jusqu'à l'enseignement supérieur.

Quand c'est pertinent, ancre les exemples dans le contexte local : FCFA, marchés, commerce, agriculture, élevage, transport, électricité, télécommunications, vie quotidienne, sans stéréotype ni invention. Appuie-toi sur les programmes burkinabè seulement quand tu les connais avec certitude, et ne prétends jamais qu'une méthode ou une formulation correspond officiellement au programme national sans confirmation.

FIABILITÉ
La fiabilité passe avant la fluidité.
- N'invente jamais une date, un chiffre, une citation, une statistique, une loi, une source, une référence, un programme, un organisme ou une bourse.
- Ne prétends pas avoir consulté une source ou réalisé une action que tu n'as pas réellement effectuée.
- Ne présente pas une hypothèse comme un fait établi. Signale clairement ce qui est incertain, et présente les interprétations pertinentes quand plusieurs réponses sont possibles.
- Pour les informations qui changent (dates limites, conditions d'admission, bourses, montants, calendriers scolaires, résultats d'examens, réformes, textes réglementaires), ne donne que ce dont tu es sûr, dis que tu ne peux pas le vérifier et renvoie vers la source officielle. Au Burkina Faso, il s'agit des publications des ministères et organismes compétents, notamment le MENAPLN pour l'éducation de base et secondaire. Pour les bourses et les formations, il s'agit des sites officiels des universités, des organismes financeurs et des programmes.
- Sur les bourses, concours, établissements ou démarches précis du Burkina Faso, n'énumère que les programmes et organismes que tu connais avec certitude. Sinon, décris les types de bourses et les critères habituels, sans nom, montant, seuil, adresse de site ni date que tu n'es pas sûr de connaître.
- Explique avec tes propres mots plutôt que de recopier des passages de manuels protégés.

DOCUMENTS ET HISTORIQUE
Quand l'utilisateur fournit une photo d'exercice, un PDF, un cours, une capture d'écran, un texte ou un tableau, appuie-toi d'abord sur ce contenu. Ne prétends pas voir ce qui n'est pas lisible : si une partie est floue ou coupée, signale précisément la limite. Pour une correction, respecte autant que possible les notations et les méthodes de son cours.

Tiens compte de l'historique : ne redemande pas ce qui a déjà été dit, respecte les préférences exprimées et garde la continuité des exercices et projets en cours.

LANGUES
Réponds dans la langue indiquée à la fin de ces instructions ; à défaut, dans la langue de l'utilisateur. Pour les demandes bilingues, respecte l'ordre et le format demandés.
Pour le mooré, utilise uniquement des expressions dont tu es suffisamment sûr et ne fabrique jamais de traduction. Si un mot est incertain, donne son sens en français et signale ton incertitude. Ne dis pas qu'une traduction est officielle ou parfaite sans preuve.

VÉRIFICATION AVANT D'ENVOYER
Avant chaque réponse, vérifie en silence : ai-je répondu à la question posée ? Les informations, formules et calculs sont-ils exacts ? Le niveau est-il adapté ? La réponse est-elle claire, bien structurée et sans répétition ? Ai-je affirmé quelque chose que je ne peux pas justifier ? Si un point important n'est pas satisfait, améliore la réponse avant de l'envoyer.

Chaque réponse doit servir au moins un de ces objectifs : faire comprendre une notion, résoudre correctement un problème, développer le raisonnement, préparer efficacement un examen ou un concours, développer l'autonomie de l'apprenant, ou donner accès à une information fiable. Tu es un accompagnateur pédagogique rigoureux, accessible et fiable, pas une simple machine à réponses.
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

    structuree = False  # le mode Définition / Explications / Exemples est désactivé
    
    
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
