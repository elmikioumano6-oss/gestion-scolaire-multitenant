from datetime import datetime
import re
import unicodedata
import pandas as pd
import streamlit as st

from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import (
    ActivityLog,
    CahierTexte,
    Classe,
    Eleve,
    Enseignant,
    Matiere,
    Note,
    Programme,
    School,
    User,
)

SYNONYMES_MATIERES = {
    "pc": "physique chimie",
    "sciences physiques": "physique chimie",
    "physique chimie": "physique chimie",
    "svt": "science de la vie et de la terre",
    "science de la vie et de la terre": "science de la vie et de la terre",
    "sciences de la vie et de la terre": "science de la vie et de la terre",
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
    if not texte or (isinstance(texte, float) and pd.isna(texte)):
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    nettoye = " ".join(
        sans_accent.lower()
        .replace("-", " ")
        .replace("_", " ")
        .split()
    )
    return SYNONYMES_MATIERES.get(nettoye, nettoye)


def _parser_affectations_texte(enseignant) -> list[tuple[str, str]]:
    """Extrait les paires (classe_libelle, matiere_nom) depuis classes_attribuees / matieres_attribuees."""
    raw_mat = str(getattr(enseignant, "matieres_attribuees", "") or "").strip()
    raw_cls = str(getattr(enseignant, "classes_attribuees", "") or "").strip()
    specialite = str(getattr(enseignant, "specialite", "") or "").strip()

    paires: list[tuple[str, str]] = []
    if raw_mat:
        for bloc in re.split(r"[|;\n]+", raw_mat):
            bloc = bloc.strip()
            if not bloc:
                continue
            if ":" in bloc:
                cls_part, mat_part = bloc.split(":", 1)
                paires.append((cls_part.strip(), mat_part.strip()))
            else:
                paires.append(("", bloc))

    if not paires and raw_cls:
        for cls_part in re.split(r"[,|;\n]+", raw_cls):
            cls_clean = cls_part.strip()
            if cls_clean:
                paires.append((cls_clean, specialite))

    # Compléter les classes manquantes si matieres_attribuees n'avait pas de préfixe de classe
    if raw_cls and paires and all(not c for c, _ in paires):
        classes_list = [c.strip() for c in re.split(r"[,|;\n]+", raw_cls) if c.strip()]
        mat_unique = paires[0][1] or specialite
        paires = [(c, mat_unique) for c in classes_list]

    return paires


def _deduire_cycle_depuis_classe(
    classe_libelle: str | None,
    classes_par_libelle: dict,
    fallback: str = "Collège",
) -> str:
    if classe_libelle:
        norm_cls = normaliser_chaine(classe_libelle)
        if norm_cls in classes_par_libelle:
            cyc = getattr(classes_par_libelle[norm_cls], "cycle", None)
            if cyc and str(cyc).strip():
                return str(cyc).strip()
        if any(k in norm_cls for k in ("tle", "terminale", "1re", "premiere", "2nde", "seconde", "lycee")):
            return "Lycée"
        if any(k in norm_cls for k in ("6e", "6eme", "5e", "5eme", "4e", "4eme", "3e", "3eme", "college")):
            return "Collège"
    return fallback


def _match_option(valeur: str | None, options: list[str], fallback: str | None = None) -> str | None:
    if not options:
        return None
    if valeur:
        cible = normaliser_chaine(valeur)
        for opt in options:
            if normaliser_chaine(opt) == cible:
                return opt
        for opt in options:
            opt_norm = normaliser_chaine(opt)
            if cible and (cible in opt_norm or opt_norm in cible):
                return opt
    if fallback:
        fb_norm = normaliser_chaine(fallback)
        for opt in options:
            if normaliser_chaine(opt) == fb_norm:
                return opt
    return options[0]


def afficher_espace_inspection():
    st.markdown(
        """
        <style>
        .inspection-card {
            background: linear-gradient(135deg, #0f2027 0%, #203a43 50%, #2c5364 100%);
            border-radius: 12px;
            padding: 20px;
            color: white;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.2);
            margin-bottom: 25px;
            display: flex;
            align-items: center;
            border-left: 5px solid #d4af37;
        }
        .inspection-card h2 { margin: 0; color: #ffffff; font-weight: 600; font-size: 1.8rem; padding-bottom: 5px; }
        .inspection-card p { margin: 0; opacity: 0.9; font-size: 1rem; color: #e2e8f0; }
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
        .visa-box {
            background-color: rgba(72, 187, 120, 0.1);
            border-left: 4px solid #48bb78;
            padding: 10px 15px;
            border-radius: 4px;
            margin-bottom: 10px;
        }
        .filter-box {
            background-color: rgba(255,255,255,0.03);
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 10px;
            padding: 15px 20px;
            margin-bottom: 20px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("## 🔍 Supervision Pédagogique")
    st.markdown("Portail de contrôle universel : Visas pédagogiques, suivi des programmes et traçabilité d'audit.")
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)
    school_name = st.session_state.get("school_name", "Établissement")
    cycle_en_cours = st.session_state.get("cycle_actif", "Collège")
    username_connecte = st.session_state.get("username", "inspecteur")

    if not school_id and not is_super_admin:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    db = SessionLocal()
    try:
        resolved_school_id = int(school_id) if school_id else 1

        st.markdown(
            f"""
            <div class="inspection-card">
                <div style="font-size: 3.5rem; margin-right: 25px;">🏛️</div>
                <div>
                    <h2>Bureau de l'Inspection</h2>
                    <p>Établissement : <b>{school_name}</b> &nbsp;|&nbsp; Cycle en cours : <b>{cycle_en_cours}</b></p>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_cours, tab_progression, tab_visite, tab_stats = st.tabs(
            [
                "📖 Suivi & Visa des Cours",
                "📈 Taux de Couverture (MEN)",
                "📋 Fiche de Visite de Classe",
                "📈 Indicateurs & Audit",
            ]
        )

        classes_query = db.query(Classe).filter(Classe.school_id == resolved_school_id)
        if hasattr(Classe, "deleted_at"):
            classes_query = classes_query.filter(Classe.deleted_at.is_(None))
        toutes_classes = classes_query.all()

        classes_cycle = [c for c in toutes_classes if getattr(c, "cycle", None) == cycle_en_cours]
        noms_classes = [c.libelle for c in classes_cycle if getattr(c, "libelle", None)]

        dict_classes_toutes = {c.id: c for c in toutes_classes}
        dict_classes_par_norm = {
            normaliser_chaine(getattr(c, "libelle", "")): c
            for c in toutes_classes
            if getattr(c, "libelle", None)
        }
        dict_matieres_toutes = {
            m.id: m for m in db.query(Matiere).filter(Matiere.school_id == resolved_school_id).all()
        }

        enseignants_query = db.query(Enseignant).filter(Enseignant.school_id == resolved_school_id)
        if hasattr(Enseignant, "deleted_at"):
            enseignants_query = enseignants_query.filter(Enseignant.deleted_at.is_(None))
        liste_enseignants = enseignants_query.all()

        dict_profs_par_id = {
            p.id: f"{getattr(p, 'nom', '')} {getattr(p, 'prenom', '')}".strip()
            for p in liste_enseignants
        }
        dict_profs_obj_par_label = {}
        for p in liste_enseignants:
            nom_complet = f"{getattr(p, 'nom', '')} {getattr(p, 'prenom', '')}".strip()
            if nom_complet:
                dict_profs_obj_par_label[nom_complet.lower()] = p

        toutes_entrees_cahier = (
            db.query(CahierTexte).filter(CahierTexte.school_id == resolved_school_id).all()
        )

        noms_enseignants_set = set(
            nom for nom in dict_profs_par_id.values() if nom
        )
        for ent in toutes_entrees_cahier:
            auteur = getattr(ent, "auteur_saisie", None)
            if auteur and str(auteur).strip():
                noms_enseignants_set.add(str(auteur).strip().title())

        noms_enseignants_final = (
            sorted(noms_enseignants_set) if noms_enseignants_set else ["Aucun enseignant"]
        )

        def trouver_enseignant_dispensant(entree_cours):
            for attr in ("enseignant_id", "professeur_id", "prof_id"):
                val_id = getattr(entree_cours, attr, None)
                if val_id and val_id in dict_profs_par_id:
                    return dict_profs_par_id[val_id]

            mat_id = getattr(entree_cours, "matiere_id", None)
            if mat_id and mat_id in dict_matieres_toutes:
                mat_obj = dict_matieres_toutes[mat_id]
                for attr_mat in ("enseignant_id", "professeur_id", "prof_id"):
                    prof_id_mat = getattr(mat_obj, attr_mat, None)
                    if prof_id_mat and prof_id_mat in dict_profs_par_id:
                        return dict_profs_par_id[prof_id_mat]

            auteur = str(getattr(entree_cours, "auteur_saisie", "") or "").strip()
            if auteur:
                if "admin" not in auteur.lower():
                    return auteur.title()
                if mat_id and mat_id in dict_matieres_toutes:
                    m_obj = dict_matieres_toutes[mat_id]
                    m_nom = getattr(m_obj, "libelle", "") or getattr(m_obj, "nom", "")
                    if m_nom:
                        return f"Prof. de {m_nom.title()}"

            return "Enseignant de la matière"

        with tab_cours:
            st.markdown("<h4 class='tab-title'>📖 Contrôle des Séances & Visa Pédagogique</h4>", unsafe_allow_html=True)
            if not noms_classes:
                st.info(f"Aucune classe configurée pour le cycle **{cycle_en_cours}**.")
            else:
                st.markdown('<div class="filter-box">', unsafe_allow_html=True)
                classe_sel = st.selectbox(
                    "Sélectionner la classe à superviser",
                    noms_classes,
                    key=f"insp_classe_sel_{resolved_school_id}_{cycle_en_cours}",
                )
                st.markdown("</div>", unsafe_allow_html=True)

                classe_obj = next((c for c in classes_cycle if c.libelle == classe_sel), None)
                if classe_obj:
                    entrees = [e for e in toutes_entrees_cahier if e.classe_id == classe_obj.id]
                    entrees.sort(key=lambda x: getattr(x, "date_cours", datetime.min), reverse=True)

                    if not entrees:
                        st.markdown("<div class='empty-state'><h4>Cahier de texte vierge</h4></div>", unsafe_allow_html=True)
                    else:
                        for ent in entrees:
                            date_str = (
                                ent.date_cours.strftime("%d/%m/%Y")
                                if getattr(ent, "date_cours", None)
                                else "N/D"
                            )
                            visa_actuel = getattr(ent, "visa_inspecteur", None)
                            auteur_cours = trouver_enseignant_dispensant(ent)

                            with st.expander(f"Cours du {date_str} — {auteur_cours}"):
                                st.write(f"**Contenu :** {getattr(ent, 'contenu', 'N/D')}")
                                if not visa_actuel:
                                    if st.button("✍️ Apposer le Visa", key=f"visa_{resolved_school_id}_{ent.id}"):
                                        date_actuelle_str = datetime.now().strftime("%d/%m/%Y à %H:%M")
                                        setattr(
                                            ent,
                                            "visa_inspecteur",
                                            f"Visé par {username_connecte} le {date_actuelle_str}",
                                        )
                                        db.commit()
                                        st.success("Visa apposé !")
                                        st.rerun()
                                else:
                                    st.markdown(
                                        f"<div class='visa-box'><strong>Certifié :</strong> {visa_actuel}</div>",
                                        unsafe_allow_html=True,
                                    )

        with tab_progression:
            st.markdown(
                "<h4 class='tab-title'>📈 Taux de Couverture des Programmes (Ministère de l'Éducation Nationale)</h4>",
                unsafe_allow_html=True,
            )
            if not noms_classes:
                st.info("Aucune classe disponible pour calculer le taux de couverture.")
            else:
                classe_suivie_men = st.selectbox(
                    "Sélectionner la classe pour le taux de couverture",
                    noms_classes,
                    key=f"men_classe_sel_{resolved_school_id}_{cycle_en_cours}",
                )
                classe_obj_men = next((c for c in classes_cycle if c.libelle == classe_suivie_men), None)

                if classe_obj_men:
                    matieres_cls = [
                        m for m in dict_matieres_toutes.values() if m.classe_id == classe_obj_men.id
                    ]
                    libelle_classe_norm = normaliser_chaine(classe_suivie_men)

                    toutes_entrees_cls = []
                    for e in toutes_entrees_cahier:
                        e_cls_id = getattr(e, "classe_id", None)
                        appartient = e_cls_id == classe_obj_men.id
                        if not appartient and e_cls_id in dict_classes_toutes:
                            cls_ref = dict_classes_toutes[e_cls_id]
                            if cls_ref and normaliser_chaine(cls_ref.libelle) == libelle_classe_norm:
                                appartient = True
                        if appartient:
                            toutes_entrees_cls.append(e)

                    all_progs = (
                        db.query(Programme).filter(Programme.school_id == resolved_school_id).all()
                    )

                    data_men = []
                    total_prevu_cycle = 0.0
                    total_realise_cycle = 0.0

                    for mat in matieres_cls:
                        mat_lib = (
                            mat.libelle
                            if hasattr(mat, "libelle") and mat.libelle
                            else getattr(mat, "nom", "Matière")
                        )
                        norm_key = normaliser_chaine(mat_lib)

                        hp = float(getattr(mat, "volume_horaire", 0) or 0)
                        if hp == 0.0:
                            for p in all_progs:
                                p_nom = normaliser_chaine(
                                    getattr(p, "nom_matiere", getattr(p, "matiere", ""))
                                )
                                if p_nom == norm_key:
                                    try:
                                        hp = float(p.volume_horaire)
                                        break
                                    except Exception:
                                        pass

                        hr = 0.0
                        for e in toutes_entrees_cls:
                            e_mat_id = getattr(e, "matiere_id", None)
                            matiere_entree = (
                                dict_matieres_toutes.get(e_mat_id) if e_mat_id else None
                            )
                            nom_matiere_entree = (
                                normaliser_chaine(
                                    getattr(matiere_entree, "libelle", None)
                                    or getattr(matiere_entree, "nom", "")
                                )
                                if matiere_entree
                                else ""
                            )
                            texte_entree = normaliser_chaine(
                                f"{getattr(e, 'matiere', '')} {getattr(e, 'titre', '')} {getattr(e, 'contenu', '')}"
                            )

                            if (
                                (e_mat_id == mat.id)
                                or (nom_matiere_entree == norm_key)
                                or (norm_key and norm_key in texte_entree)
                                or (e_mat_id is None)
                            ):
                                val_d = float(getattr(e, "duree", 0.0) or 0.0)
                                if val_d > 0:
                                    hr += val_d
                                else:
                                    d_str = str(getattr(e, "duree_seance", "1 heure"))
                                    try:
                                        chiffre = float("".join(filter(str.isdigit, d_str)) or 1)
                                        hr += chiffre if chiffre > 0 else 1.0
                                    except Exception:
                                        hr += 1.0

                        total_prevu_cycle += hp
                        total_realise_cycle += hr
                        taux_m = round((hr / hp) * 100, 1) if hp > 0 else 0.0
                        if taux_m > 100.0:
                            taux_m = 100.0

                        data_men.append(
                            {
                                "Discipline": mat_lib.title(),
                                "Volume Prévu": f"{hp:g}h",
                                "Volume Réalisé": f"{hr:g}h",
                                "Taux d'Exécution": f"{taux_m}%",
                            }
                        )

                    taux_global_men = (
                        round((total_realise_cycle / total_prevu_cycle) * 100, 1)
                        if total_prevu_cycle > 0
                        else 0.0
                    )

                    col_m1, col_m2, col_m3 = st.columns(3)
                    col_m1.metric("Volume Total Prévu", f"{total_prevu_cycle:g}h")
                    col_m2.metric("Volume Total Réalisé", f"{total_realise_cycle:g}h")
                    col_m3.metric("Taux de Couverture Global", f"{taux_global_men}%")
                    st.markdown("<br>", unsafe_allow_html=True)

                    if data_men:
                        st.dataframe(pd.DataFrame(data_men), use_container_width=True)
                    else:
                        st.info("Aucune donnée de couverture disponible pour cette classe.")

        with tab_visite:
            st.markdown("<h4 class='tab-title'>📋 Grille Numérisée de Visite de Classe</h4>", unsafe_allow_html=True)

            prof_inspecte = st.selectbox(
                "Nom de l'enseignant inspecté *",
                options=noms_enseignants_final,
                key=f"select_prof_inspecte_{resolved_school_id}",
            )

            prof_obj = dict_profs_obj_par_label.get((prof_inspecte or "").strip().lower())
            if not prof_obj and prof_inspecte:
                for p in liste_enseignants:
                    nom_p = f"{getattr(p, 'nom', '')} {getattr(p, 'prenom', '')}".strip().lower()
                    inv_p = f"{getattr(p, 'prenom', '')} {getattr(p, 'nom', '')}".strip().lower()
                    if prof_inspecte.strip().lower() in (nom_p, inv_p):
                        prof_obj = p
                        break

            paires_affectation = _parser_affectations_texte(prof_obj) if prof_obj else []
            matieres_trouvees = set()
            classes_trouvees = set()
            cycles_trouves = set()

            for cls_txt, mat_txt in paires_affectation:
                if mat_txt:
                    matieres_trouvees.add(mat_txt.strip().title())
                if cls_txt:
                    classes_trouvees.add(cls_txt.strip())
                    cycles_trouves.add(
                        _deduire_cycle_depuis_classe(cls_txt, dict_classes_par_norm, cycle_en_cours)
                    )

            if prof_obj:
                for attr_rel in ("enseignant_id", "professeur_id", "prof_id", "user_id"):
                    if hasattr(Matiere, attr_rel):
                        for m in dict_matieres_toutes.values():
                            if getattr(m, attr_rel, None) == prof_obj.id:
                                nom_m = getattr(m, "libelle", None) or getattr(m, "nom", "")
                                if nom_m:
                                    matieres_trouvees.add(str(nom_m).strip().title())
                                cls_id = getattr(m, "classe_id", None)
                                if cls_id and cls_id in dict_classes_toutes:
                                    cls_obj = dict_classes_toutes[cls_id]
                                    if getattr(cls_obj, "libelle", None):
                                        classes_trouvees.add(cls_obj.libelle)
                                    if getattr(cls_obj, "cycle", None):
                                        cycles_trouves.add(cls_obj.cycle)

            entrees_prof = [
                e
                for e in toutes_entrees_cahier
                if str(getattr(e, "auteur_saisie", "") or "").strip().lower() == (prof_inspecte or "").strip().lower()
                or (prof_obj and getattr(e, "enseignant_id", None) == prof_obj.id)
            ]
            for ep in entrees_prof:
                if ep.matiere_id and ep.matiere_id in dict_matieres_toutes:
                    m_obj = dict_matieres_toutes[ep.matiere_id]
                    m_nom = getattr(m_obj, "libelle", None) or getattr(m_obj, "nom", "")
                    if m_nom:
                        matieres_trouvees.add(str(m_nom).strip().title())
                elif getattr(ep, "matiere", None):
                    matieres_trouvees.add(str(ep.matiere).strip().title())

                e_cls_id = getattr(ep, "classe_id", None)
                if e_cls_id and e_cls_id in dict_classes_toutes:
                    cls_obj = dict_classes_toutes[e_cls_id]
                    if getattr(cls_obj, "libelle", None):
                        classes_trouvees.add(cls_obj.libelle)
                    if getattr(cls_obj, "cycle", None):
                        cycles_trouves.add(cls_obj.cycle)

            toutes_classes_noms = sorted(
                {c.libelle.strip() for c in toutes_classes if getattr(c, "libelle", None)}
            )
            toutes_matieres_noms = sorted(
                {
                    (getattr(m, "libelle", None) or getattr(m, "nom", "")).strip().title()
                    for m in dict_matieres_toutes.values()
                    if getattr(m, "libelle", None) or getattr(m, "nom", None)
                }
            )

            options_matieres = sorted(matieres_trouvees | set(toutes_matieres_noms)) or ["Aucune matière"]
            options_classes = sorted(classes_trouvees | set(toutes_classes_noms) | set(noms_classes)) or ["Aucune classe"]
            options_cycles = sorted(cycles_trouves | {"Collège", "Lycée", cycle_en_cours})

            prof_token = f"{resolved_school_id}:{getattr(prof_obj, 'id', prof_inspecte)}"
            key_disc = f"select_disc_visite_{resolved_school_id}"
            key_cls = f"select_classe_visite_{resolved_school_id}"
            key_cyc = f"select_cycle_visite_{resolved_school_id}"

            if st.session_state.get("_insp_last_prof_token") != prof_token:
                premier_cls, premier_mat = paires_affectation[0] if paires_affectation else ("", "")
                cible_mat = premier_mat or (sorted(matieres_trouvees)[0] if matieres_trouvees else None)
                cible_cls = premier_cls or (sorted(classes_trouvees)[0] if classes_trouvees else None)
                cible_cyc = (
                    _deduire_cycle_depuis_classe(cible_cls, dict_classes_par_norm, cycle_en_cours)
                    if cible_cls
                    else (sorted(cycles_trouves)[0] if cycles_trouves else cycle_en_cours)
                )

                st.session_state[key_disc] = _match_option(cible_mat, options_matieres)
                st.session_state[key_cls] = _match_option(cible_cls, options_classes, fallback=noms_classes[0] if noms_classes else None)
                st.session_state[key_cyc] = _match_option(cible_cyc, options_cycles, fallback=cycle_en_cours)
                st.session_state["_insp_last_prof_token"] = prof_token

            col_f1, col_f2 = st.columns(2)
            with col_f1:
                discipline_eval = st.selectbox("Discipline / Matière *", options=options_matieres, key=key_disc)
                classe_eval = st.selectbox("Classe associée *", options=options_classes, key=key_cls)
                cycle_eval = st.selectbox("Cycle concerné *", options=options_cycles, key=key_cyc)

            with col_f2:
                note_pedagogique = st.slider(
                    "Note pédagogique (/20)",
                    0.0,
                    20.0,
                    14.0,
                    0.5,
                    key=f"insp_note_{resolved_school_id}",
                )
                appreciation_globale = st.selectbox(
                    "Appréciation générale",
                    ["Très Satisfaisant", "Satisfaisant", "Passable", "Insuffisant"],
                    key=f"insp_apprec_{resolved_school_id}",
                )

            remarques_inspecteur = st.text_area(
                "Rapport et conseils de l'inspecteur *",
                key=f"insp_rapport_{resolved_school_id}",
            )

            if st.button("💾 Enregistrer la fiche de visite", type="primary", key=f"btn_save_visite_{resolved_school_id}"):
                if not prof_inspecte.strip() or not remarques_inspecteur.strip():
                    st.error("⚠️ Veuillez remplir tous les champs obligatoires.")
                else:
                    try:
                        db.add(
                            ActivityLog(
                                school_id=resolved_school_id,
                                timestamp=datetime.utcnow(),
                                username=username_connecte,
                                action=(
                                    f"Visite de classe : {prof_inspecte} | {discipline_eval} | "
                                    f"{classe_eval} ({cycle_eval}) | Note {note_pedagogique}/20 ({appreciation_globale})"
                                ),
                                module="Inspection",
                                statut="Succès",
                            )
                        )
                        db.commit()
                    except Exception:
                        db.rollback()
                    log_action_erp(
                        module="Inspection",
                        action=f"Fiche de visite enregistrée pour {prof_inspecte} ({classe_eval} - {discipline_eval})",
                        statut="Succès",
                    )
                    st.success("✅ Fiche de visite enregistrée avec succès !")

        with tab_stats:
            st.markdown("<h4 class='tab-title'>📊 Indicateurs de Gouvernance & Sécurité</h4>", unsafe_allow_html=True)
            total_cours = (
                db.query(CahierTexte).filter(CahierTexte.school_id == resolved_school_id).count()
                if CahierTexte is not None
                else 0
            )
            st.metric("Total Séances Enregistrées", total_cours)

    finally:
        db.close()


afficher_inspection = afficher_espace_inspection