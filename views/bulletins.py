from core.permissions import has_admin_privileges, normaliser_role
import base64
from datetime import datetime
import hashlib
import hmac
import io
import mimetypes
import os
import re
import unicodedata
import urllib.parse

from database.db_config import SessionLocal
from database.models import ActivityLog, Classe, Eleve, Matiere, Note, School
import streamlit as st
import streamlit.components.v1 as components


def get_image_base64(path):
    if path and os.path.exists(path):
        with open(path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode()
    return ""


def _normaliser_texte(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())


def _couleur_hex_valide(valeur, defaut):
    if not valeur:
        return defaut
    s = str(valeur).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        return s.upper()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", s):
        return "#" + "".join(c * 2 for c in s[1:]).upper()
    return defaut


def _texte_contraste_sur_fond(hex_color, clair="#FFFFFF", sombre="#0F172A"):
    """Retourne une couleur de texte lisible (luminance relative) sur hex_color."""
    hex_clean = _couleur_hex_valide(hex_color, "#000080").lstrip("#")
    r, g, b = (int(hex_clean[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    return sombre if luminance > 0.36 else clair


def _lire_config_bulletin(nom_cle, defaut=""):
    """Lit une clé depuis l'environnement puis st.secrets sans lever d'erreur si secrets.toml est invalide."""
    val_env = os.environ.get(nom_cle)
    if val_env is not None and str(val_env).strip():
        return str(val_env).strip()
    if hasattr(st, "secrets"):
        try:
            val_sec = st.secrets.get(nom_cle, defaut)
            if val_sec is not None and str(val_sec).strip():
                return str(val_sec).strip()
        except Exception:
            pass
    return defaut


def _resoudre_logo_ecole_b64(ecole, school_id, nom_ecole="", code_ecole=""):
    """Retourne (mime, base64) du logo propre à school_id sans fuite vers CSP RAHMAT-FH."""
    if ecole:
        for attr in ("logo_base64", "logo_data_uri"):
            val = getattr(ecole, attr, None)
            if val and str(val).strip():
                s = str(val).strip()
                if s.startswith("data:"):
                    entete, _, donnees = s.partition(",")
                    mime = entete.split(";")[0].replace("data:", "") or "image/png"
                    return mime, donnees
                return "image/png", s

        for attr in ("logo_url", "logo_path", "logo"):
            val = getattr(ecole, attr, None)
            if val and str(val).strip():
                s = str(val).strip()
                if s.startswith("data:"):
                    entete, _, donnees = s.partition(",")
                    mime = entete.split(";")[0].replace("data:", "") or "image/png"
                    return mime, donnees
                if os.path.exists(s) and os.path.basename(s).lower() != "logo_actif_ecole.png":
                    mime = mimetypes.guess_type(s)[0] or "image/png"
                    b64 = get_image_base64(s)
                    if b64:
                        return mime, b64

    candidats_directs = {
        1: ["Logo CSP-RAHMAT-FH.png"],
        2: ["Logo L'ETOILE DU SUCCES.png"],
        4: ["Logo CSP LE CHALLENGE.png"],
        15: ["logo_ACADEMIE-ROYALE.png"],
    }

    candidats = []
    if school_id in candidats_directs:
        candidats.extend(candidats_directs[school_id])

    if school_id is not None:
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidats.append(f"logo_{school_id}{ext}")

    tokens = [
        re.sub(r"[^a-z0-9]", "", _normaliser_texte(v))
        for v in (code_ecole, nom_ecole)
        if v
    ]
    tokens = [t for t in tokens if len(t) > 2]

    try:
        fichiers = sorted(os.listdir("."))
    except OSError:
        fichiers = []

    for fichier in fichiers:
        bas = fichier.lower()
        if bas == "logo_actif_ecole.png":
            continue
        if not bas.endswith((".png", ".jpg", ".jpeg", ".webp")):
            continue
        norm_f = re.sub(r"[^a-z0-9]", "", _normaliser_texte(fichier))
        if school_id != 1 and "rahmat" in norm_f:
            continue
        if any(t in norm_f for t in tokens):
            candidats.append(fichier)

    for chemin in candidats:
        if chemin and os.path.exists(chemin):
            mime = mimetypes.guess_type(chemin)[0] or "image/png"
            b64 = get_image_base64(chemin)
            if b64:
                return mime, b64

    return "image/png", ""


def _extraire_palette_depuis_b64(logo_b64, defaut_primaire="#800020", defaut_secondaire="#000080"):
    """Extrait (primaire, secondaire) depuis le logo encodé en base64."""
    if not logo_b64:
        return defaut_primaire, defaut_secondaire
    try:
        from PIL import Image
    except ImportError:
        return defaut_primaire, defaut_secondaire

    try:
        raw = base64.b64decode(logo_b64, validate=False)
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        img.thumbnail((96, 96))

        compteur = {}
        for r, g, b, a in img.getdata():
            if a < 128:
                continue
            if max(r, g, b) > 240 and min(r, g, b) > 220:
                continue
            if max(r, g, b) < 28:
                continue
            qr, qg, qb = (r // 24) * 24, (g // 24) * 24, (b // 24) * 24
            saturation = (max(r, g, b) - min(r, g, b)) / max(1, max(r, g, b))
            cle = (qr, qg, qb)
            compteur[cle] = compteur.get(cle, 0.0) + (1.0 + 2.5 * saturation)

        if not compteur:
            return defaut_primaire, defaut_secondaire

        palette = sorted(compteur.items(), key=lambda kv: kv[1], reverse=True)
        primaire = "#{:02X}{:02X}{:02X}".format(*palette[0][0])

        secondaire = defaut_secondaire
        for (r, g, b), _ in palette[1:]:
            cand = "#{:02X}{:02X}{:02X}".format(r, g, b)
            dist = (
                abs(r - palette[0][0][0])
                + abs(g - palette[0][0][1])
                + abs(b - palette[0][0][2])
            )
            if dist >= 75:
                secondaire = cand
                break

        return _couleur_hex_valide(primaire, defaut_primaire), _couleur_hex_valide(
            secondaire, defaut_secondaire
        )
    except Exception:
        return defaut_primaire, defaut_secondaire


EXCLUSIONS_BULLETIN_MATIERES = {
    1: {
        "aliases": ("rahmat",),
        "classes": ("3e", "3eme", "troisieme"),
        "matieres": ("economie familiale", "economie familiale et sociale"),
    },
    2: {
        "aliases": ("etoile du succes",),
        "classes": (
            "3e",
            "3eme",
            "troisieme",
            "tle a",
            "terminale a",
            "tle d",
            "terminale d",
        ),
        "matieres": (
            "ei",
            "etude islamique",
            "etudes islamiques",
            "instruction islamique",
        ),
    },
}


def _est_matiere_exclue_bulletin(school_id, nom_ecole, classe_norm, nom_m_norm):
    nom_ecole_norm = _normaliser_texte(nom_ecole)
    regle = EXCLUSIONS_BULLETIN_MATIERES.get(school_id)
    if not regle:
        for candidate in EXCLUSIONS_BULLETIN_MATIERES.values():
            if any(alias in nom_ecole_norm for alias in candidate["aliases"]):
                regle = candidate
                break
    if not regle:
        return False

    classe_match = any(
        classe_norm == c
        or classe_norm.startswith(c + " ")
        or re.search(rf"\b{re.escape(c)}\b", classe_norm) is not None
        for c in regle["classes"]
    )
    if not classe_match:
        return False

    tokens_m = set(nom_m_norm.split())
    return any(
        (m in tokens_m if len(m) <= 3 else m in nom_m_norm)
        for m in regle["matieres"]
    )


def afficher_bulletins(niveau_actif="Collège"):
    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)
    username = st.session_state.get("username", "admin")

    db = SessionLocal()
    try:
        target_school_id = school_id
        if _bulletins_has_admin(target_school_id) and not target_school_id:
            ecole_defaut = db.query(School).first()
            target_school_id = ecole_defaut.id if ecole_defaut else 1

        ecole_active_id = school_id if school_id else target_school_id

        nom_ecole = "COMPLEXE SCOLAIRE PRIVE RAHMAT-FH"
        code_ecole = ""
        devise_ecole = "Excellence - Persévérance - Réussite"
        adresse_ecole = "QUARTIER AEROPORT NIAMEY-NIGER"
        contacts_ecole = "TEL : 99 79 71 63 / 97 32 77 52 / 92 53 27 10"
        ecole = None

        if ecole_active_id:
            ecole = db.query(School).filter(School.id == ecole_active_id).first()
            if ecole:
                nom_ecole = (ecole.nom or nom_ecole).upper()
                code_ecole = getattr(ecole, "code", "") or ""
                devise_ecole = getattr(ecole, "devise", devise_ecole) or devise_ecole
                adresse_ecole = (getattr(ecole, "adresse", adresse_ecole) or adresse_ecole).upper()
                contacts_ecole = getattr(ecole, "contacts", contacts_ecole) or contacts_ecole

        st.subheader("📄 Édition des Bulletins Scolaires Officiels")
        st.markdown(
            f"Générez, imprimez et vérifiez l'authenticité des bulletins conformes"
            f" au modèle institutionnel de **{nom_ecole}** pour le cycle : **{niveau_actif}**."
        )
        st.markdown("---")

        classes_query = db.query(Classe).filter(Classe.cycle == niveau_actif)
        if hasattr(Classe, "deleted_at"):
            classes_query = classes_query.filter(Classe.deleted_at.is_(None))

        if school_id:
            classes_query = classes_query.filter(Classe.school_id == school_id)
        else:
            classes_query = classes_query.filter(Classe.school_id == target_school_id)

        classes = classes_query.all()

        if not classes:
            st.warning(
                f"Aucune classe active disponible pour le cycle {niveau_actif} dans cet établissement."
            )
            return

        def get_label(obj):
            for attr in ["libelle", "nom", "name", "titre"]:
                if hasattr(obj, attr) and getattr(obj, attr):
                    return str(getattr(obj, attr)).strip()
            return f"ID {obj.id}"

        with st.container():
            st.markdown("### ⚙️ Paramètres d'Édition & Filtres")
            col_f1, col_f2, col_f3 = st.columns(3)

            with col_f1:
                classe_noms = {get_label(c): c.id for c in classes}
                classe_choisie = st.selectbox(
                    "🏫 Sélectionnez la Classe :",
                    options=list(classe_noms.keys()),
                )
                classe_id = classe_noms[classe_choisie]

            with col_f2:
                semestre = st.selectbox(
                    "📅 Période Académique :", options=["Semestre 1", "Semestre 2"]
                )

            with col_f3:
                portee = st.radio(
                    "🎯 Portée de l'édition :",
                    options=["Élève unique", "Toute la classe"],
                    horizontal=True,
                )

            with st.expander("🛠️ Options de calcul des notes (Devoirs & Interrogations)", expanded=False):
                col_opt1, col_opt2 = st.columns(2)
                with col_opt1:
                    inclure_interrogations = st.checkbox(
                        "Inclure les interrogations dans la note de classe",
                        value=True,
                        help="Si coché, les interrogations et devoirs sont combinés. Sinon, seuls les devoirs comptent.",
                    )
                with col_opt2:
                    mode_devoirs = st.radio(
                        "Mode de prise en compte des devoirs :",
                        options=["Moyenne de tous les devoirs", "Ne garder que le meilleur devoir"],
                        index=0,
                        help="Détermine si l'on calcule la moyenne de tous les devoirs ou si l'on retient la meilleure note.",
                    )

        eleves_query = db.query(Eleve).filter(Eleve.classe_id == classe_id)
        if hasattr(Eleve, "deleted_at"):
            eleves_query = eleves_query.filter(Eleve.deleted_at.is_(None))

        if school_id:
            eleves_query = eleves_query.filter(Eleve.school_id == school_id)
        else:
            eleves_query = eleves_query.filter(Eleve.school_id == target_school_id)

        eleves = eleves_query.order_by(Eleve.nom, Eleve.prenom).all()

        if not eleves:
            st.info(f"Aucun élève actif inscrit dans la classe de {classe_choisie}.")
            return

        eleve_id_selectionne = None
        if portee == "Élève unique":
            st.markdown("")
            eleve_dict = {
                f"{getattr(e, 'matricule', 'N/A')} - {e.nom} {e.prenom}": e.id
                for e in eleves
            }
            eleve_choisi_str = st.selectbox(
                "👨‍🎓 Sélectionnez l'Élève :", options=list(eleve_dict.keys())
            )
            eleve_id_selectionne = eleve_dict[eleve_choisi_str]

        st.markdown("---")

        nouveau_log = ActivityLog(
            school_id=ecole_active_id,
            timestamp=datetime.utcnow(),
            username=username,
            action=(
                f"Édition des bulletins ({semestre}) pour la classe de"
                f" {classe_choisie} ({nom_ecole})"
            ),
            module="Bulletins",
            statut="Succès",
        )
        db.add(nouveau_log)
        db.commit()

        # --- Filtrage strict par classe_id de l'élève ---
        matieres_query = db.query(Matiere).filter(Matiere.classe_id == classe_id)
        if hasattr(Matiere, "deleted_at"):
            matieres_query = matieres_query.filter(Matiere.deleted_at.is_(None))

        if school_id:
            matieres_query = matieres_query.filter(Matiere.school_id == school_id)
        else:
            matieres_query = matieres_query.filter(Matiere.school_id == target_school_id)

        matieres = matieres_query.all()

        # --- Règles d'exclusion par établissement et par classe ---
        classe_norm = _normaliser_texte(classe_choisie)

        matieres_filtrees = []
        cles_matieres_vues = set()
        for m in matieres:
            nom_m_norm = _normaliser_texte(get_label(m))
            if not nom_m_norm:
                continue
            if _est_matiere_exclue_bulletin(
                ecole_active_id, nom_ecole, classe_norm, nom_m_norm
            ):
                continue
            if nom_m_norm not in cles_matieres_vues:
                cles_matieres_vues.add(nom_m_norm)
                matieres_filtrees.append(m)

        matieres = matieres_filtrees

        if not matieres:
            st.warning(
                f"⚠️ Aucune matière configurée pour la classe **{classe_choisie}**."
            )
            return

        # --- Tri pédagogique des matières ---
        ordre_matieres = [
            "francais", "litterature", "philosophie", "philo",
            "mathematiques", "maths",
            "sciences physiques", "physique chimie",
            "science de la vie et de la terre", "sciences de la vie et de la terre", "svt", "sciences naturelles", "science naturelle",
            "histoire geographie", "histoire", "geographie",
            "anglais", "espagnol", "allemand", "arabe",
            "education civique", "civique",
            "economie familiale", "economie familiale et sociale",
            "eps", "education physique",
            "physique", "chimie",
            "arts plastiques", "musique",
        ]

        def get_priorite_matiere(m):
            nom_m = _normaliser_texte(get_label(m))
            coef = float(getattr(m, "coefficient", 2) or 2)
            if "conduite" in nom_m:
                return (2, 999, -coef, nom_m)
            for index, mot_cle in enumerate(ordre_matieres):
                if mot_cle in nom_m:
                    return (1, index, -coef, nom_m)
            return (1, 500, -coef, nom_m)

        matieres = sorted(matieres, key=get_priorite_matiere)

        ids_matieres_classe = {m.id for m in matieres}

        toutes_notes_classe = (
            db.query(Note)
            .join(Eleve)
            .filter(
                Eleve.classe_id == classe_id,
                Note.matiere_id.in_(ids_matieres_classe),
                Note.valeur.isnot(None),
            )
            .all()
        )
        notes_periode = [
            n for n in toutes_notes_classe if str(getattr(n, "semestre", "")) == str(semestre)
        ]
        notes_s1 = [
            n for n in toutes_notes_classe if str(getattr(n, "semestre", "")) == "Semestre 1"
        ]

        def _note_matiere_eleve(notes_mat_dict, mode_dev, incl_inter):
            devs = notes_mat_dict.get("devoirs", [])
            inters = notes_mat_dict.get("interrogations", [])
            if not devs and not inters:
                return None

            val_dev = None
            if devs:
                val_dev = (
                    max(devs)
                    if mode_dev == "Ne garder que le meilleur devoir"
                    else sum(devs) / len(devs)
                )

            val_inter = (sum(inters) / len(inters)) if (incl_inter and inters) else None

            if val_dev is not None and val_inter is not None:
                return (val_dev + val_inter) / 2.0
            if val_dev is not None:
                return val_dev
            return val_inter

        def calculer_moyennes_notes(notes_subset):
            matrice = {}
            for n in notes_subset:
                e_id = n.eleve_id
                m_id = getattr(n, "matiere_id", None)
                if m_id not in ids_matieres_classe:
                    continue
                val = float(getattr(n, "valeur", 0.0))
                type_eval = _normaliser_texte(getattr(n, "type_evaluation", "devoir"))

                if e_id not in matrice:
                    matrice[e_id] = {}
                if m_id not in matrice[e_id]:
                    matrice[e_id][m_id] = {"devoirs": [], "interrogations": []}

                if "interro" in type_eval:
                    matrice[e_id][m_id]["interrogations"].append(val)
                else:
                    matrice[e_id][m_id]["devoirs"].append(val)

            moy_dict = {}
            for e in eleves:
                notes_e = matrice.get(e.id, {})
                somme_pts_pond = 0.0
                somme_coefs_notes = 0.0

                for m in matieres:
                    if m.id in notes_e:
                        note_m = _note_matiere_eleve(
                            notes_e[m.id], mode_devoirs, inclure_interrogations
                        )
                        if note_m is not None:
                            coef_m = float(getattr(m, "coefficient", 2) or 2)
                            somme_pts_pond += note_m * coef_m
                            somme_coefs_notes += coef_m

                moy_dict[e.id] = (
                    round(somme_pts_pond / somme_coefs_notes, 2)
                    if somme_coefs_notes > 0
                    else 0.0
                )
            return matrice, moy_dict

        matrice_notes, moyennes_generales = calculer_moyennes_notes(notes_periode)
        _, moyennes_s1 = calculer_moyennes_notes(notes_s1)

        # Rang par matière pour chaque élève
        rangs_par_matiere = {}
        for m in matieres:
            scores_m = []
            for e in eleves:
                m_data = matrice_notes.get(e.id, {}).get(m.id, {"devoirs": [], "interrogations": []})
                note_m = _note_matiere_eleve(m_data, mode_devoirs, inclure_interrogations)
                if note_m is not None:
                    scores_m.append((e.id, round(note_m, 2)))
            scores_m.sort(key=lambda x: x[1], reverse=True)
            rang_map = {}
            rang_courant = 0
            precedent_val = None
            for idx_s, (el_id_s, val_s) in enumerate(scores_m, start=1):
                if val_s != precedent_val:
                    rang_courant = idx_s
                    precedent_val = val_s
                el_obj_s = next((x for x in eleves if x.id == el_id_s), None)
                sx_s = str(getattr(el_obj_s, "sexe", "")).strip().upper()
                is_f_s = sx_s in ["F", "FÉMININ", "FEMININ", "FILLE"]
                rang_map[el_id_s] = (
                    "1ère" if (rang_courant == 1 and is_f_s) else ("1er" if rang_courant == 1 else f"{rang_courant}ème")
                )
            rangs_par_matiere[m.id] = rang_map

        # --- Conduite de la classe ---
        conduite_obj_global = next(
            (m for m in matieres if "conduite" in _normaliser_texte(get_label(m))), None
        )
        conduite_classe_val = 0.0
        if conduite_obj_global:
            toutes_notes_conduite = [
                float(n.valeur)
                for n in notes_periode
                if getattr(n, "matiere_id", None) == conduite_obj_global.id
            ]
            if toutes_notes_conduite:
                conduite_classe_val = round(
                    sum(toutes_notes_conduite) / len(toutes_notes_conduite), 2
                )

        moyennes_annuelles = {}
        for e in eleves:
            m_s1 = moyennes_s1.get(e.id, 0.0)
            m_s2 = moyennes_generales.get(e.id, 0.0)
            if "2" in semestre and (m_s1 > 0 or m_s2 > 0):
                moyennes_annuelles[e.id] = round((m_s1 + m_s2) / 2.0, 2)
            else:
                moyennes_annuelles[e.id] = m_s2 if "2" in semestre else m_s1

        classement_trie = sorted(
            moyennes_generales.items(), key=lambda x: x[1], reverse=True
        )
        classement_annuel_trie = sorted(
            moyennes_annuelles.items(), key=lambda x: x[1], reverse=True
        )

        effectif = len(eleves)
        garcons = sum(
            1
            for el in eleves
            if str(getattr(el, "sexe", "")).strip().upper()
            in ["M", "MASCULIN", "GARÇON", "GARCON", "G"]
        )
        filles = sum(
            1
            for el in eleves
            if str(getattr(el, "sexe", "")).strip().upper()
            in ["F", "FÉMININ", "FEMININ", "FILLE"]
        )

        logo_mime, logo_b64 = _resoudre_logo_ecole_b64(
            ecole, ecole_active_id, nom_ecole, code_ecole
        )
        logo_img_tag = (
            f'<img src="data:{logo_mime};base64,{logo_b64}" style="max-height: 44px; max-width: 44px; object-fit: contain;" />'
            if logo_b64
            else "<b>LOGO</b>"
        )

        # Palette extraite du logo (avec cache par école + repli éventuel sur School)
        cache_palette = st.session_state.setdefault("_palette_logos_ecole", {})
        sig_logo = hashlib.md5(logo_b64.encode("utf-8")).hexdigest()[:12] if logo_b64 else "none"
        cache_key = f"{ecole_active_id}:{sig_logo}"
        if cache_key not in cache_palette:
            cache_palette[cache_key] = _extraire_palette_depuis_b64(logo_b64)
        auto_primaire, auto_secondaire = cache_palette[cache_key]

        couleur_primaire = _couleur_hex_valide(
            getattr(ecole, "couleur_primaire", None) or getattr(ecole, "primary_color", None),
            auto_primaire,
        )
        couleur_secondaire = _couleur_hex_valide(
            getattr(ecole, "couleur_secondaire", None) or getattr(ecole, "secondary_color", None),
            auto_secondaire,
        )
        texte_sur_primaire = _texte_contraste_sur_fond(couleur_primaire)
        texte_sur_secondaire = _texte_contraste_sur_fond(couleur_secondaire)

        vals_moyennes = [v for v in moyennes_generales.values() if v > 0]
        moy_classe_val = round(sum(vals_moyennes) / len(vals_moyennes), 2) if vals_moyennes else 0.0
        max_moy_val = round(max(vals_moyennes), 2) if vals_moyennes else 0.0
        min_moy_val = round(min(vals_moyennes), 2) if vals_moyennes else 0.0

        def rendre_bulletin(eleve_obj):
            moy_eleve = moyennes_generales.get(eleve_obj.id, 0.0)
            moy_s1_eleve = moyennes_s1.get(eleve_obj.id, 0.0)
            moy_annuelle_eleve = moyennes_annuelles.get(eleve_obj.id, 0.0)

            position_idx = 1
            for idx, (id_el, _) in enumerate(classement_trie, start=1):
                if id_el == eleve_obj.id:
                    position_idx = idx
                    break

            position_annuelle_idx = 1
            for idx, (id_el, _) in enumerate(classement_annuel_trie, start=1):
                if id_el == eleve_obj.id:
                    position_annuelle_idx = idx
                    break

            sexe_eleve = str(getattr(eleve_obj, "sexe", "")).strip().upper()
            is_fille = sexe_eleve in ["F", "FÉMININ", "FEMININ", "FILLE"]
            rang_eleve = (
                "1ère"
                if (position_idx == 1 and is_fille)
                else ("1er" if position_idx == 1 else f"{position_idx} ème")
            )
            rang_annuel = (
                "1ère"
                if (position_annuelle_idx == 1 and is_fille)
                else ("1er" if position_annuelle_idx == 1 else f"{position_annuelle_idx} ème")
            )

            conduite_obj = next(
                (m for m in matieres if "conduite" in _normaliser_texte(get_label(m))), None
            )

            box_checked = '<span style="display:inline-block; width:11px; height:11px; border:1px solid #000; text-align:center; line-height:10px; font-weight:bold; font-size:9px; background-color:#e2e8f0; margin-right:3px;">X</span>'
            box_unchecked = '<span style="display:inline-block; width:11px; height:11px; border:1px solid #000; margin-right:3px; vertical-align:middle;"></span>'

            chk_bien = box_unchecked
            chk_passable = box_unchecked
            chk_mal = box_unchecked
            chk_avertissement = box_unchecked
            chk_blame = box_unchecked

            if conduite_obj:
                notes_cond_dict = matrice_notes.get(eleve_obj.id, {}).get(
                    conduite_obj.id, {"devoirs": [], "interrogations": []}
                )
                notes_cond_list = notes_cond_dict["devoirs"] + notes_cond_dict["interrogations"]
                if notes_cond_list:
                    note_conduite_eleve = sum(notes_cond_list) / len(notes_cond_list)
                    chk_bien = box_checked if note_conduite_eleve >= 14 else box_unchecked
                    chk_passable = box_checked if 10 <= note_conduite_eleve < 14 else box_unchecked
                    chk_mal = box_checked if 8 <= note_conduite_eleve < 10 else box_unchecked
                    chk_avertissement = box_checked if 6 <= note_conduite_eleve < 8 else box_unchecked
                    chk_blame = box_checked if note_conduite_eleve < 6 else box_unchecked

            chk_inscrit = box_unchecked
            chk_felicitations = box_unchecked
            chk_encouragements = box_unchecked
            chk_non_inscrit = box_unchecked

            notes_eleve = matrice_notes.get(eleve_obj.id, {})
            has_notes = any(
                notes_eleve.get(m.id, {}).get("devoirs") or notes_eleve.get(m.id, {}).get("interrogations")
                for m in matieres
                if m.id != (conduite_obj.id if conduite_obj else None)
            )

            if has_notes:
                chk_inscrit = box_checked if moy_eleve >= 10 else box_unchecked
                chk_felicitations = box_checked if moy_eleve >= 16 else box_unchecked
                chk_encouragements = box_checked if 14 <= moy_eleve < 16 else box_unchecked
                chk_non_inscrit = box_checked if moy_eleve < 10 else box_unchecked

            lignes_html = ""
            total_coef = 0.0
            total_moyen_coef = 0.0

            for m in matieres:
                m_nom = get_label(m)
                m_data = notes_eleve.get(m.id, {"devoirs": [], "interrogations": []})
                devs = m_data["devoirs"]
                inters = m_data["interrogations"]
                coef_num = float(getattr(m, "coefficient", 2) or 2)
                coef_str = f"{coef_num:g}"

                if devs or inters:
                    val_dev = (
                        max(devs)
                        if (devs and mode_devoirs == "Ne garder que le meilleur devoir")
                        else (sum(devs) / len(devs) if devs else None)
                    )
                    val_inter = (sum(inters) / len(inters)) if (inclure_interrogations and inters) else None

                    if val_dev is not None and val_inter is not None:
                        note_classe = (val_dev + val_inter) / 2.0
                    elif val_dev is not None:
                        note_classe = val_dev
                    else:
                        note_classe = val_inter

                    note_compo = note_classe
                    moyen_coef = note_classe * coef_num
                    total_coef += coef_num
                    total_moyen_coef += moyen_coef

                    appreciation = (
                        "Très Bien"
                        if note_classe >= 16
                        else (
                            "Bien"
                            if note_classe >= 14
                            else (
                                "Assez Bien"
                                if note_classe >= 12
                                else ("Passable" if note_classe >= 10 else "Faible")
                            )
                        )
                    )
                    note_classe_str = f"{note_classe:.2f}"
                    note_compo_str = f"{note_compo:.2f}"
                    moyen_coef_str = f"{round(moyen_coef, 2):.2f}"
                    rang_str = rangs_par_matiere.get(m.id, {}).get(eleve_obj.id, "")
                else:
                    note_classe_str = ""
                    note_compo_str = ""
                    moyen_coef_str = ""
                    appreciation = ""
                    rang_str = ""

                lignes_html += f"""
                            <tr style="height: 28px; min-height: 28px;">
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: left; font-size: 12px; line-height: 1.25; color: #000000; word-break: break-word;">{m_nom}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{note_classe_str}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{note_compo_str}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{coef_str}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{moyen_coef_str}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{rang_str}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;">{appreciation}</td>
                                <td style="border: 1px solid {couleur_secondaire}; padding: 5px 6px; text-align: center; font-size: 12px; color: #000000;"></td>
                            </tr>
                        """

            recap_annuel_html = ""
            if "2" in semestre:
                recap_annuel_html = f"""
                        <div class="bulletin-recap-banner" style="border: 1px solid {couleur_secondaire}; background-color: {couleur_secondaire}; color: {texte_sur_secondaire} !important; padding: 6px 8px; text-align: center; font-size: 12px; margin-bottom: 6px; width: 100%; box-sizing: border-box;">
                            <div style="display: flex; justify-content: space-around; font-weight: bold;">
                                <span>Moyenne S1 : <b>{moy_s1_eleve:.2f} / 20</b></span>
                                <span>Moyenne Actuelle : <b>{moy_eleve:.2f} / 20</b></span>
                                <span>Moyenne Annuelle : <b>{moy_annuelle_eleve:.2f} / 20</b> (Rang : {rang_annuel})</span>
                            </div>
                        </div>
                        """

            secret_hmac = _lire_config_bulletin("BULLETIN_HMAC_SECRET", "")
            base_verify_url = _lire_config_bulletin(
                "BULLETIN_VERIFY_URL",
                "https://app.gestionscolairepro.com/?page=verifier",
            ).strip()

            mat_eleve = str(getattr(eleve_obj, "matricule", "N/A") or "N/A")
            annee_scolaire = "2026-2027"
            sem_code = "S2" if "2" in semestre else "S1"
            classe_norm_qr = _normaliser_texte(classe_choisie)
            rang_norm_qr = _normaliser_texte(rang_eleve).replace(" ", "")

            lignes_canon = []
            for m in matieres:
                m_data = notes_eleve.get(m.id, {"devoirs": [], "interrogations": []})
                devs = m_data["devoirs"]
                inters = m_data["interrogations"]
                coef_num = float(getattr(m, "coefficient", 2) or 2)
                if devs or inters:
                    val_dev = (
                        max(devs)
                        if (devs and mode_devoirs == "Ne garder que le meilleur devoir")
                        else (sum(devs) / len(devs) if devs else None)
                    )
                    val_inter = (
                        (sum(inters) / len(inters)) if (inclure_interrogations and inters) else None
                    )
                    if val_dev is not None and val_inter is not None:
                        note_classe = (val_dev + val_inter) / 2.0
                    elif val_dev is not None:
                        note_classe = val_dev
                    else:
                        note_classe = val_inter
                    lignes_canon.append(
                        f"{_normaliser_texte(get_label(m))}:{coef_num:g}:{note_classe:.2f}"
                    )
                else:
                    lignes_canon.append(f"{_normaliser_texte(get_label(m))}:{coef_num:g}:")

            notes_hash_qr = hashlib.sha256("|".join(lignes_canon).encode("utf-8")).hexdigest()[:16]
            payload_qr = (
                f"{ecole_active_id}|{annee_scolaire}|{sem_code}|{mat_eleve}|"
                f"{classe_norm_qr}|{moy_eleve:.2f}|"
                f"{rang_norm_qr}|{total_coef:g}|{total_moyen_coef:.2f}|{notes_hash_qr}"
            )
            sig_qr = (
                hmac.new(secret_hmac.encode("utf-8"), payload_qr.encode("utf-8"), hashlib.sha256).hexdigest()[:20]
                if secret_hmac
                else "unsigned"
            )

            query_qr = urllib.parse.urlencode(
                {
                    "page": "verifier",
                    "sid": ecole_active_id,
                    "ay": annee_scolaire,
                    "sem": sem_code,
                    "mat": mat_eleve,
                    "nh": notes_hash_qr,
                    "sig": sig_qr,
                }
            )
            verification_url = (
                f"{base_verify_url}&{query_qr.removeprefix('page=verifier&')}"
                if "page=verifier" in base_verify_url
                else f"{base_verify_url}{'&' if '?' in base_verify_url else '?'}{query_qr}"
            )
            qr_code_api = (
                "https://api.qrserver.com/v1/create-qr-code/?size=100x100&data="
                + urllib.parse.quote(verification_url, safe="")
            )

            bulletin_html = f"""
                    <!DOCTYPE html>
                    <html>
                    <head>
                        <meta charset="utf-8">
                        <style>
                            @page {{
                                size: A4 portrait;
                                margin: 4mm;
                            }}
                            @media print {{
                                html, body {{
                                    background: #FFFFFF !important;
                                    margin: 0 !important;
                                    padding: 0 !important;
                                    width: 100% !important;
                                    height: auto !important;
                                    color: #000000 !important;
                                    -webkit-print-color-adjust: exact !important;
                                    print-color-adjust: exact !important;
                                }}
                                .no-print {{ display: none !important; }}
                                .bulletin-page {{
                                    --c-primaire: {couleur_primaire};
                                    --c-secondaire: {couleur_secondaire};
                                    --t-primaire: {texte_sur_primaire};
                                    --t-secondaire: {texte_sur_secondaire};
                                    width: 190mm !important;
                                    max-width: 190mm !important;
                                    min-height: auto !important;
                                    margin: 0 auto !important;
                                    padding: 3.5mm !important;
                                    border: 2px solid var(--c-secondaire) !important;
                                    box-shadow: none !important;
                                    box-sizing: border-box !important;
                                    page-break-inside: avoid !important;
                                    break-inside: avoid !important;
                                }}
                                .bulletin-page thead tr,
                                .bulletin-page thead th {{
                                    background-color: var(--c-primaire) !important;
                                    color: var(--t-primaire) !important;
                                }}
                                .bulletin-page .bulletin-total-banner,
                                .bulletin-page .bulletin-recap-banner {{
                                    background-color: var(--c-secondaire) !important;
                                    color: var(--t-secondaire) !important;
                                    border-color: var(--c-secondaire) !important;
                                }}
                                table, tr, td, th, div, span {{
                                    -webkit-print-color-adjust: exact !important;
                                    print-color-adjust: exact !important;
                                }}
                            }}
                            body {{
                                background: #f0f2f5;
                                font-family: Arial, sans-serif;
                                margin: 0;
                                padding: 10px 0;
                                color: #000000;
                            }}
                            .print-container {{
                                text-align: center;
                                margin-bottom: 12px;
                            }}
                            .print-btn {{
                                background-color: {couleur_primaire};
                                color: {texte_sur_primaire};
                                padding: 10px 24px;
                                font-size: 14px;
                                font-weight: bold;
                                border: none;
                                border-radius: 6px;
                                cursor: pointer;
                                box-shadow: 0 2px 4px rgba(0,0,0,0.2);
                            }}
                            .bulletin-page {{
                                --c-primaire: {couleur_primaire};
                                --c-secondaire: {couleur_secondaire};
                                --t-primaire: {texte_sur_primaire};
                                --t-secondaire: {texte_sur_secondaire};
                                width: 210mm;
                                max-width: 100%;
                                padding: 10mm 12mm;
                                margin: 15px auto;
                                background-color: #FFFFFF;
                                color: #000000;
                                border: 2px solid var(--c-secondaire);
                                box-sizing: border-box;
                                box-shadow: 0 4px 6px rgba(0,0,0,0.1);
                            }}
                        </style>
                    </head>
                    <body>
                        <div class="print-container no-print">
                            <button class="print-btn" onclick="window.print()">🖨️ Imprimer / Enregistrer en PDF (A4)</button>
                        </div>

                        <div class="bulletin-page">
                            <div style="border: 1px solid {couleur_secondaire}; padding: 6px; margin-bottom: 6px; width: 100%; box-sizing: border-box;">
                                <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px;">
                                    <div style="text-align: left; width: 42%; font-size: 11px; font-weight: bold; line-height: 1.3; color: #000000;">
                                        REPUBLIQUE DU NIGER<br>
                                        MINISTERE DE L'EDUCATION NATIONALE<br>
                                        <span style="color: {couleur_secondaire};">{nom_ecole}</span><br>
                                        <span style="font-size: 10px; font-weight: normal; font-style: italic; color: #0f172a;">{devise_ecole}</span>
                                    </div>
                                    <div style="text-align: center; width: 18%;">
                                        <img src="{qr_code_api}" style="width: 54px; height: 54px; display: block; margin: 0 auto;" alt="QR Code" />
                                    </div>
                                    <div style="text-align: right; width: 40%;">
                                        {logo_img_tag}
                                    </div>
                                </div>
                            </div>

                            <div style="display: flex; justify-content: center; align-items: center; border-bottom: 2px solid {couleur_secondaire}; padding-bottom: 4px; margin-bottom: 6px; font-size: 13px; text-align: center; color: #000000; width: 100%; box-sizing: border-box;">
                                <div>
                                    <b>BULLETIN : {semestre.upper()}</b><br>
                                    <span style="font-size: 11px;">Année Scolaire : {annee_scolaire}</span>
                                </div>
                            </div>

                            <div style="display: flex; justify-content: space-between; gap: 16px; border: 1px solid {couleur_secondaire}; padding: 8px 12px; margin-bottom: 6px; font-size: 12px; background: #FAFAFA; color: #000000; width: 100%; box-sizing: border-box;">
                                <div style="line-height: 1.45; min-width: 0; flex: 1;">
                                    <b>Nom et Prénom :</b> {getattr(eleve_obj, 'nom', '')} {getattr(eleve_obj, 'prenom', '')}<br>
                                    <b>Matricule :</b> {getattr(eleve_obj, 'matricule', 'N/A')}<br>
                                    <b>Moyenne :</b> {moy_eleve:.2f} / 20<br>
                                    <b>Rang :</b> {rang_eleve}
                                </div>
                                <div style="line-height: 1.45; min-width: 155px; text-align: left; white-space: nowrap;">
                                    <b>Classe :</b> {classe_choisie}<br>
                                    <b>Effectif :</b> {effectif}<br>
                                    <b>Garçons :</b> {garcons}<br>
                                    <b>Filles :</b> {filles}
                                </div>
                            </div>

                            <table style="width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 6px; table-layout: fixed;">
                                <colgroup>
                                    <col style="width: 28%;">
                                    <col style="width: 9%;">
                                    <col style="width: 9%;">
                                    <col style="width: 6%;">
                                    <col style="width: 10%;">
                                    <col style="width: 7%;">
                                    <col style="width: 15%;">
                                    <col style="width: 16%;">
                                </colgroup>
                                <thead>
                                    <tr style="background-color: {couleur_primaire}; color: {texte_sur_primaire} !important; text-align: center; height: 28px;">
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Matières</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Note Classe</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Note Compo</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Coef</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Moyen Coef</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Rang</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Appréciation</th>
                                        <th style="border: 1px solid {couleur_secondaire}; padding: 4px; color: {texte_sur_primaire} !important;">Signature</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {lignes_html}
                                </tbody>
                            </table>

                            {recap_annuel_html}

                            <div class="bulletin-total-banner" style="border: 1px solid {couleur_secondaire}; background-color: {couleur_secondaire}; color: {texte_sur_secondaire} !important; padding: 6px 8px; font-size: 12px; width: 100%; box-sizing: border-box;">
                                <div style="display: flex; justify-content: space-between; font-weight: bold;">
                                    <span>Total de la période</span>
                                    <span>{total_coef:g}</span>
                                    <span>{total_moyen_coef:.2f} sur {total_coef * 20:.2f}</span>
                                </div>
                                <div style="display: flex; justify-content: space-between; margin-top: 2px;">
                                    <span>Moyenne Périodique</span>
                                    <span style="font-weight: bold;">{moy_eleve:.2f} sur 20</span>
                                </div>
                            </div>

                            <div style="display: flex; justify-content: space-between; align-items: stretch; gap: 8px; border: 1px solid {couleur_secondaire}; border-top: none; padding: 6px 8px; font-size: 11px; margin-bottom: 10px; color: #000000; width: 100%; box-sizing: border-box;">
                                <div style="flex: 1 1 0; min-width: 0; line-height: 1.45;">
                                    <b><u>Travail de la Classe</u></b><br>
                                    Conduite classe : {conduite_classe_val:.2f}<br>
                                    Moyenne classe : {moy_classe_val:.2f}<br>
                                    Plus Forte : {max_moy_val:.2f}<br>
                                    Plus Faible : {min_moy_val:.2f}<br>
                                    Nb Moyennes : {len(vals_moyennes)}
                                </div>
                                <div style="flex: 1 1 0; min-width: 0; line-height: 1.45;">
                                    <b><u>Conduite</u></b><br>
                                    {chk_bien} Bien<br>
                                    {chk_passable} Passable<br>
                                    {chk_mal} Mal<br>
                                    {chk_avertissement} Avertissement<br>
                                    {chk_blame} Blâme
                                </div>
                                <div style="flex: 1 1 0; min-width: 0; line-height: 1.45;">
                                    <b><u>Tableau d'honneur</u></b><br>
                                    {chk_inscrit} Inscrit(e)<br>
                                    {chk_felicitations} Félicitations<br>
                                    {chk_encouragements} Encouragements<br>
                                    {chk_non_inscrit} Non Inscrit(e)
                                </div>
                                <div style="flex: 0.85 1 0; min-width: 0; text-align: center;">
                                    <b><u>Assiduité</u></b><br><br>
                                    <span style="color: #DC2626 !important; font-weight: bold; font-size: 13px;">R - A - S</span>
                                </div>
                            </div>

                            <div style="display: flex; justify-content: space-between; font-size: 12px; text-align: center; margin-top: 12px; color: #000000; width: 100%; box-sizing: border-box;">
                                <div style="width: 45%;">
                                    <b>Le Proviseur</b><br><br><br>
                                    <div style="border-bottom: 1px solid #000; width: 70%; margin: 0 auto;"></div>
                                </div>
                                <div style="width: 45%;">
                                    <b>Appréciation des Parents</b><br><br><br>
                                    <div style="border-bottom: 1px solid #000; width: 70%; margin: 0 auto;"></div>
                                </div>
                            </div>

                            <div style="text-align: center; font-size: 10px; color: #1e293b; margin-top: 10px;">
                                {adresse_ecole} — {contacts_ecole}
                            </div>
                        </div>
                    </body>
                    </html>
                    """
            components.html(bulletin_html, height=1120, scrolling=True)

        if portee == "Élève unique":
            eleve_obj = next((e for e in eleves if e.id == eleve_id_selectionne), None)
            if eleve_obj:
                rendre_bulletin(eleve_obj)
        else:
            for eleve_obj in eleves:
                rendre_bulletin(eleve_obj)

    finally:
        db.close()


run = afficher_bulletins
main = afficher_bulletins


def _bulletins_has_admin(school_id=None):
    import streamlit as st
    if bool(st.session_state.get("is_super_admin", False)):
        return True
    if bool(st.session_state.get("is_admin_ecole", False)):
        return True
    role = normaliser_role(st.session_state.get("role", ""))
    if role in {"admin", "directeur", "fondateur"}:
        return True
    try:
        from database.db import SessionLocal
        from core.permissions import get_school_delegated_roles
        sid = school_id if school_id is not None else st.session_state.get("school_id")
        if sid is not None:
            db = SessionLocal()
            try:
                return role in set(get_school_delegated_roles(db, int(sid)))
            finally:
                db.close()
    except Exception:
        pass
    return False
