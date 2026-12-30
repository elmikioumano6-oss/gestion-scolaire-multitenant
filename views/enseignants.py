import json
import unicodedata
from datetime import datetime
import pandas as pd
import streamlit as st
from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import Classe, Enseignant, Matiere, School, User

SYNONYMES_MATIERES = {
    "sciences physiques": "physique chimie",
    "physique chimie": "physique chimie",
    "svt": "science de la vie et de la terre",
    "science de la vie et de la terre": "science de la vie et de la terre",
    "eps": "eps",
    "education physique": "eps",
    "education physique et sportive": "eps",
    "economie familiale": "economie familiale et sociale",
    "economie familiale et sociale": "economie familiale et sociale",
    "economie familiale sociale": "economie familiale et sociale",
    "histoire geographie": "histoire geographie",
    "histoire-geographie": "histoire geographie",
    "education civique": "education civique et morale",
    "education civique et morale": "education civique et morale",
    "education civique morale": "education civique et morale",
    "conduite": "conduite",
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


def extraire_affectations_par_classe(prof, classes_list, matieres_globales):
    """Récupère un dictionnaire {classe_libelle: [matieres...]} propre à chaque classe."""
    resultat = {cls: [] for cls in classes_list}

    # 1. Si un champ JSON/dict existe sur le modèle Enseignant
    for attr_json in ("matieres_par_classe", "affectations_classes", "detail_matieres"):
        raw_json = getattr(prof, attr_json, None)
        if raw_json:
            try:
                data = json.loads(raw_json) if isinstance(raw_json, str) else dict(raw_json)
                if isinstance(data, dict):
                    for cls in classes_list:
                        mats_cls = data.get(cls) or data.get(cls.strip()) or []
                        if isinstance(mats_cls, str):
                            mats_cls = [m.strip() for m in mats_cls.split(",") if m.strip()]
                        resultat[cls] = [str(m).strip().title() for m in mats_cls if str(m).strip()]
                    if any(resultat.values()):
                        return resultat
            except Exception:
                pass

    # 2. Sinon, vérifier si matieres_attribuees contient un encodage 'Classe: Mat1, Mat2 | Classe2: Mat3'
    raw_str = str(getattr(prof, "matieres_attribuees", None) or getattr(prof, "matieres", None) or "").strip()
    if "|" in raw_str and ":" in raw_str:
        for segment in raw_str.split("|"):
            if ":" in segment:
                cls_part, mats_part = segment.split(":", 1)
                cls_clean = cls_part.strip()
                if cls_clean in resultat:
                    resultat[cls_clean] = [
                        m.strip().title() for m in mats_part.split(",") if m.strip()
                    ]
        if any(resultat.values()):
            return resultat

    # 3. Repli initial uniquement si aucune précision par classe n'a encore été enregistrée
    for cls in classes_list:
        resultat[cls] = list(matieres_globales)
    return resultat


def formater_stockage_affectations(affectations_par_classe, classes_list):
    """Formate les affectations par classe en une chaîne lisible et réversible."""
    parties = []
    for cls in classes_list:
        mats = affectations_par_classe.get(cls, [])
        if mats:
            parties.append(f"{cls}: {', '.join(mats)}")
    return " | ".join(parties) if parties else "Aucune"


def get_matieres_dynamiques(selected_classes_labels, classes_cycle, ecole_active_id, cycle_en_cours, db):
    m_brutes = []
    try:
        ids_classes_cycle = [c.id for c in classes_cycle if c.id]
        if not ids_classes_cycle:
            return []

        if selected_classes_labels:
            ids_cibles = [
                c.id
                for c in classes_cycle
                if c.libelle and c.libelle.strip() in selected_classes_labels
            ]
        else:
            ids_cibles = ids_classes_cycle

        if ids_cibles and hasattr(Matiere, "classe_id"):
            mat_q = db.query(Matiere).filter(Matiere.classe_id.in_(ids_cibles))
            if hasattr(Matiere, "school_id"):
                mat_q = mat_q.filter(Matiere.school_id == ecole_active_id)
            if hasattr(Matiere, "deleted_at"):
                mat_q = mat_q.filter(Matiere.deleted_at.is_(None))
            m_brutes = mat_q.all()
    except Exception:
        m_brutes = []

    if not m_brutes:
        try:
            mat_q_all = db.query(Matiere).filter(Matiere.school_id == ecole_active_id)
            if hasattr(Matiere, "deleted_at"):
                mat_q_all = mat_q_all.filter(Matiere.deleted_at.is_(None))
            m_brutes = mat_q_all.all()
        except Exception:
            m_brutes = []

    m_dict = {}
    cycle_actuel_lower = str(cycle_en_cours).lower()

    for m in m_brutes:
        n_brut = m.libelle if hasattr(m, "libelle") and m.libelle else getattr(m, "nom", "Matière")
        n_key = normaliser_chaine(n_brut)

        if "collège" in cycle_actuel_lower or "college" in cycle_actuel_lower:
            if "philosophie" in n_key or "philo" in n_key:
                continue

        if n_key and n_key not in m_dict:
            m_dict[n_key] = m

    return sorted(
        [
            (m.libelle if hasattr(m, "libelle") and m.libelle else getattr(m, "nom", "Matière")).title()
            for m in m_dict.values()
        ]
    )


def afficher_enseignants():
    st.subheader("👥 Gestion du Corps Professoral & Enseignants")
    st.markdown("Suivi, administration et affectations pédagogiques ciblées des enseignants.")
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)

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
    finally:
        db.close()

    cycle_en_cours = st.session_state.get("cycle_actif", "Collège")

    if not school_id and not is_super_admin:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    db = SessionLocal()
    try:
        classes_query = db.query(Classe).filter(Classe.school_id == ecole_active_id)
        if hasattr(Classe, "deleted_at"):
            classes_query = classes_query.filter(Classe.deleted_at.is_(None))
        classes_cycle = classes_query.all()
        noms_classes = sorted(list(set([c.libelle.strip() for c in classes_cycle if c.libelle])))

        tab_liste, tab_ajout = st.tabs(["📋 Liste des Enseignants", "➕ Enregistrer un Enseignant"])

        with tab_liste:
            st.markdown(f"### Enseignants Actifs — **{school_name}**")
            ens_query = db.query(Enseignant).filter(Enseignant.school_id == ecole_active_id)
            if hasattr(Enseignant, "deleted_at"):
                ens_query = ens_query.filter(Enseignant.deleted_at.is_(None))
            enseignants = ens_query.all()

            if not enseignants:
                st.info("Aucun enseignant actif enregistré pour cet établissement.")
            else:
                cols = st.columns([1.5, 1.5, 2, 2, 2])
                cols[0].markdown("**Nom & Prénom**")
                cols[1].markdown("**Contact**")
                cols[2].markdown("**Classes**")
                cols[3].markdown("**Matières**")
                cols[4].markdown("**Actions**")
                st.markdown("---")

                for prof in enseignants:
                    c = st.columns([1.5, 1.5, 2, 2, 2])
                    c[0].write(f"**{prof.nom}** {prof.prenom}")
                    c[1].write(f"📞 {prof.telephone or 'N/D'}\n📧 {getattr(prof, 'email', 'N/D')}")
                    c[2].write(
                        getattr(prof, "classes_attribuees", getattr(prof, "classes", "Aucune"))
                    )
                    mat_aff = getattr(
                        prof, "matieres_attribuees", getattr(prof, "matieres", "Aucune")
                    )
                    if mat_aff and "|" in str(mat_aff) and ":" in str(mat_aff):
                        mats_uniques = []
                        for seg in str(mat_aff).split("|"):
                            if ":" in seg:
                                for m in seg.split(":", 1)[1].split(","):
                                    m_c = m.strip()
                                    if m_c and m_c not in mats_uniques:
                                        mats_uniques.append(m_c)
                        c[3].write(", ".join(mats_uniques) if mats_uniques else "Aucune")
                    else:
                        c[3].write(mat_aff)

                    btn_col1, btn_col2 = c[4].columns(2)
                    with btn_col1:
                        if st.button("✏️", key=f"edit_prof_{prof.id}", help="Modifier"):
                            st.session_state[f"editing_prof_{prof.id}"] = True
                            for k in list(st.session_state.keys()):
                                if str(k).startswith(f"edit_mats_cls_{prof.id}_"):
                                    del st.session_state[k]
                    with btn_col2:
                        if st.button("🗑️", key=f"del_prof_{prof.id}", help="Supprimer"):
                            st.session_state[f"deleting_prof_{prof.id}"] = True

                    if st.session_state.get(f"deleting_prof_{prof.id}", False):
                        st.warning(
                            f"Voulez-vous vraiment archiver ou supprimer **{prof.nom} {prof.prenom}** ?"
                        )
                        col_conf1, col_conf2 = st.columns(2)
                        with col_conf1:
                            if st.button(
                                "Confirmer", key=f"confirm_del_prof_{prof.id}", type="primary"
                            ):
                                try:
                                    compte_lie = (
                                        db.query(User)
                                        .filter(User.enseignant_id == prof.id)
                                        .first()
                                    )
                                    if compte_lie:
                                        db.delete(compte_lie)

                                    if hasattr(prof, "deleted_at"):
                                        prof.deleted_at = datetime.now()
                                    else:
                                        db.delete(prof)
                                    db.commit()
                                    st.success("Enseignant et son compte associé traités avec succès !")
                                    st.session_state[f"deleting_prof_{prof.id}"] = False
                                    st.rerun()
                                except Exception as err:
                                    db.rollback()
                                    st.error(f"Erreur lors de la suppression : {err}")
                        with col_conf2:
                            if st.button("Annuler", key=f"cancel_del_prof_{prof.id}"):
                                st.session_state[f"deleting_prof_{prof.id}"] = False
                                st.rerun()

                    if st.session_state.get(f"editing_prof_{prof.id}", False):
                        st.markdown(f"**Modification : {prof.nom} {prof.prenom}**")

                        col_edit1, col_edit2 = st.columns(2)
                        with col_edit1:
                            new_nom = st.text_input(
                                "Nom", value=prof.nom, key=f"edit_nom_{prof.id}"
                            )
                            new_email = st.text_input(
                                "Email",
                                value=getattr(prof, "email", "") or "",
                                key=f"edit_email_{prof.id}",
                            )
                        with col_edit2:
                            new_prenom = st.text_input(
                                "Prénom", value=prof.prenom, key=f"edit_prenom_{prof.id}"
                            )
                            new_tel = st.text_input(
                                "Téléphone", value=prof.telephone or "", key=f"edit_tel_{prof.id}"
                            )

                        classes_str_actuelle = (
                            getattr(
                                prof,
                                "classes_attribuees",
                                getattr(prof, "classes", ""),
                            )
                            or ""
                        )
                        current_classes = [
                            c.strip() for c in classes_str_actuelle.split(",") if c.strip()
                        ]

                        opt_classes = sorted(list(set(noms_classes + current_classes)))
                        new_classes = st.multiselect(
                            "Classes tenues",
                            options=opt_classes,
                            default=[c for c in current_classes if c in opt_classes],
                            key=f"edit_cls_{prof.id}",
                        )

                        st.markdown("##### 🔗 Précision des matières par classe")

                        matieres_str_actuelle = (
                            getattr(
                                prof,
                                "matieres_attribuees",
                                getattr(prof, "matieres", ""),
                            )
                            or ""
                        )
                        current_matieres_list = []
                        if "|" in matieres_str_actuelle and ":" in matieres_str_actuelle:
                            for seg in matieres_str_actuelle.split("|"):
                                if ":" in seg:
                                    for m in seg.split(":", 1)[1].split(","):
                                        if m.strip() and m.strip().title() not in current_matieres_list:
                                            current_matieres_list.append(m.strip().title())
                        else:
                            current_matieres_list = [
                                m.strip().title()
                                for m in matieres_str_actuelle.split(",")
                                if m.strip()
                            ]

                        detail_existant = extraire_affectations_par_classe(
                            prof, new_classes, current_matieres_list
                        )
                        affectations_detaillees = {}

                        for cls in new_classes:
                            mats_dispo_cls = get_matieres_dynamiques(
                                [cls], classes_cycle, ecole_active_id, cycle_en_cours, db
                            )
                            default_mats = [
                                m for m in detail_existant.get(cls, []) if m in mats_dispo_cls
                            ]
                            widget_key = f"edit_mats_cls_{prof.id}_{cls}"
                            if widget_key not in st.session_state:
                                st.session_state[widget_key] = default_mats

                            mats_choisies = st.multiselect(
                                f"Matières enseignées par le professeur en **{cls}**",
                                options=mats_dispo_cls,
                                key=widget_key,
                            )
                            affectations_detaillees[cls] = mats_choisies

                        col_btn1, col_btn2 = st.columns(2)
                        with col_btn1:
                            submit_edit = st.button(
                                "💾 Enregistrer", type="primary", key=f"save_edit_{prof.id}"
                            )
                        with col_btn2:
                            cancel_edit = st.button("Annuler", key=f"cancel_edit_{prof.id}")

                        if submit_edit:
                            prof.nom = new_nom.upper()
                            prof.prenom = new_prenom
                            prof.telephone = new_tel
                            if hasattr(prof, "email"):
                                prof.email = new_email

                            str_classes_new = ", ".join(new_classes) if new_classes else "Aucune"
                            toutes_mats_apres = []
                            for mats in affectations_detaillees.values():
                                for m in mats:
                                    if m not in toutes_mats_apres:
                                        toutes_mats_apres.append(m)

                            str_matieres_globales = (
                                ", ".join(toutes_mats_apres) if toutes_mats_apres else "Aucune"
                            )
                            str_detail_stockage = formater_stockage_affectations(
                                affectations_detaillees, new_classes
                            )

                            if hasattr(prof, "classes_attribuees"):
                                prof.classes_attribuees = str_classes_new
                            if hasattr(prof, "classes"):
                                prof.classes = str_classes_new

                            for attr_json in (
                                "matieres_par_classe",
                                "affectations_classes",
                                "detail_matieres",
                            ):
                                if hasattr(prof, attr_json):
                                    setattr(
                                        prof,
                                        attr_json,
                                        json.dumps(affectations_detaillees, ensure_ascii=False),
                                    )

                            if hasattr(prof, "matieres_attribuees"):
                                prof.matieres_attribuees = (
                                    str_detail_stockage
                                    if str_detail_stockage != "Aucune"
                                    else str_matieres_globales
                                )
                            if hasattr(prof, "matieres"):
                                prof.matieres = str_matieres_globales

                            db.commit()
                            st.success("Mis à jour avec succès !")
                            st.session_state[f"editing_prof_{prof.id}"] = False
                            for k in list(st.session_state.keys()):
                                if str(k).startswith(f"edit_mats_cls_{prof.id}_"):
                                    del st.session_state[k]
                            st.rerun()

                        if cancel_edit:
                            st.session_state[f"editing_prof_{prof.id}"] = False
                            for k in list(st.session_state.keys()):
                                if str(k).startswith(f"edit_mats_cls_{prof.id}_"):
                                    del st.session_state[k]
                            st.rerun()

        with tab_ajout:
            st.markdown(f"### Enregistrement — **{school_name}**")
            if not classes_cycle:
                st.warning("⚠️ Veuillez configurer des classes pour l'établissement.")
            else:
                col_a1, col_a2 = st.columns(2)
                with col_a1:
                    nom_prof = st.text_input("Nom *", key="add_nom")
                    email_prof = st.text_input("Email", key="add_email")
                with col_a2:
                    prenom_prof = st.text_input("Prénom *", key="add_prenom")
                    tel_prof = st.text_input("Téléphone (WhatsApp)", key="add_tel")

                classes_attribuees = st.multiselect(
                    "Classes tenues", noms_classes, key="add_classes"
                )

                st.markdown("##### 🔗 Précision des matières par classe")
                affectations_ajout = {}
                for cls in classes_attribuees:
                    mats_dispo_cls = get_matieres_dynamiques(
                        [cls], classes_cycle, ecole_active_id, cycle_en_cours, db
                    )
                    mats_choisies = st.multiselect(
                        f"Matières enseignées par le professeur en **{cls}**",
                        options=mats_dispo_cls,
                        key=f"add_mats_cls_{cls}",
                    )
                    affectations_ajout[cls] = mats_choisies

                submitted_prof = st.button("💾 Enregistrer", type="primary", key="btn_submit_prof")
                if submitted_prof:
                    nom_clean = (nom_prof or "").strip().upper()
                    prenom_clean = (prenom_prof or "").strip()
                    tel_clean = (tel_prof or "").strip()
                    email_clean = (email_prof or "").strip()

                    if not nom_clean or not prenom_clean:
                        st.error("⚠️ Nom et prénom obligatoires.")
                    else:
                        try:
                            candidats_db = (
                                db.query(Enseignant)
                                .filter(Enseignant.school_id == ecole_active_id)
                                .all()
                            )
                            if hasattr(Enseignant, "deleted_at"):
                                candidats_db = [
                                    e for e in candidats_db if getattr(e, "deleted_at", None) is None
                                ]

                            cle_nouvelle = (
                                normaliser_chaine(nom_clean),
                                normaliser_chaine(prenom_clean),
                            )
                            enseignant_existant = None
                            for e in candidats_db:
                                cle_e = (
                                    normaliser_chaine(getattr(e, "nom", "")),
                                    normaliser_chaine(getattr(e, "prenom", "")),
                                )
                                tel_e = (getattr(e, "telephone", "") or "").strip()
                                if cle_e == cle_nouvelle or (
                                    tel_clean and tel_e and tel_clean == tel_e
                                ):
                                    enseignant_existant = e
                                    break

                            cible = enseignant_existant or Enseignant(
                                school_id=ecole_active_id,
                                nom=nom_clean,
                                prenom=prenom_clean,
                                telephone=tel_clean or None,
                            )

                            cible.nom = nom_clean
                            cible.prenom = prenom_clean
                            cible.telephone = tel_clean or None
                            if hasattr(cible, "email"):
                                cible.email = email_clean or None

                            str_classes = (
                                ", ".join(classes_attribuees) if classes_attribuees else "Aucune"
                            )
                            toutes_mats_ajout = []
                            for mats in affectations_ajout.values():
                                for m in mats:
                                    if m not in toutes_mats_ajout:
                                        toutes_mats_ajout.append(m)
                            str_matieres_globales = (
                                ", ".join(toutes_mats_ajout) if toutes_mats_ajout else "Aucune"
                            )
                            str_detail_ajout = formater_stockage_affectations(
                                affectations_ajout, classes_attribuees
                            )

                            if hasattr(cible, "classes_attribuees"):
                                cible.classes_attribuees = str_classes
                            if hasattr(cible, "classes"):
                                cible.classes = str_classes

                            for attr_json in (
                                "matieres_par_classe",
                                "affectations_classes",
                                "detail_matieres",
                            ):
                                if hasattr(cible, attr_json):
                                    setattr(
                                        cible,
                                        attr_json,
                                        json.dumps(affectations_ajout, ensure_ascii=False),
                                    )

                            if hasattr(cible, "matieres_attribuees"):
                                cible.matieres_attribuees = (
                                    str_detail_ajout
                                    if str_detail_ajout != "Aucune"
                                    else str_matieres_globales
                                )
                            if hasattr(cible, "matieres"):
                                cible.matieres = str_matieres_globales

                            if enseignant_existant is None:
                                db.add(cible)

                            db.commit()
                            if enseignant_existant is not None:
                                st.success(
                                    f"♻️ Fiche existante mise à jour pour **{nom_clean} {prenom_clean}** (aucun doublon créé)."
                                )
                            else:
                                st.success(
                                    "✅ Enseignant enregistré avec succès ! Vous pouvez maintenant lui créer un accès sécurisé depuis le module 'Gestion Comptes'."
                                )
                        except Exception as e:
                            db.rollback()
                            st.error(f"Erreur : {e}")
    finally:
        db.close()


afficher_gestion_enseignants = afficher_enseignants
afficher_enseignants = afficher_enseignants
afficher_espace_enseignant = afficher_enseignants