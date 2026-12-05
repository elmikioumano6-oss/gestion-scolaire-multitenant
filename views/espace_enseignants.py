from datetime import datetime
import unicodedata
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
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


def _resoudre_enseignant_connecte(db, ecole_active_id, username, user_role):
    """Retourne (enseignant_obj, acces_global_admin)."""
    user_obj = (
        db.query(User)
        .filter(User.school_id == ecole_active_id, User.username == username)
        .first()
        if username
        else None
    )
    if not user_obj and username:
        user_obj = db.query(User).filter(User.username == username).first()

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

    is_admin_role = user_role in ROLES_ADMIN_VUE_GLOBALE
    if is_admin_role and enseignant_obj is None:
        return None, True
    return enseignant_obj, False


def _filtrer_classes_enseignant(toutes_classes_ecole, enseignant_obj, db=None):
    """Retourne uniquement les classes attribuées à l'enseignant (jamais toutes les classes par défaut)."""
    if not enseignant_obj:
        return []

    classes_retenues = []
    ids_retenus = set()

    # 1. Relation directe ou table d'association si présente
    for attr_rel in ("classes", "classes_list"):
        rel_val = getattr(enseignant_obj, attr_rel, None)
        if isinstance(rel_val, list):
            for c_item in rel_val:
                if hasattr(c_item, "id") and c_item.id not in ids_retenus:
                    if getattr(c_item, "deleted_at", None) is None:
                        classes_retenues.append(c_item)
                        ids_retenus.add(c_item.id)

    # 2. Libellés normalisés dans classes_attribuees / classes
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


def get_matieres_classe_strict(classe_obj, ecole_active_id, db, enseignant_obj=None, acces_global=False):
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
            return sorted(list(set(filtrees)))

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
    is_super_admin = st.session_state.get("is_super_admin", False)
    user_role = str(st.session_state.get("role", "enseignant")).lower()
    username = st.session_state.get("username", "enseignant")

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

        enseignant_obj, acces_global = _resoudre_enseignant_connecte(
            db, ecole_active_id, username, user_role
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
                key="ens_classe_select",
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
                    key="ens_matiere_select",
                )
            else:
                matiere_enseignant = None
                st.selectbox(
                    "Vos matières dispensées dans cette classe",
                    ["Aucune matière assignée pour cette classe"],
                    disabled=True,
                    key="ens_matiere_select_empty",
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
            with st.form("form_ens_cahier_texte_avance"):
                col_c1, col_c2 = st.columns(2)
                with col_c1:
                    date_seance = st.date_input(
                        "Date de la séance",
                        value=datetime.now().date(),
                        key="ens_date_cours",
                    )
                with col_c2:
                    duree_seance = st.selectbox(
                        "Durée de la séance",
                        ["1 heure", "2 heures", "3 heures", "4 heures"],
                        key="ens_duree_seance",
                    )

                titre_seance = st.text_input(
                    "Titre du cours ou du chapitre *",
                    placeholder="Ex: Chapitre 3 - Les équations du premier degré",
                    key="ens_titre_cours",
                )
                contenu_seance = st.text_area(
                    "Contenu réalisé / Résumé de la leçon *",
                    placeholder="Détaillez les notions et le contenu dispensé...",
                    key="ens_contenu_cours",
                )

                with st.expander("➕ Ajouter des remarques ou exercices (Optionnel)"):
                    difficultees = st.text_area(
                        "Difficultés rencontrées / Remarques",
                        placeholder="Observations pédagogiques particulières...",
                        key="ens_difficultees",
                    )
                    mesures_correctives = st.text_area(
                        "Mesures correctives / Travail à faire",
                        placeholder="Exercices assignés pour la prochaine séance...",
                        key="ens_mesures",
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
                            user_id=st.session_state.get("user_id"),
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
                        key="ens_type_eval",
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
                        key="ens_semestre_notes",
                    )

                with st.form("form_ens_notes_saisie"):
                    saisie_temp = {}
                    for e in eleves:
                        saisie_temp[e.id] = st.number_input(
                            f"👤 {e.nom} {e.prenom} (Matricule: {getattr(e, 'matricule', 'N/A')}) — Note sur 20",
                            min_value=0.0,
                            max_value=20.0,
                            value=0.0,
                            step=0.25,
                            key=f"ens_note_{classe_obj.id}_{matiere_obj.id}_{e.id}",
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
                    key="ens_date_appel",
                )

                with st.form("form_feuille_appel_enseignant_pro"):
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
                                key=f"ens_statut_{classe_obj.id}_{e.id}",
                                label_visibility="collapsed",
                            )
                        with col_p:
                            motif = st.text_input(
                                f"Motif {e.id}",
                                placeholder="—",
                                key=f"ens_motif_{classe_obj.id}_{e.id}",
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
                tances_entrees = (
                    db.query(CahierTexte)
                    .filter(
                        CahierTexte.school_id == ecole_active_id,
                        CahierTexte.classe_id == classe_obj.id,
                    )
                    .all()
                )

                seances_mat = []
                for e in tances_entrees:
                    if getattr(e, "matiere_id", None) == matiere_obj.id:
                        seances_mat.append(e)

                volume_dispense = 0.0
                for seance in seances_mat:
                    duree_val = float(getattr(seance, "duree", 0.0) or 0.0)
                    if duree_val > 0:
                        volume_dispense += duree_val
                    else:
                        d_str = str(getattr(seance, "duree_seance", "1 heure"))
                        try:
                            chiffre = float("".join(filter(str.isdigit, d_str)) or 1)
                            volume_dispense += chiffre
                        except Exception:
                            volume_dispense += 1.0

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
                if item_classe_norm == classe_norm_cible:
                    item_mat_str = str(getattr(item, "matiere", "")).strip()
                    item_mat_norm = normaliser_chaine(item_mat_str)

                    if item_mat_norm == mat_norm_cible:
                        j = getattr(item, "jour", "Lundi")
                        h = getattr(item, "heure", "08h00 - 09h00")
                        edt_prof_exclusif[(j, h)] = item
                        jours_presents.add(j)
                        heures_presents.add(h)

            if not edt_prof_exclusif:
                st.info(
                    f"ℹ️ Aucun créneau horaire n'est planifié pour la matière **{matiere_enseignant}** dans la classe de **{classe_enseignant}**."
                )
            else:
                ordre_jours = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]
                jours_actifs = [j for j in ordre_jours if j in jours_presents]

                creneaux_ordre = [
                    "08h00 - 09h00",
                    "09h00 - 10h00",
                    "10h00 - 11h00",
                    "11h30 - 12h30",
                    "12h30 - 13h30",
                    "13h30 - 14h30",
                ]
                heures_actives = [h for h in creneaux_ordre if h in heures_presents]
                if not heures_actives:
                    heures_actives = sorted(list(heures_presents))

                headers_html = "<th>Jour</th>" + "".join(
                    [f"<th>{h}</th>" for h in heures_actives]
                )

                lignes_tbody_ens = ""
                for j in jours_actifs:
                    lignes_tbody_ens += f"<tr><td>{j}</td>"
                    for h in heures_actives:
                        match_c = edt_prof_exclusif.get((j, h))
                        if match_c:
                            contact_str = (
                                f"<br><span style='font-size: 0.7rem; color: #60a5fa;'>📞 {match_c.contact}</span>"
                                if hasattr(match_c, "contact") and match_c.contact
                                else ""
                            )
                            prof_str = (
                                f"<br><span style='font-size: 0.75rem; color: #94a3b8;'>👨‍🏫 {match_c.enseignant}</span>"
                                if (hasattr(match_c, "enseignant") and match_c.enseignant)
                                else ""
                            )
                            lignes_html_cell = f"""
                            <td>
                                <div style="color: #34d399; font-weight: 700; font-size: 0.85rem; margin-bottom: 3px;">📖 {match_c.matiere}</div>
                                {prof_str}
                                {contact_str}
                            </td>
                            """
                            lignes_tbody_ens += lignes_html_cell
                        else:
                            lignes_tbody_ens += "<td>—</td>"
                    lignes_tbody_ens += "</tr>"

                html_table_ens = (
                    """
                <!DOCTYPE html>
                <html>
                <head>
                <meta charset="utf-8">
                <style>
                    body {
                        background-color: #0e1117;
                        color: #f3f4f6;
                        font-family: sans-serif;
                        margin: 0;
                        padding: 0;
                    }
                    .edt-container {
                        background-color: #0e1117;
                        padding: 0.5rem;
                        border-radius: 12px;
                        border: 1px solid rgba(255, 255, 255, 0.1);
                    }
                    .styled-table {
                        width: 100%;
                        border-collapse: collapse;
                        border-radius: 8px;
                        overflow: hidden;
                        border: 1px solid #2d3748;
                    }
                    .styled-table th {
                        background-color: #1a202c;
                        color: #e2e8f0;
                        text-align: center;
                        padding: 12px 8px;
                        font-size: 0.85rem;
                        border-bottom: 2px solid #4a5568;
                    }
                    .styled-table td {
                        background-color: #111827;
                        color: #cbd5e0;
                        text-align: center;
                        padding: 12px 8px;
                        font-size: 0.80rem;
                        border-bottom: 1px solid #1f2937;
                        border-right: 1px solid #1f2937;
                        vertical-align: middle;
                        height: 65px;
                        word-break: break-word;
                    }
                    .styled-table td:first-child {
                        font-weight: 600;
                        color: #60a5fa;
                        background-color: #161e2e;
                        width: 110px;
                    }
                </style>
                </head>
                <body>
                <div class="edt-container">
                    <table class="styled-table">
                        <thead>
                            <tr>
                                """
                    + headers_html
                    + """
                            </tr>
                        </thead>
                        <tbody>
                            """
                    + lignes_tbody_ens
                    + """
                        </tbody>
                    </table>
                </div>
                </body>
                </html>
                """
                )
                components.html(html_table_ens, height=250, scrolling=True)

        with tab_eval:
            st.markdown(
                f'<h4 class="tab-title">📅 Planning Officiel des Évaluations — Classe : {classe_enseignant} ({matiere_enseignant})</h4>',
                unsafe_allow_html=True,
            )
            st.markdown(
                "Consultez ci-dessous les devoirs et compositions programmés pour votre classe et votre matière."
            )

            if classe_obj:
                mat_norm_cible = normaliser_chaine(matiere_enseignant)
                data_evals = []
                seen_evals = set()

                evals_brutes = (
                    db.query(Evaluation)
                    .filter(
                        Evaluation.school_id == ecole_active_id,
                        Evaluation.classe_id == classe_obj.id,
                    )
                    .order_by(Evaluation.date_evaluation)
                    .all()
                )

                for ev in evals_brutes:
                    correspond = False
                    if matiere_obj and getattr(ev, "matiere_id", None) == matiere_obj.id:
                        correspond = True
                    else:
                        ev_mat_txt = getattr(
                            ev,
                            "intitule",
                            getattr(
                                ev, "matiere", getattr(ev, "nom_matiere", "")
                            ),
                        )
                        m_norm_ev = normaliser_chaine(ev_mat_txt)
                        if ev_mat_txt and m_norm_ev == mat_norm_cible:
                            correspond = True

                    if correspond:
                        date_ev_str = (
                            ev.date_evaluation.strftime("%d/%m/%Y")
                            if ev.date_evaluation
                            else "23/11/2026"
                        )
                        horaire_ev_str = (
                            f"{ev.heure_debut} - {ev.heure_fin}"
                            if hasattr(ev, "heure_debut") and ev.heure_debut
                            else "08h00 - 10h00"
                        )

                        cle_unique = (date_ev_str, horaire_ev_str, matiere_enseignant)
                        if cle_unique in seen_evals:
                            continue
                        seen_evals.add(cle_unique)

                        duree_str = "2h"
                        if (
                            hasattr(ev, "heure_debut")
                            and hasattr(ev, "heure_fin")
                            and ev.heure_debut
                            and ev.heure_fin
                        ):
                            try:
                                t1 = datetime.strptime(
                                    str(ev.heure_debut).strip(), "%H:%M"
                                )
                                t2 = datetime.strptime(
                                    str(ev.heure_fin).strip(), "%H:%M"
                                )
                                diff = t2 - t1
                                heures = diff.seconds // 3600
                                minutes = (diff.seconds % 3600) // 60
                                duree_str = (
                                    f"{heures}h{minutes:02d}"
                                    if minutes > 0
                                    else f"{heures}h"
                                )
                            except Exception:
                                duree_str = f"{ev.heure_debut} - {ev.heure_fin}"

                        data_evals.append(
                            {
                                "Semestre": getattr(ev, "semestre", "Semestre 1"),
                                "Type d'Examen": getattr(
                                    ev, "type_evaluation", "Devoir"
                                ),
                                "Date": date_ev_str,
                                "Horaire": horaire_ev_str,
                                "Durée": duree_str,
                                "Matière": matiere_enseignant,
                                "Salle": getattr(ev, "salle", "Salle Principale"),
                            }
                        )

                if data_evals:
                    st.dataframe(pd.DataFrame(data_evals), use_container_width=True)
                else:
                    st.info(
                        f"ℹ️ Aucun planning d'évaluation n'a été publié pour la matière **{matiere_enseignant}** dans la classe de **{classe_enseignant}**."
                    )
            else:
                st.warning("Veuillez sélectionner une classe valide.")

    except Exception as e:
        st.error(
            f"⚠️ Une erreur est survenue lors du chargement de l'espace enseignant : {e}"
        )
    finally:
        db.close()


afficher_enseignants = afficher_espace_enseignants
afficher_espace_enseignant = afficher_espace_enseignants
run = afficher_espace_enseignants