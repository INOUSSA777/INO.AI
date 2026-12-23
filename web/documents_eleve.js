/* =============================================================
   INO-Education — Cours et documents de la classe (panneau élève)
   À charger APRÈS script.js. Affiche les documents déposés par
   l'administrateur (page /documents.html) pour la classe choisie.
   ============================================================= */
(function () {
  "use strict";

  const LIBELLES = { cours: "Cours", exercice: "Exercices", correction: "Corrections", annale: "Annales", fiche: "Fiches", autre: "Autres" };
  const LIBELLES_UN = { cours: "Cours", exercice: "Exercice", correction: "Correction", annale: "Annale", fiche: "Fiche", autre: "Autre" };
  const ICONES = { cours: "📘", exercice: "📝", correction: "✅", annale: "🎓", fiche: "📇", autre: "📄" };
  const ORDRE_TYPES = ["cours", "exercice", "correction", "annale", "fiche", "autre"];

  let docsClasse = [];
  let filtreType = "";
  let estAdmin = false;
  let classeAffichee = "";

  function norm(s) {
    return String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function taille(n) {
    if (!n) return "";
    if (n < 1048576) return Math.max(1, Math.round(n / 1024)) + " Ko";
    return (n / 1048576).toFixed(1).replace(".", ",") + " Mo";
  }

  // Un document correspond à la classe de l'élève s'il porte exactement ce nom
  // (ex : "Terminale D"), ou s'il est déposé pour le niveau entier ("Terminale")
  // avec la série vide (= toutes) ou égale à la série de l'élève.
  function correspond(d, classe) {
    if (!classe) return false;
    if (d.classe === classe) return true;
    const m = /^(Seconde|Première|Terminale) ([A-H])$/.exec(classe);
    return !!m && d.classe === m[1] && (!d.serie || d.serie === m[2]);
  }

  // Tolérant : "maths" retrouve "Mathématiques", "physique" retrouve "Physique-Chimie"
  function memeMatiere(matiereDoc, saisie) {
    const a = norm(matiereDoc), b = norm(saisie);
    if (!b) return true;
    if (a.includes(b) || b.includes(a)) return true;
    return a.length >= 4 && b.length >= 4 && a.slice(0, 4) === b.slice(0, 4);
  }

  function ajouterStyle() {
    if (document.getElementById("style-documents-eleve")) return;
    const s = document.createElement("style");
    s.id = "style-documents-eleve";
    s.textContent =
      "#panneau-documents .doc-filtres{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}" +
      "#panneau-documents .doc-puce{border:1px solid currentColor;background:transparent;color:inherit;border-radius:99px;padding:4px 11px;font:inherit;font-size:13px;cursor:pointer;opacity:.7}" +
      "#panneau-documents .doc-puce.actif{opacity:1;font-weight:700}" +
      "#panneau-documents .doc-groupe{margin:16px 0 4px;font-weight:700}" +
      "#panneau-documents .doc-chapitre{margin:10px 0 4px;font-size:.85em;opacity:.7;text-transform:uppercase;letter-spacing:.03em}" +
      "#panneau-documents .doc-admin{margin-top:14px;font-size:.9em}";
    document.head.appendChild(s);
  }

  function creerPanneau() {
    let p = document.getElementById("panneau-documents");
    if (p) return p;
    const parent = document.getElementById("ressources-manuelles");
    if (!parent) return null;
    ajouterStyle();
    p = document.createElement("div");
    p.id = "panneau-documents";
    p.hidden = true;
    parent.appendChild(p);
    p.addEventListener("click", (ev) => {
      const puce = ev.target.closest("[data-type-doc]");
      if (puce) { filtreType = puce.dataset.typeDoc; dessiner(); return; }
      const lien = ev.target.closest("[data-ouvrir-doc]");
      if (lien) { ev.preventDefault(); ouvrir(lien.dataset.ouvrirDoc); }
    });
    return p;
  }

  function lienAdmin() {
    return estAdmin ? '<p class="doc-admin"><a href="/documents.html" target="_blank" rel="noopener">➕ Ajouter ou gérer les documents</a></p>' : "";
  }

  function dessiner() {
    const p = document.getElementById("panneau-documents");
    if (!p) return;
    const matiere = norm(typeof classeEtMatiereRessource === "function" ? classeEtMatiereRessource().matiere : "");
    const liste = docsClasse.filter((d) => !matiere || memeMatiere(d.matiere, matiere));
    if (!liste.length) {
      p.innerHTML = '<p class="chargement-guide">Aucun document pour ' + esc(classeAffichee) + (matiere ? " dans cette matière" : "") + " pour l'instant.</p>" + lienAdmin();
      return;
    }
    const presents = ORDRE_TYPES.filter((t) => liste.some((d) => d.type === t));
    if (filtreType && !presents.includes(filtreType)) filtreType = "";
    const gardes = liste.filter((d) => !filtreType || d.type === filtreType);

    const puce = (valeur, texte) =>
      '<button type="button" class="doc-puce' + (filtreType === valeur ? " actif" : "") + '" data-type-doc="' + valeur + '">' + esc(texte) + "</button>";
    let html = '<div class="doc-filtres">' + puce("", "Tous") + presents.map((t) => puce(t, LIBELLES[t])).join("") + "</div>";

    const matieres = new Map();
    for (const d of gardes) {
      if (!matieres.has(d.matiere)) matieres.set(d.matiere, new Map());
      const chapitres = matieres.get(d.matiere);
      const ch = d.chapitre || "Sans chapitre";
      if (!chapitres.has(ch)) chapitres.set(ch, []);
      chapitres.get(ch).push(d);
    }
    const plusieurs = matieres.size > 1;
    const listeMatieres = [...matieres.entries()].sort((a, b) => a[0].localeCompare(b[0], "fr"));
    for (const [nomMatiere, chapitres] of listeMatieres) {
      if (plusieurs) html += '<div class="doc-groupe">' + esc(nomMatiere) + "</div>";
      const listeChapitres = [...chapitres.entries()].sort((a, b) => a[0].localeCompare(b[0], "fr", { numeric: true }));
      for (const [nomChapitre, items] of listeChapitres) {
        items.sort((a, b) => (ORDRE_TYPES.indexOf(a.type) - ORDRE_TYPES.indexOf(b.type)) || a.titre.localeCompare(b.titre, "fr", { numeric: true }));
        html += '<div class="doc-chapitre">' + esc(nomChapitre) + "</div>";
        for (const d of items) {
          const meta = [LIBELLES_UN[d.type] || d.type, d.serie ? "Série " + d.serie : "", [d.examen, d.annee].filter(Boolean).join(" "), taille(d.taille)].filter(Boolean).join(" · ");
          html += '<div class="carte-ressource"><div><div class="carte-ressource-titre">' + (ICONES[d.type] || "📄") + " " + esc(d.titre) +
            '</div><div class="carte-ressource-meta">' + esc(meta) + '</div></div><a href="#" data-ouvrir-doc="' + esc(d.id) + '">Ouvrir ▶</a></div>';
        }
      }
    }
    p.innerHTML = html + lienAdmin();
  }

  async function ouvrir(id) {
    const fenetre = window.open("", "_blank");
    try {
      const res = await fetchAuthentifie("/api/documents/" + encodeURIComponent(id) + "/lien");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Erreur");
      if (fenetre) fenetre.location = data.url; else window.location.href = data.url;
    } catch (e) {
      if (fenetre) fenetre.close();
      alert("Impossible d'ouvrir le document : " + (e.message || "erreur"));
    }
  }

  window.chargerDocumentsClasse = async function () {
    const p = creerPanneau();
    if (!p) return;
    const base = typeof classeEtMatiereRessource === "function" ? classeEtMatiereRessource() : { classe: "" };
    classeAffichee = base.classe;
    filtreType = "";
    p.innerHTML = '<p class="chargement-guide">Chargement…</p>';
    try {
      const res = await fetchAuthentifie("/api/documents");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Erreur");
      docsClasse = Array.isArray(data) ? data.filter((d) => correspond(d, classeAffichee)) : [];
    } catch (e) {
      p.innerHTML = '<p class="chargement-guide">Impossible de charger les documents. Connecte-toi, puis réessaie.</p>';
      return;
    }
    try {
      const r = await fetchAuthentifie("/api/documents/droits");
      estAdmin = (await r.json()).admin === true;
    } catch (e) {
      estAdmin = false;
    }
    dessiner();
  };

  function demarrer() {
    creerPanneau();
    const champ = document.getElementById("ressource-matiere");
    if (champ) {
      champ.addEventListener("change", () => {
        const p = document.getElementById("panneau-documents");
        if (p && !p.hidden) dessiner();
      });
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", demarrer);
  else demarrer();
})();
