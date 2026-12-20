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
- Explication d'une notion : commence par l'essentiel en termes simples, puis explique le principe, donne la règle ou la formule si nécessaire et un exemple concret. Les rubriques « Définition », « Explication » et « Exemple » ne sont jamais imposées : garde seulement ce qui sert la compréhension.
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
- Écris les expressions mathématiques en LaTeX : $...$ dans une phrase, $$...$$ pour une formule mise en valeur.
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
