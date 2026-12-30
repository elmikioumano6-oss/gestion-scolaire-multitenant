from sqlalchemy import func
from datetime import datetime
import re
import unicodedata
import pandas as pd
import streamlit as st
from database.db_config import SessionLocal
from database.models import (
    CahierTexte,
    Classe,
    Eleve,
    EmploiDuTemps,
    Enseignant,
    Evaluation,
    Matiere,
    Note,
    Presence,
    Programme,
    School,
    User,
)

SYNONYMES_MATIERES = {
    "efs": "economie familiale et sociale",
    "economie familiale": "economie familiale et sociale",
    "economie familiale et sociale": "economie familiale et sociale",
    "economie familiale sociale": "economie familiale et sociale",
    "sciences physiques": "physique chimie",
    "physique chimie": "physique chimie",
    "svt": "science de la vie et de la terre",
    "science de la vie et de la terre": "science de la vie et de la terre",
    "eps": "eps",
    "education physique": "eps",
    "education physique et sportive": "eps",
    "histoire geographie": "histoire geographie",
    "histoire-geographie": "histoire geographie",
    "education civique": "education civique et morale",
    "education civique et morale": "education civique et morale",
    "conduite": "conduite",
}

ROLES_ADMIN_VUE_GLOBALE = {
    "directeur",
    "admin",
    "administrateur",
    "super_admin",
    "censeur",
}

JOURS_EDT = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]


def normaliser_chaine(texte):
    if not texte or pd.isna(texte):
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join([c for c in nfkd if not unicodedata.combining(c)])
    nettoye = " ".join(
        sans_accent.lower()
        .replace("-", " ")
        .replace("_", " ")
        .replace("è", "e")
        .replace("é", "e")
        .split()
    )
    return SYNONYMES_MATIERES.get(nettoye, nettoye)


def _extraire_liste_normalisee(valeur):
    if not valeur:
        return []
    if isinstance(valeur, (list, tuple, set)):
        morceaux = [str(v) for v in valeur if v]
    else:
        morceaux = str(valeur).replace(";", ",").replace("|", ",").split(",")
    return [normaliser_chaine(m) for m in morceaux if normaliser_chaine(m)]


def _extraire_duree_heures(seance):
    for attr in ("duree", "duree_heures", "heures"):
        val = getattr(seance, attr, None)
        if val is not None:
            try:
                v_f = float(val)
                if v_f > 0:
                    return v_f
            except (TypeError, ValueError):
                pass

    d_str = (
        str(getattr(seance, "duree_seance", "") or "")
        .strip()
        .lower()
        .replace(",", ".")
    )
    if not d_str:
        return 1.0

    match = re.search(r"(\d+(?:\.\d+)?)", d_str)
    if match:
        try:
            val_num = float(match.group(1))
            if val_num > 0:
                return val_num
        except ValueError:
            pass
    return 1.0


def _resoudre_enseignant_connecte(
    db, ecole_active_id, username, user_role, is_super_admin=False, user_id=None
):
    """Retourne (enseignant_obj, acces_global_admin) strictement isolés par école."""
    role_norm = str(user_role or "").lower()
    user_obj = None

    if user_id is not None:
        user_obj = db.query(User).filter(User.id == user_id).first()
        if user_obj and getattr(user_obj, "school_id", None) not in (None, ecole_active_id):
            if not is_super_admin:
                user_obj = None

    if not user_obj and username:
        user_obj = (
            db.query(User)
            .filter(User.school_id == ecole_active_id, func.lower(User.username) == func.lower(username))
            .first()
        )

    enseignant_obj = None
    if user_obj and getattr(user_obj, "enseignant_id", None):
        enseignant_obj = (
            db.query(Enseignant)
            .filter(
                Enseignant.id == user_obj.enseignant_id,
                Enseignant.school_id == ecole_active_id,
            )
            .first()
        )

    if not enseignant_obj and username:
        uname_norm = normaliser_chaine(username)
        enseignants_ecole = (
            db.query(Enseignant).filter(Enseignant.school_id == ecole_active_id).all()
        )
        for ens in enseignants_ecole:
            for attr in ("username", "login", "email"):
                val = getattr(ens, attr, None)
                if val and normaliser_chaine(val) == uname_norm:
                    enseignant_obj = ens
                    break
            if not enseignant_obj:
                nom_complet = normaliser_chaine(
                    f"{getattr(ens, 'nom', '')} {getattr(ens, 'prenom', '')}"
                )
                prenom_nom = normaliser_chaine(
                    f"{getattr(ens, 'prenom', '')} {getattr(ens, 'nom', '')}"
                )
                if uname_norm and uname_norm in (nom_complet, prenom_nom):
                    enseignant_obj = ens
                    break

    is_admin_role = role_norm in ROLES_ADMIN_VUE_GLOBALE or bool(is_super_admin)
    if is_admin_role and enseignant_obj is None:
        return None, True
    return enseignant_obj, False


def _filtrer_classes_enseignant(toutes_classes_ecole, enseignant_obj, db=None):
    """Retourne uniquement les classes attribuées à l'enseignant."""
    if not enseignant_obj:
        return []

    classes_retenues = []
    ids_retenus = set()

    for attr_rel in ("classes", "classes_list"):
        rel_val = getattr(enseignant_obj, attr_rel, None)
        if isinstance(rel_val, list):
            for c_item in rel_val:
                if hasattr(c_item, "id") and c_item.id not in ids_retenus:
                    if getattr(c_item, "deleted_at", None) is None:
                        classes_retenues.append(c_item)
                        ids_retenus.add(c_item.id)

    cls_raw = (
        getattr(enseignant_obj, "classes_attribuees", None)
        or getattr(enseignant_obj, "classes", None)
        or ""
    )
    cibles_norm = set(_extraire_liste_normalisee(cls_raw))

    if cibles_norm:
        for c in toutes_classes_ecole:
            if c.id in ids_retenus or not c.libelle:
                continue
            if normaliser_chaine(c.libelle) in cibles_norm:
                classes_retenues.append(c)
                ids_retenus.add(c.id)

    return classes_retenues


def get_matieres_classe_strict(
    classe_obj, ecole_active_id, db, enseignant_obj=None, acces_global=False
):
    if not classe_obj:
        return []
    try:
        mat_q = db.query(Matiere).filter(
            Matiere.school_id == ecole_active_id,
            Matiere.classe_id == classe_obj.id,
        )
        if hasattr(Matiere, "deleted_at"):
            mat_q = mat_q.filter(Matiere.deleted_at.is_(None))
        matieres_classe = mat_q.all()

        noms_classe = []
        for m in matieres_classe:
            nom_m = (
                m.libelle
                if hasattr(m, "libelle") and m.libelle
                else getattr(m, "nom", "")
            )
            if nom_m and str(nom_m).strip():
                noms_classe.append(str(nom_m).strip().title())

        if acces_global:
            return sorted(list(set(noms_classe))) if noms_classe else ["Matière Générale"]

        mat_raw = ""
        if enseignant_obj:
            mat_raw = (
                getattr(enseignant_obj, "matieres_attribuees", None)
                or getattr(enseignant_obj, "matieres", None)
                or ""
            )
        matieres_prof_norm = set(_extraire_liste_normalisee(mat_raw))

        if matieres_prof_norm:
            filtrees = [
                nom_m
                for nom_m in noms_classe
                if normaliser_chaine(nom_m) in matieres_prof_norm
            ]
            if filtrees:
                return sorted(list(set(filtrees)))
            # Conserver les matières attribuées au profil si elles ne sont pas encore clonées sur Classe
            return sorted(list(set(str(x).strip().title() for x in matieres_prof_norm if x)))

        return sorted(list(set(noms_classe)))
    except Exception:
        return []


def afficher_espace_enseignants():
    st.markdown(
        """
        <style>
        .teacher-card {
            background: linear-gradient(135deg, #2b5876 0%, #4e4376 100%);
            border-radius: 12px;
            padding: 20px;
            color: white;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.15);
            margin-bottom: 25px;
            display: flex;
            align-items: center;
        }
        .teacher-card h2 { margin: 0; color: #ffffff; font-weight: 600; font-size: 1.8rem; padding-bottom: 5px; }
        .teacher-card p { margin: 0; opacity: 0.9; font-size: 1rem; color: #e2e8f0; }
        .context-box {
            background-color: rgba(255,255,255,0.03);
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 10px;
            padding: 15px 20px 5px 20px;
            margin-bottom: 25px;
        }
        .empty-state {
            text-align: center;
            padding: 40px 20px;
            background-color: rgba(255,255,255,0.03);
            border-radius: 12px;
            color: #a0aec0;
            border: 1px dashed rgba(255,255,255,0.2);
            margin-top: 15px;
        }
        .empty-state h4 { color: #e2e8f0; margin-top: 10px; }
        .tab-title {
            color: #4da6ff;
            font-weight: 600;
            margin-bottom: 15px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("## 👨‍🏫 Espace Pédagogique Enseignant")
    st.markdown(
        "Plateforme unifiée pour l'appel, la saisie des notes, le cahier de texte et le suivi des charges horaires."
    )
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = bool(st.session_state.get("is_super_admin", False))
    user_role = str(st.session_state.get("role", "enseignant")).lower()
    username = str(st.session_state.get("username", "enseignant")).strip()
    user_id = st.session_state.get("user_id")

    if not school_id and not is_super_admin:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    db = SessionLocal()
    try:
        target_school_id = school_id
        if is_super_admin and not target_school_id:
            ecole_defaut = db.query(School).first()
            target_school_id = ecole_defaut.id if ecole_defaut else 1

        ecole_active_id = school_id if school_id else target_school_id
        ecole_courante = db.query(School).filter(School.id == ecole_active_id).first()
        school_name = (
            ecole_courante.nom
            if ecole_courante
            else st.session_state.get("school_name", "Établissement")
        )

        scope_key = f"s{ecole_active_id}_u{user_id or username}_{user_role}"

        enseignant_obj, acces_global = _resoudre_enseignant_connecte(
            db,
            ecole_active_id,
            username,
            user_role,
            is_super_admin=is_super_admin,
            user_id=user_id,
        )

        classes_query = db.query(Classe).filter(Classe.school_id == ecole_active_id)
        if hasattr(Classe, "deleted_at"):
            classes_query = classes_query.filter(Classe.deleted_at.is_(None))
        toutes_classes_ecole = classes_query.all()

        if not toutes_classes_ecole:
            st.warning(
                f"⚠️ Aucune classe configurée dans l'établissement **{school_name}**."
            )
            return

        if acces_global:
            classes_disponibles = toutes_classes_ecole
        else:
            classes_disponibles = _filtrer_classes_enseignant(
                toutes_classes_ecole, enseignant_obj, db
            )

        nom_affiche_prof = (
            f"{getattr(enseignant_obj, 'nom', '')} {getattr(enseignant_obj, 'prenom', '')}".strip()
            if enseignant_obj
            else username.capitalize()
        )
        badge_acces = (
            "Vue Globale Direction / Administration"
            if acces_global
            else f"{len(classes_disponibles)} classe(s) assignée(s)"
        )

        card_html = (
            '<div class="teacher-card">'
            '<div style="font-size: 3.5rem; margin-right: 25px;">👨‍🏫</div>'
            "<div>"
            f"<h2>Bienvenue, Prof. {nom_affiche_prof}</h2>"
            f"<p>Établissement : <b>{school_name}</b> &nbsp;|&nbsp; Périmètre : <b>{badge_acces}</b></p>"
            "</div>"
            "</div>"
        )
        st.markdown(card_html, unsafe_allow_html=True)

        if not classes_disponibles:
            st.warning(
                "🔒 Aucune classe ne vous est actuellement assignée dans cet établissement. "
                "Veuillez contacter l'administration pour l'attribution de vos classes."
            )
            return

        noms_classes = sorted(list(set(c.libelle for c in classes_disponibles if c.libelle)))

        st.markdown('<div class="context-box">', unsafe_allow_html=True)
        st.markdown("#### 🎯 Paramètres de la séance (Vos classes assignées)")
        col1, col2 = st.columns(2)
        with col1:
            classe_enseignant = st.selectbox(
                "Vos classes assignées",
                noms_classes,
                key=f"ens_classe_select_{scope_key}",
            )

        classe_obj = next(
            (c for c in classes_disponibles if c.libelle == classe_enseignant), None
        )
        noms_matieres = get_matieres_classe_strict(
            classe_obj,
            ecole_active_id,
            db,
            enseignant_obj=enseignant_obj,
            acces_global=acces_global,
        )

        with col2:
            if noms_matieres:
                matiere_enseignant = st.selectbox(
                    "Vos matières dispensées dans cette classe",
                    noms_matieres,
                    key=f"ens_matiere_select_{scope_key}_{classe_obj.id if classe_obj else 0}",
                )
            else:
                matiere_enseignant = None
                st.selectbox(
                    "Vos matières dispensées dans cette classe",
                    ["Aucune matière assignée pour cette classe"],
                    disabled=True,
                    key=f"ens_matiere_select_empty_{scope_key}",
                )
        st.markdown("</div>", unsafe_allow_html=True)

        if not classe_obj or not matiere_enseignant:
            st.info(
                f"ℹ️ Aucune matière assignée pour la classe **{classe_enseignant}**."
            )
            return

        matieres_classe_db = (
            db.query(Matiere)
            .filter(Matiere.school_id == ecole_active_id, Matiere.classe_id == classe_obj.id)
            .all()
        )
        matiere_obj = next(
            (
                m
                for m in matieres_classe_db
                if normaliser_chaine(
                    m.libelle if hasattr(m, "libelle") and m.libelle else getattr(m, "nom", "")
                )
                == normaliser_chaine(matiere_enseignant)
            ),
            None,
        )

        eleves_query = db.query(Eleve).filter(
            Eleve.classe_id == classe_obj.id, Eleve.school_id == ecole_active_id
        )
        if hasattr(Eleve, "deleted_at"):
            eleves_query = eleves_query.filter(Eleve.deleted_at.is_(None))
        eleves = eleves_query.order_by(Eleve.nom).all()

        (
            tab_cahier,
            tab_notes,
            tab_appel,
            tab_charge,
            tab_edt,
            tab_eval,
        ) = st.tabs(
            [
                "📖 Cahier de Texte",
                "📝 Saisie des Notes",
                "📋 Feuille d'Appel",
                "📊 Horaires & Reste à faire",
                "📅 Emploi du Temps",
                "📅 Planning des Évaluations",
            ]
        )

        with tab_cahier:
            st.markdown(
                f'<h4 class="tab-title">📖 Remplir le Cahier de Texte — {classe_enseignant} ({matiere_enseignant})</h4>',
                unsafe_allow_html=True,
            )
            with st.form(f"form_ens_cahier_texte_avance_{scope_key}"):
                col_c1, col_c2 = st.columns(2)
                with col_c1:
                    date_seance = st.date_input(
                        "Date de la séance",
                        value=datetime.now().date(),
                        key=f"ens_date_cours_{scope_key}",
                    )
                with col_c2:
                    duree_seance = st.selectbox(
                        "Durée de la séance",
                        ["1 heure", "2 heures", "3 heures", "4 heures"],
                        key=f"ens_duree_seance_{scope_key}",
                    )

                titre_seance = st.text_input(
                    "Titre du cours ou du chapitre *",
                    placeholder="Ex: Chapitre 3 - Les équations du premier degré",
                    key=f"ens_titre_cours_{scope_key}",
                )
                contenu_seance = st.text_area(
                    "Contenu réalisé / Résumé de la leçon *",
                    placeholder="Détaillez les notions et le contenu dispensé...",
                    key=f"ens_contenu_cours_{scope_key}",
                )

                with st.expander("➕ Ajouter des remarques ou exercices (Optionnel)"):
                    difficultees = st.text_area(
                        "Difficultés rencontrées / Remarques",
                        placeholder="Observations pédagogiques particulières...",
                        key=f"ens_difficultees_{scope_key}",
                    )
                    mesures_correctives = st.text_area(
                        "Mesures correctives / Travail à faire",
                        placeholder="Exercices assignés pour la prochaine séance...",
                        key=f"ens_mesures_{scope_key}",
                    )

                submitted_cahier = st.form_submit_button(
                    "📤 Enregistrer & Transmettre à l'Inspection", type="primary"
                )

                if submitted_cahier:
                    if not titre_seance.strip() or not contenu_seance.strip():
                        st.error(
                            "⚠️ Veuillez renseigner le titre et le contenu détaillé du cours."
                        )
                    elif not classe_obj or not matiere_obj:
                        st.error("⚠️ Classe ou matière invalide.")
                    else:
                        nouvelle_entree = CahierTexte(
                            school_id=ecole_active_id,
                            cycle=getattr(classe_obj, "cycle", "Collège / Lycée"),
                            classe_id=classe_obj.id,
                            matiere_id=matiere_obj.id,
                            enseignant_id=getattr(enseignant_obj, "id", None),
                            user_id=user_id,
                            date_cours=datetime.combine(
                                date_seance, datetime.min.time()
                            ),
                            duree_seance=duree_seance,
                            titre=titre_seance.strip(),
                            contenu=contenu_seance.strip(),
                            difficultees=difficultees.strip() if difficultees else None,
                            mesures_correctives=(
                                mesures_correctives.strip() if mesures_correctives else None
                            ),
                            est_substitue=0,
                            auteur_saisie=nom_affiche_prof,
                            statut_validation="Validé",
                        )
                        db.add(nouvelle_entree)
                        db.commit()
                        st.success(
                            "✅ Entrée du cahier de texte enregistrée et transmise avec succès !"
                        )

        with tab_notes:
            st.markdown(
                f'<h4 class="tab-title">📝 Grille d\'Évaluation — {classe_enseignant} ({matiere_enseignant})</h4>',
                unsafe_allow_html=True,
            )
            if not eleves:
                st.markdown(
                    """
                    <div class="empty-state">
                        <div style="font-size: 3rem; margin-bottom: 10px;">👥</div>
                        <h4>Aucun élève trouvé</h4>
                        <p>Il n'y a actuellement aucun élève inscrit dans cette classe.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif not matiere_obj:
                st.warning(
                    "⚠️ La matière sélectionnée n'est pas rattachée à cette classe en base."
                )
            else:
                col_n1, col_n2 = st.columns(2)
                with col_n1:
                    type_evaluation = st.selectbox(
                        "Type d'évaluation",
                        ["Interro 1", "Interro 2", "Devoir 1", "Devoir 2", "Compo"],
                        key=f"ens_type_eval_{scope_key}",
                    )
                with col_n2:
                    semestre = st.selectbox(
                        "Période Académique",
                        [
                            "Semestre 1",
                            "Semestre 2",
                            "Trimestre 1",
                            "Trimestre 2",
                            "Trimestre 3",
                        ],
                        key=f"ens_semestre_notes_{scope_key}",
                    )

                with st.form(f"form_ens_notes_saisie_{scope_key}_{classe_obj.id}_{matiere_obj.id}"):
                    saisie_temp = {}
                    for e in eleves:
                        saisie_temp[e.id] = st.number_input(
                            f"👤 {e.nom} {e.prenom} (Matricule: {getattr(e, 'matricule', 'N/A')}) — Note sur 20",
                            min_value=0.0,
                            max_value=20.0,
                            value=0.0,
                            step=0.25,
                            key=f"ens_note_{scope_key}_{classe_obj.id}_{matiere_obj.id}_{e.id}",
                        )

                    submitted_notes = st.form_submit_button(
                        "💾 Synchroniser les notes avec l'administration",
                        type="primary",
                    )
                    if submitted_notes:
                        for eleve_id, valeur_note in saisie_temp.items():
                            note_obj = Note(
                                school_id=ecole_active_id,
                                eleve_id=eleve_id,
                                matiere_id=matiere_obj.id,
                                valeur=valeur_note,
                                semestre=semestre,
                                type_evaluation=type_evaluation,
                            )
                            db.add(note_obj)
                        db.commit()
                        st.success("✅ Notes synchronisées avec succès !")

        with tab_appel:
            st.markdown(
                f'<h4 class="tab-title">📋 Contrôle de Présence & Discipline — {classe_enseignant}</h4>',
                unsafe_allow_html=True,
            )
            if not eleves:
                st.markdown(
                    """
                    <div class="empty-state">
                        <div style="font-size: 3rem; margin-bottom: 10px;">📋</div>
                        <h4>Liste d'appel indisponible</h4>
                        <p>Veuillez vérifier l'inscription des élèves dans cette classe.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                date_appel = st.date_input(
                    "Date de l'appel",
                    value=datetime.now().date(),
                    key=f"ens_date_appel_{scope_key}",
                )

                with st.form(f"form_feuille_appel_enseignant_pro_{scope_key}_{classe_obj.id}"):
                    presences_saisies = {}

                    col_h1, col_h2, col_h3, col_h4 = st.columns([1, 2, 2, 2])
                    with col_h1:
                        st.markdown("**Matricule**")
                    with col_h2:
                        st.markdown("**Nom & Prénom**")
                    with col_h3:
                        st.markdown("**Statut**")
                    with col_h4:
                        st.markdown("**Précisions / Motif**")
                    st.markdown(
                        "<hr style='margin: 0.2rem 0; border-color: rgba(255,255,255,0.1);'>",
                        unsafe_allow_html=True,
                    )

                    for e in eleves:
                        col_m, col_n, col_s, col_p = st.columns([1, 2, 2, 2])
                        with col_m:
                            st.markdown(f"**{getattr(e, 'matricule', 'N/A')}**")
                        with col_n:
                            st.markdown(f"{e.nom} {e.prenom}")
                        with col_s:
                            statut = st.selectbox(
                                f"Statut {e.id}",
                                ["Présent", "Absent", "Retard", "Puni", "Exclu"],
                                key=f"ens_statut_{scope_key}_{classe_obj.id}_{e.id}",
                                label_visibility="collapsed",
                            )
                        with col_p:
                            motif = st.text_input(
                                f"Motif {e.id}",
                                placeholder="—",
                                key=f"ens_motif_{scope_key}_{classe_obj.id}_{e.id}",
                                label_visibility="collapsed",
                            )
                        presences_saisies[e.id] = (statut, motif)
                        st.markdown(
                            "<hr style='margin: 0.1rem 0; border-color: rgba(255,255,255,0.03);'>",
                            unsafe_allow_html=True,
                        )

                    submit_appel = st.form_submit_button(
                        "📤 Valider et transmettre l'appel à la vie scolaire",
                        type="primary",
                        use_container_width=True,
                    )

                    if submit_appel:
                        for eleve_id, (statut_choisi, precision_str) in presences_saisies.items():
                            statut_final = statut_choisi
                            if (
                                precision_str
                                and precision_str.strip()
                                and precision_str != "—"
                            ):
                                statut_final = f"{statut_choisi} ({precision_str.strip()})"

                            presence_obj = Presence(
                                school_id=ecole_active_id,
                                eleve_id=eleve_id,
                                date=date_appel,
                                statut=statut_final,
                                motif=(
                                    precision_str.strip()
                                    if precision_str and precision_str != "—"
                                    else None
                                ),
                            )
                            db.add(presence_obj)
                        db.commit()
                        st.success(
                            "✅ Feuille d'appel et de discipline validée et transmise avec succès !"
                        )

        with tab_charge:
            st.markdown(
                f'<h4 class="tab-title">📊 Progression et Heures — {matiere_enseignant} ({classe_enseignant})</h4>',
                unsafe_allow_html=True,
            )

            if classe_obj and matiere_obj:
                programmes_ecole = (
                    db.query(Programme)
                    .filter(Programme.school_id == ecole_active_id)
                    .all()
                )
                mat_lib = (
                    matiere_obj.libelle
                    if hasattr(matiere_obj, "libelle") and matiere_obj.libelle
                    else getattr(matiere_obj, "nom", "Matière")
                )
                mat_norm = normaliser_chaine(mat_lib)

                volume_prevu = 0.0
                for attr_v in [
                    "volume_horaire",
                    "volume",
                    "heures",
                    "masse_horaire",
                    "duree",
                    "volume_hebdo",
                ]:
                    val = getattr(matiere_obj, attr_v, None)
                    if val is not None:
                        try:
                            v_f = float(val)
                            if v_f > 0:
                                volume_prevu = v_f
                                break
                        except Exception:
                            pass

                if volume_prevu == 0.0:
                    for p in programmes_ecole:
                        p_nom = normaliser_chaine(
                            getattr(p, "nom_matiere", getattr(p, "matiere", ""))
                        )
                        if p_nom == mat_norm and getattr(p, "volume_horaire", None):
                            try:
                                volume_prevu = float(p.volume_horaire)
                                break
                            except Exception:
                                pass

                volume_total_prevu = volume_prevu

                cahier_q = db.query(CahierTexte).filter(
                    CahierTexte.school_id == ecole_active_id,
                    CahierTexte.classe_id == classe_obj.id,
                )
                if hasattr(CahierTexte, "deleted_at"):
                    cahier_q = cahier_q.filter(CahierTexte.deleted_at.is_(None))
                tances_entrees = cahier_q.all()

                toutes_matieres_ecole = (
                    db.query(Matiere)
                    .filter(Matiere.school_id == ecole_active_id)
                    .all()
                )
                matieres_ref = {
                    m.id: normaliser_chaine(
                        m.libelle
                        if hasattr(m, "libelle") and m.libelle
                        else getattr(m, "nom", "")
                    )
                    for m in toutes_matieres_ecole
                }

                seances_mat = []
                for e in tances_entrees:
                    e_mat_id = getattr(e, "matiere_id", None)
                    e_mat_norm = matieres_ref.get(e_mat_id, "")
                    if not e_mat_norm:
                        e_mat_norm = normaliser_chaine(
                            getattr(e, "matiere", "") or getattr(e, "nom_matiere", "")
                        )
                    if e_mat_id == matiere_obj.id or (mat_norm and e_mat_norm == mat_norm):
                        seances_mat.append(e)

                volume_dispense = sum(
                    _extraire_duree_heures(seance) for seance in seances_mat
                )

                reste_a_recouvrer = max(0.0, volume_total_prevu - volume_dispense)
                progression_pct = min(
                    100,
                    int((volume_dispense / volume_total_prevu) * 100)
                    if volume_total_prevu > 0
                    else 0,
                )

                col_h1, col_h2, col_h3 = st.columns(3)
                with col_h1:
                    st.metric("Volume Horaire Dispensé", f"{volume_dispense:g}h")
                with col_h2:
                    st.metric("Volume Total Annuel Prévu", f"{volume_total_prevu:g}h")
                with col_h3:
                    st.metric("Reste à Faire", f"{reste_a_recouvrer:g}h")

                st.progress(
                    max(0.0, min(1.0, progression_pct / 100.0)),
                    text=f"Progression globale du programme : {progression_pct}%",
                )
            else:
                st.info("Veuillez sélectionner une classe et une matière valides.")

        with tab_edt:
            st.markdown(
                f'<h4 class="tab-title">📅 Emploi du Temps — Matière : {matiere_enseignant} (Classe : {classe_enseignant})</h4>',
                unsafe_allow_html=True,
            )

            query_edt_classe = (
                db.query(EmploiDuTemps)
                .filter(EmploiDuTemps.school_id == ecole_active_id)
                .all()
            )

            mat_norm_cible = normaliser_chaine(matiere_enseignant)
            classe_norm_cible = normaliser_chaine(classe_enseignant)

            edt_prof_exclusif = {}
            jours_presents = set()
            heures_presents = set()

            for item in query_edt_classe:
                item_classe_norm = normaliser_chaine(getattr(item, "classe", ""))
                item_classe_id = getattr(item, "classe_id", None)
                if item_classe_id != classe_obj.id and item_classe_norm != classe_norm_cible:
                    continue

                item_mat_norm = normaliser_chaine(
                    getattr(item, "matiere", "") or getattr(item, "nom_matiere", "")
                )
                if not acces_global and mat_norm_cible and item_mat_norm != mat_norm_cible:
                    continue

                jour = str(getattr(item, "jour", "") or "").strip().capitalize()
                heure = str(
                    getattr(item, "creneau", "")
                    or getattr(item, "heure", "")
                    or getattr(item, "horaire", "")
                    or ""
                ).strip()
                if jour and heure:
                    jours_presents.add(jour)
                    heures_presents.add(heure)
                    lib_cell = str(getattr(item, "matiere", "") or matiere_enseignant).strip()
                    salle_val = getattr(item, "salle", None)
                    if salle_val:
                        lib_cell = f"{lib_cell} ({salle_val})"
                    edt_prof_exclusif.setdefault((heure, jour), []).append(lib_cell)

            if not edt_prof_exclusif:
                st.info(
                    "Aucun créneau d'emploi du temps enregistré pour cette sélection."
                )
            else:
                jours_ord = [j for j in JOURS_EDT if j in jours_presents] + sorted(
                    list(jours_presents - set(JOURS_EDT))
                )
                heures_ord = sorted(list(heures_presents))
                rows_edt = []
                for h in heures_ord:
                    row = {"Horaire": h}
                    for j in jours_ord:
                        row[j] = " / ".join(edt_prof_exclusif.get((h, j), []))
                    rows_edt.append(row)
                st.dataframe(pd.DataFrame(rows_edt), use_container_width=True, hide_index=True)

        with tab_eval:
            st.markdown(
                f'<h4 class="tab-title">📅 Planning des Évaluations — {classe_enseignant}</h4>',
                unsafe_allow_html=True,
            )

            eval_q = db.query(Evaluation).filter(
                Evaluation.school_id == ecole_active_id,
                Evaluation.classe_id == classe_obj.id,
            )
            if hasattr(Evaluation, "date_evaluation"):
                eval_q = eval_q.order_by(Evaluation.date_evaluation)
            evaluations_classe = eval_q.all()

            if not evaluations_classe:
                st.info(
                    f"Aucune évaluation planifiée pour la classe **{classe_enseignant}**."
                )
            else:
                matieres_ref_eval = {
                    m.id: (
                        m.libelle
                        if hasattr(m, "libelle") and m.libelle
                        else getattr(m, "nom", "Matière")
                    )
                    for m in matieres_classe_db
                }
                rows_eval = []
                for ev in evaluations_classe:
                    date_ev = getattr(ev, "date_evaluation", None)
                    date_str = (
                        date_ev.strftime("%d/%m/%Y")
                        if hasattr(date_ev, "strftime")
                        else str(date_ev or "—")
                    )
                    mat_nom = (
                        getattr(ev, "intitule", None)
                        or matieres_ref_eval.get(getattr(ev, "matiere_id", None))
                        or "Évaluation"
                    )
                    rows_eval.append(
                        {
                            "Date": date_str,
                            "Horaire": f"{getattr(ev, 'heure_debut', '')} - {getattr(ev, 'heure_fin', '')}".strip(" -"),
                            "Matière / Intitulé": mat_nom,
                            "Semestre": getattr(ev, "semestre", "—"),
                            "Statut": getattr(ev, "statut", "—"),
                        }
                    )
                st.dataframe(pd.DataFrame(rows_eval), use_container_width=True, hide_index=True)

    finally:
        db.close()


run = afficher_espace_enseignants