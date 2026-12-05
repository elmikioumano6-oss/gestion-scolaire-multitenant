from datetime import datetime
import hashlib
import time
import unicodedata
from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import CahierTexte, Classe, Depense, Enseignant, Matiere, School
import pandas as pd
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
import streamlit as st

MAPPING_MOIS = {
    "janvier": 1,
    "fevrier": 2,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
    "décembre": 12,
}

MOIS_OPTIONS_PERIODE = [
    "Septembre 2026",
    "Octobre 2026",
    "Novembre 2026",
    "Décembre 2026",
    "Janvier 2027",
    "Février 2027",
    "Mars 2027",
    "Avril 2027",
    "Mai 2027",
    "Juin 2027",
    "Juillet 2027",
    "Août 2027",
]

MOTS_LYCEE_KW = [
    "lycée",
    "lycee",
    "2de",
    "2nd",
    "seconde",
    "1ere",
    "1ère",
    "premiere",
    "terminale",
    "tle",
]

MOTS_COLLEGE_KW = [
    "collège",
    "college",
    "6eme",
    "6ème",
    "6è",
    "5eme",
    "5ème",
    "5è",
    "4eme",
    "4ème",
    "4è",
    "3eme",
    "3ème",
    "3è",
]


def formater_fcfa(montant):
    if montant is None:
        return "0"
    return f"{int(round(float(montant))):,}".replace(",", ".")


def generer_prochaine_reference_piece(db, target_school_id, prefixe_base=None):
    """Génère automatiquement le prochain numéro de pièce justificative (ex: BC-2026-24)."""
    annee_courante = datetime.now().year
    prefixe = prefixe_base or f"BC-{annee_courante}-"

    dossiers = (
        db.query(Depense)
        .filter(
            Depense.school_id == target_school_id,
            Depense.reference_piece.like(f"{prefixe}%"),
        )
        .all()
    )

    max_num = 0
    for dep in dossiers:
        ref_val = str(getattr(dep, "reference_piece", "") or "").strip()
        if ref_val.startswith(prefixe):
            reste = ref_val[len(prefixe) :].strip()
            chiffres = "".join([c for c in reste if c.isdigit()])
            if chiffres:
                try:
                    num_int = int(chiffres)
                    if num_int > max_num:
                        max_num = num_int
                except ValueError:
                    pass

    return f"{prefixe}{max_num + 1}"


def parse_date_securisee(date_c):
    if not date_c:
        return None
    if isinstance(date_c, datetime):
        return date_c
    if hasattr(date_c, "year") and hasattr(date_c, "month"):
        try:
            return datetime(date_c.year, date_c.month, getattr(date_c, "day", 1))
        except Exception:
            pass
    if not isinstance(date_c, str):
        try:
            return datetime.combine(date_c, datetime.min.time())
        except Exception:
            return None
    date_str = str(date_c).strip()
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            pass
    return None


def extraire_periode_mois(mois_selectionne):
    now = datetime.now()
    if not mois_selectionne:
        return now.month, now.year
    parties = str(mois_selectionne).strip().split()
    nom_mois = parties[0].lower() if len(parties) > 0 else ""
    try:
        annee_mois = int(parties[1]) if len(parties) > 1 else now.year
    except ValueError:
        annee_mois = now.year
    num_mois = MAPPING_MOIS.get(nom_mois, now.month)
    return num_mois, annee_mois


def get_index_mois_courant(options_liste, fallback=2):
    now = datetime.now()
    noms_fr = [
        "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
        "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
    ]
    libelle = f"{noms_fr[now.month - 1]} {now.year}"
    return options_liste.index(libelle) if libelle in options_liste else fallback


def depense_correspond_periode(dep, num_mois, annee_mois):
    for attr in ("date_depense", "date_paiement", "date_operation", "date", "created_at"):
        dt_obj = parse_date_securisee(getattr(dep, attr, None))
        if dt_obj is not None:
            return dt_obj.month == num_mois and dt_obj.year == annee_mois
    return False


def _normaliser_texte_depense(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().split())


def verifier_doublon_depense(
    db,
    target_school_id,
    reference_piece,
    libelle,
    montant,
    date_dt,
    verifier_meme_jour=True,
    verifier_meme_mois_paie=False,
    mois_paie_libelle="",
):
    """Vérifie si une dépense ou un paiement est déjà enregistré (référence ou doublon métier)."""
    ref_norm = _normaliser_texte_depense(reference_piece)
    lib_norm = _normaliser_texte_depense(libelle)
    montant_val = round(float(montant or 0.0), 2)

    if ref_norm:
        existant_ref = (
            db.query(Depense)
            .filter(
                Depense.school_id == target_school_id,
                func.lower(func.trim(Depense.reference_piece)) == ref_norm,
            )
            .first()
        )
        if existant_ref:
            return (
                True,
                f"⚠️ La référence de pièce **{reference_piece.strip()}** est déjà enregistrée ({existant_ref.libelle} — {formater_fcfa(existant_ref.montant)} FCFA).",
            )

    if montant_val > 0 and lib_norm:
        candidats = (
            db.query(Depense)
            .filter(
                Depense.school_id == target_school_id,
                Depense.montant == montant_val,
            )
            .all()
        )
        for dep in candidats:
            dep_lib_norm = _normaliser_texte_depense(getattr(dep, "libelle", ""))
            if dep_lib_norm != lib_norm:
                continue

            dt_dep = parse_date_securisee(getattr(dep, "date_depense", None))
            if verifier_meme_jour and dt_dep and date_dt:
                if dt_dep.date() == date_dt.date():
                    return (
                        True,
                        f"⚠️ Une opération identique (**{dep.libelle}**, **{formater_fcfa(dep.montant)} FCFA**) a déjà été saisie le {dt_dep.strftime('%d/%m/%Y')} (pièce `{dep.reference_piece}`).",
                    )

            if verifier_meme_mois_paie and mois_paie_libelle:
                if _normaliser_texte_depense(mois_paie_libelle) in dep_lib_norm:
                    return (
                        True,
                        f"⚠️ Ce paiement (**{dep.libelle}**, **{formater_fcfa(dep.montant)} FCFA**) est déjà enregistré pour **{mois_paie_libelle}** (pièce `{dep.reference_piece}`).",
                    )

    return False, ""


def bloquer_double_clic_rapide(cle_empreinte, delai_secondes=5.0):
    """Bloque un second envoi strictement identique en moins de `delai_secondes` secondes."""
    empreinte = hashlib.sha256(cle_empreinte.encode("utf-8")).hexdigest()
    maintenant = time.time()
    dernier_envoi = st.session_state.get("_last_depense_submit", {})
    if dernier_envoi.get("hash") == empreinte and (maintenant - dernier_envoi.get("ts", 0.0)) < delai_secondes:
        return True
    st.session_state["_last_depense_submit"] = {"hash": empreinte, "ts": maintenant}
    return False


def _enregistrer_depense_securisee(
    db,
    target_school_id,
    cycle_en_cours,
    libelle_final,
    montant_val,
    categorie,
    ref_clean,
    date_obj,
    username_connecte,
    verifier_meme_jour=True,
    verifier_meme_mois_paie=False,
    mois_paie_libelle="",
    action_audit=None,
    module_audit="Gestion des Dépenses & Acomptes",
    message_succes="✅ Enregistrement effectué avec succès !",
):
    dt_comb = datetime.combine(date_obj, datetime.now().time())
    empreinte_str = f"{target_school_id}|{ref_clean}|{libelle_final}|{montant_val}|{date_obj}"

    if bloquer_double_clic_rapide(empreinte_str):
        st.warning("⚠️ Envoi déjà en cours de traitement, veuillez patienter...")
        return False

    doublon, msg_doublon = verifier_doublon_depense(
        db=db,
        target_school_id=target_school_id,
        reference_piece=ref_clean,
        libelle=libelle_final,
        montant=montant_val,
        date_dt=dt_comb,
        verifier_meme_jour=verifier_meme_jour,
        verifier_meme_mois_paie=verifier_meme_mois_paie,
        mois_paie_libelle=mois_paie_libelle,
    )
    if doublon:
        st.error(msg_doublon)
        return False

    try:
        nouvelle_depense = Depense(
            school_id=target_school_id,
            cycle=cycle_en_cours,
            libelle=libelle_final,
            montant=montant_val,
            categorie=categorie,
            reference_piece=ref_clean,
            date_depense=dt_comb,
            auteur=username_connecte,
        )
        db.add(nouvelle_depense)
        if action_audit:
            log_action_erp(
                module=module_audit,
                action=action_audit,
                statut="Critique",
                valeur_avant="0 FCFA",
                valeur_apres=f"{formater_fcfa(montant_val)} FCFA",
            )
        db.commit()
        st.success(message_succes)
        st.rerun()
        return True
    except IntegrityError:
        db.rollback()
        st.error("⚠️ Doublon détecté en base de données (référence déjà existante).")
        return False


def calculer_net_exact_depuis_paie(db, target_school_id, beneficiaire_nom, mois_selectionne):
    if not beneficiaire_nom or beneficiaire_nom == "Aucun personnel disponible":
        return 0.0

    try:
        enseignants_db = db.query(Enseignant).filter(Enseignant.school_id == target_school_id).all()
        if not enseignants_db:
            return 0.0

        dict_enseignants = {e.id: e for e in enseignants_db}
        classes_db = db.query(Classe).filter(Classe.school_id == target_school_id).all()
        dict_classes_id = {c.id: c for c in classes_db}
        matieres_db = db.query(Matiere).filter(Matiere.school_id == target_school_id).all()
        dict_matieres_id = {m.id: m for m in matieres_db}

        num_mois, annee_mois = extraire_periode_mois(mois_selectionne)

        cahier_entries = db.query(CahierTexte).filter(CahierTexte.school_id == target_school_id).all()

        heures_par_cycle = {ens.id: {"Collège": 0.0, "Lycée": 0.0} for ens in enseignants_db}
        cycles_detectes = {ens.id: set() for ens in enseignants_db}

        for entry in cahier_entries:
            try:
                dt_obj = parse_date_securisee(getattr(entry, "date_cours", None))
                if not dt_obj or dt_obj.month != num_mois or dt_obj.year != annee_mois:
                    continue

                classe_entry = dict_classes_id.get(getattr(entry, "classe_id", None))
                matched_ens_id = getattr(entry, "enseignant_id", None)

                if not matched_ens_id and classe_entry and getattr(entry, "matiere_id", None):
                    matiere_obj_db = dict_matieres_id.get(entry.matiere_id)
                    nom_mat_db = (
                        str(
                            getattr(matiere_obj_db, "libelle", "")
                            or getattr(matiere_obj_db, "nom", "")
                        ).lower()
                        if matiere_obj_db
                        else ""
                    )
                    for ens in enseignants_db:
                        mat_attr = str(
                            getattr(ens, "matieres_attribuees", "") or getattr(ens, "matieres", "")
                        ).lower()
                        cls_attr = str(
                            getattr(ens, "classes_attribuees", "") or getattr(ens, "classes", "")
                        ).lower()
                        if (classe_entry.libelle.lower() in cls_attr) and (
                            nom_mat_db and nom_mat_db in mat_attr
                        ):
                            matched_ens_id = ens.id
                            break

                if not matched_ens_id:
                    auteur_val = getattr(entry, "auteur_saisie", "") or ""
                    contenu_val = getattr(entry, "contenu", "") or ""
                    titre_val = getattr(entry, "titre", "") or ""
                    texte_entree = f"{auteur_val} {contenu_val} {titre_val}".lower()
                    for ens in enseignants_db:
                        nom = str(getattr(ens, "nom", "") or "").strip().lower()
                        prenom = str(getattr(ens, "prenom", "") or "").strip().lower()
                        if (nom and nom in texte_entree) or (prenom and prenom in texte_entree):
                            matched_ens_id = ens.id
                            break

                if not matched_ens_id or matched_ens_id not in heures_par_cycle:
                    continue

                cycle_val = getattr(classe_entry, "cycle", "") if classe_entry else ""
                libelle_val = getattr(classe_entry, "libelle", "") if classe_entry else ""
                cycle_str = f"{cycle_val} {libelle_val}".lower()
                is_lycee = any(kw in cycle_str for kw in MOTS_LYCEE_KW) or (
                    classe_entry and str(cycle_val).lower() in ["lycee", "lycée"]
                )
                cycle_nom = "Lycée" if is_lycee else "Collège"

                duree_str = str(getattr(entry, "duree_seance", "1"))
                chiffres = "".join([c for c in duree_str if c.isdigit() or c == "."])
                duree_val = float(chiffres) if chiffres else 1.0

                heures_par_cycle[matched_ens_id][cycle_nom] += duree_val
                cycles_detectes[matched_ens_id].add(cycle_nom)
            except Exception:
                continue

        acomptes_depenses_dict = {}
        depenses_list = db.query(Depense).filter(Depense.school_id == target_school_id).all()
        for dep in depenses_list:
            if not depense_correspond_periode(dep, num_mois, annee_mois):
                continue
            libelle_dep = str(getattr(dep, "libelle", "") or "").lower()
            beneficiaire_dep = str(getattr(dep, "beneficiaire", "") or "").lower()
            if any(k in libelle_dep for k in ["acompte", "avance", "paie"]):
                montant_dep = float(getattr(dep, "montant", 0.0) or 0.0)
                for ens in enseignants_db:
                    nom_p = str(getattr(ens, "nom", "")).strip().lower()
                    prenom_p = str(getattr(ens, "prenom", "")).strip().lower()
                    nom_complet_ens = f"{nom_p} {prenom_p}".strip()
                    if (
                        (nom_p and (nom_p in libelle_dep or nom_p in beneficiaire_dep))
                        or (prenom_p and (prenom_p in libelle_dep or prenom_p in beneficiaire_dep))
                        or (nom_complet_ens and nom_complet_ens in libelle_dep)
                    ):
                        acomptes_depenses_dict[ens.id] = (
                            acomptes_depenses_dict.get(ens.id, 0.0) + montant_dep
                        )

        cible_low = beneficiaire_nom.strip().lower()
        for ens_id, cycles_dict in heures_par_cycle.items():
            ens = dict_enseignants.get(ens_id)
            if not ens:
                continue
            nom_ens = f"{getattr(ens, 'nom', '')} {getattr(ens, 'prenom', '')}".strip()
            if nom_ens.lower() != cible_low and cible_low not in nom_ens.lower():
                continue

            retenue = float(getattr(ens, "retenue", 0.0) or 0.0)
            acompte_base = float(getattr(ens, "acompte", 0.0) or 0.0)
            dt_ac = parse_date_securisee(
                getattr(ens, "date_acompte", None) or getattr(ens, "updated_at", None)
            )
            if acompte_base > 0 and dt_ac and (dt_ac.month != num_mois or dt_ac.year != annee_mois):
                acompte_base = 0.0

            acompte_total = acompte_base + acomptes_depenses_dict.get(ens.id, 0.0)

            cycles_valides = cycles_detectes.get(ens_id, set())
            if not cycles_valides:
                cycles_valides = {"Collège"}
            list_cycles_ordre = list(cycles_valides)

            total_net_prof = 0.0
            for cycle_nom in ["Collège", "Lycée"]:
                heures = cycles_dict[cycle_nom]
                if cycle_nom not in cycles_valides and heures == 0:
                    continue
                taux_horaire = 2000.0 if cycle_nom == "Lycée" else 1500.0
                brut = heures * taux_horaire
                is_first_cycle = (cycle_nom == list_cycles_ordre[0]) if list_cycles_ordre else True
                net_a_payer = max(
                    0.0,
                    brut
                    - (retenue if cycle_nom == "Collège" else 0.0)
                    - (acompte_total if is_first_cycle else 0.0),
                )
                total_net_prof += net_a_payer

            return total_net_prof

        return 0.0
    except Exception:
        return 0.0


def afficher_depenses():
    st.subheader("📉 Gestion des Dépenses, Salaires & Paiements Mynita")
    st.markdown(
        "Suivi des charges opérationnelles, paie des salaires fixes, acomptes, vacations "
        "et règlements mobiles via Mynita avec traçabilité ERP."
    )
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)
    school_name = st.session_state.get("school_name", "Établissement")
    cycle_en_cours = st.session_state.get("cycle_actif", "Collège")
    username_connecte = st.session_state.get("username", "admin")
    user_role = str(st.session_state.get("role", "")).lower()

    profil_autorise_annulation = (
        is_super_admin
        or ("directeur" in user_role)
        or ("comptable" in user_role)
        or ("admin" in user_role)
    )

    if not school_id and not is_super_admin:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    db = SessionLocal()
    try:
        if school_id:
            ecole_obj = db.query(School).filter(School.id == school_id).first()
            if ecole_obj and getattr(ecole_obj, "nom", None):
                school_name = ecole_obj.nom

        target_school_id = school_id
        if is_super_admin and not target_school_id:
            ecole_defaut = db.query(School).first()
            target_school_id = ecole_defaut.id if ecole_defaut else 1

        tab_saisie, tab_mynita, tab_historique = st.tabs([
            "➕ Enregistrer un Décaissement / Acompte",
            "📲 Paiement Mobile Mynita",
            "📋 Historique & Contre-Passation",
        ])

        enseignants_db = db.query(Enseignant).filter(Enseignant.school_id == target_school_id).all()
        liste_profs = [f"{e.nom} {e.prenom}".strip() for e in enseignants_db]

        with tab_saisie:
            st.markdown(
                f"### Enregistrement des Sorties de Trésorerie — **{school_name} ({cycle_en_cours})**"
            )

            type_saisie = st.radio(
                "Type de décaissement",
                [
                    "Dépense Opérationnelle Classique",
                    "Salaire Fixe (Permanent / Admin)",
                    "Acompte sur Salaire",
                    "Salaire Vacation (Horaire)",
                ],
                horizontal=True,
                key="radio_type_decaissement",
            )

            if type_saisie == "Acompte sur Salaire":
                with st.form("form_add_acompte"):
                    col1, col2 = st.columns(2)
                    with col1:
                        beneficiaire_acompte = st.text_input("Nom et Prénom du Personnel / Bénéficiaire *")
                        montant_acompte = st.number_input(
                            "Montant de l'acompte (FCFA) *", min_value=0.0, step=5000.0, value=0.0
                        )
                        mois_concerne = st.selectbox(
                            "Mois de référence (Paie)",
                            [
                                "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
                                "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
                            ],
                            index=datetime.now().month - 1,
                        )
                    with col2:
                        ref_piece = st.text_input(
                            "N° de Bon d'Acompte / Référence *", placeholder="Ex: ACOMPTE-NOV-001"
                        )
                        mode_paiement = st.selectbox(
                            "Mode de versement",
                            ["Espèces (Caisse)", "Virement Bancaire", "Mynita (Mobile Money)"],
                        )
                        date_depense = st.date_input(
                            "Date de versement de l'acompte", value=datetime.now().date()
                        )

                    submitted_acompte = st.form_submit_button(
                        "💾 Valider et Enregistrer l'Acompte", type="primary"
                    )
                    if submitted_acompte:
                        ref_clean = ref_piece.strip()
                        libelle_final = (
                            f"Acompte sur salaire - {beneficiaire_acompte.strip()} "
                            f"(Mois : {mois_concerne}) [{mode_paiement}]"
                        )
                        if not beneficiaire_acompte.strip() or montant_acompte <= 0:
                            st.error(
                                "⚠️ Veuillez renseigner le nom du bénéficiaire et un montant supérieur à zéro."
                            )
                        elif not ref_clean:
                            st.error("⚠️ Le numéro de bon ou la référence est obligatoire.")
                        else:
                            _enregistrer_depense_securisee(
                                db=db,
                                target_school_id=target_school_id,
                                cycle_en_cours=cycle_en_cours,
                                libelle_final=libelle_final,
                                montant_val=montant_acompte,
                                categorie="Salaires Fixes & Personnel",
                                ref_clean=ref_clean,
                                date_obj=date_depense,
                                username_connecte=username_connecte,
                                verifier_meme_jour=False,
                                verifier_meme_mois_paie=True,
                                mois_paie_libelle=f"Mois : {mois_concerne}",
                                action_audit=f"Versement Acompte : {libelle_final} ({formater_fcfa(montant_acompte)} FCFA)",
                                message_succes="✅ Acompte enregistré avec succès !",
                            )

            elif type_saisie == "Salaire Fixe (Permanent / Admin)":
                with st.form("form_add_salaire_fixe"):
                    col1, col2 = st.columns(2)
                    with col1:
                        beneficiaire = st.text_input("Nom et Prénom du Bénéficiaire *")
                        fonction_poste = st.selectbox(
                            "Fonction / Poste",
                            [
                                "Directeur", "Proviseur", "Censeur", "Surveillant Général",
                                "Enseignant Permanent", "Secrétaire / Économe",
                                "Personnel d'appui / Gardien",
                            ],
                        )
                        montant_fixe = st.number_input(
                            "Salaire Net Mensuel (FCFA) *", min_value=0.0, step=5000.0, value=0.0
                        )
                    with col2:
                        mois_concerne = st.selectbox(
                            "Mois de paie",
                            [
                                "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
                                "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
                            ],
                            index=datetime.now().month - 1,
                        )
                        ref_piece = st.text_input(
                            "N° de Bon de Caisse / Référence de paie *",
                            placeholder="Ex: SAL-FIX-NOV-001",
                        )
                        mode_paiement = st.selectbox(
                            "Mode de décaissement",
                            ["Espèces (Caisse)", "Virement Bancaire", "Mynita (Mobile Money)"],
                        )
                        date_depense = st.date_input(
                            "Date du versement", value=datetime.now().date()
                        )

                    submitted_fixe = st.form_submit_button(
                        "💾 Valider et Enregistrer le Salaire Fixe", type="primary"
                    )
                    if submitted_fixe:
                        ref_clean = ref_piece.strip()
                        libelle_final = (
                            f"Salaire Fixe [{fonction_poste}] - {beneficiaire.strip()} "
                            f"(Mois : {mois_concerne}) [{mode_paiement}]"
                        )
                        if not beneficiaire.strip() or montant_fixe <= 0:
                            st.error("⚠️ Veuillez renseigner le nom du bénéficiaire et un montant valide.")
                        elif not ref_clean:
                            st.error("⚠️ La référence est obligatoire.")
                        else:
                            _enregistrer_depense_securisee(
                                db=db,
                                target_school_id=target_school_id,
                                cycle_en_cours=cycle_en_cours,
                                libelle_final=libelle_final,
                                montant_val=montant_fixe,
                                categorie="Salaires Fixes & Personnel",
                                ref_clean=ref_clean,
                                date_obj=date_depense,
                                username_connecte=username_connecte,
                                verifier_meme_jour=False,
                                verifier_meme_mois_paie=True,
                                mois_paie_libelle=f"Mois : {mois_concerne}",
                                action_audit=f"Versement Salaire Fixe : {libelle_final} ({formater_fcfa(montant_fixe)} FCFA)",
                                message_succes="✅ Salaire fixe enregistré avec succès !",
                            )

            elif type_saisie == "Salaire Vacation (Horaire)":
                col_top1, col_top2, col_top3 = st.columns(3)
                with col_top1:
                    enseignant_concerne = st.selectbox(
                        "Enseignant / Vacataire *",
                        options=(liste_profs if liste_profs else ["Aucun enseignant enregistré"]),
                        key="vac_prof_select",
                    )

                prof_obj = None
                cycles_prof = set()
                if enseignants_db and enseignant_concerne != "Aucun enseignant enregistré":
                    prof_obj = next(
                        (
                            e
                            for e in enseignants_db
                            if f"{e.nom} {e.prenom}".strip() == enseignant_concerne
                            or (e.nom and e.nom.strip().lower() in enseignant_concerne.lower())
                        ),
                        None,
                    )
                    if prof_obj:
                        txt_prof = (
                            f"{getattr(prof_obj, 'cycle', '')} "
                            f"{getattr(prof_obj, 'classes_attribuees', '')} "
                            f"{getattr(prof_obj, 'classes', '')}"
                        ).lower()
                        if any(kw in txt_prof for kw in MOTS_LYCEE_KW):
                            cycles_prof.add("Lycée")
                        if any(kw in txt_prof for kw in MOTS_COLLEGE_KW):
                            cycles_prof.add("Collège")

                if st.session_state.get("vac_last_prof") != enseignant_concerne:
                    st.session_state["vac_last_prof"] = enseignant_concerne
                    if cycles_prof == {"Lycée"}:
                        st.session_state["vac_cycle_select"] = "Lycée"
                    elif cycles_prof == {"Collège"}:
                        st.session_state["vac_cycle_select"] = "Collège"
                    else:
                        st.session_state["vac_cycle_select"] = (
                            "Lycée"
                            if str(cycle_en_cours).lower() in ("lycee", "lycée")
                            else "Collège"
                        )

                with col_top2:
                    index_defaut_cycle = 0 if cycle_en_cours == "Collège" else 1
                    cycle_vacation = st.selectbox(
                        "Cycle d'enseignement (Vacation)",
                        ["Collège", "Lycée"],
                        index=index_defaut_cycle,
                        key="vac_cycle_select",
                    )
                with col_top3:
                    mois_vacation = st.selectbox(
                        "Mois concerné par la vacation *",
                        MOIS_OPTIONS_PERIODE,
                        index=get_index_mois_courant(MOIS_OPTIONS_PERIODE, fallback=2),
                        key="vac_mois_select",
                    )

                taux_defaut = 2000.0 if cycle_vacation == "Lycée" else 1500.0
                if (
                    st.session_state.get("vac_last_cycle") != cycle_vacation
                    or "vac_taux_horaire" not in st.session_state
                ):
                    st.session_state["vac_last_cycle"] = cycle_vacation
                    st.session_state["vac_taux_horaire"] = taux_defaut

                num_mois_vac, annee_mois_vac = extraire_periode_mois(mois_vacation)

                heures_auto = 0.0
                if prof_obj:
                    cahier_entries = (
                        db.query(CahierTexte)
                        .filter(CahierTexte.school_id == target_school_id)
                        .all()
                    )
                    classes_db = (
                        db.query(Classe).filter(Classe.school_id == target_school_id).all()
                    )
                    dict_classes_id = {c.id: c for c in classes_db}
                    matieres_db = (
                        db.query(Matiere).filter(Matiere.school_id == target_school_id).all()
                    )
                    dict_matieres_id = {m.id: m for m in matieres_db}

                    for entry in cahier_entries:
                        dt_c = parse_date_securisee(getattr(entry, "date_cours", None))
                        if not dt_c or dt_c.month != num_mois_vac or dt_c.year != annee_mois_vac:
                            continue

                        matched_ens_id = getattr(entry, "enseignant_id", None)
                        classe_entry = dict_classes_id.get(getattr(entry, "classe_id", None))

                        if not matched_ens_id and classe_entry and getattr(entry, "matiere_id", None):
                            matiere_obj_db = dict_matieres_id.get(entry.matiere_id)
                            nom_mat_db = (
                                str(
                                    getattr(matiere_obj_db, "libelle", "")
                                    or getattr(matiere_obj_db, "nom", "")
                                ).lower()
                                if matiere_obj_db
                                else ""
                            )
                            mat_attr = str(
                                getattr(prof_obj, "matieres_attribuees", "")
                                or getattr(prof_obj, "matieres", "")
                            ).lower()
                            cls_attr = str(
                                getattr(prof_obj, "classes_attribuees", "")
                                or getattr(prof_obj, "classes", "")
                            ).lower()
                            if (classe_entry.libelle.lower() in cls_attr) and (
                                nom_mat_db and nom_mat_db in mat_attr
                            ):
                                matched_ens_id = prof_obj.id

                        if not matched_ens_id:
                            auteur_e = getattr(entry, "auteur_saisie", "") or ""
                            contenu_e = getattr(entry, "contenu", "") or ""
                            titre_e = getattr(entry, "titre", "") or ""
                            texte_entree = f"{auteur_e} {contenu_e} {titre_e}".lower()
                            nom = str(getattr(prof_obj, "nom", "") or "").strip().lower()
                            prenom = str(getattr(prof_obj, "prenom", "") or "").strip().lower()
                            if (nom and nom in texte_entree) or (prenom and prenom in texte_entree):
                                matched_ens_id = prof_obj.id

                        if matched_ens_id == prof_obj.id:
                            c_cyc = getattr(classe_entry, "cycle", "") if classe_entry else ""
                            c_lib = getattr(classe_entry, "libelle", "") if classe_entry else ""
                            classe_str = f"{c_cyc} {c_lib}".lower()
                            is_lycee_cours = any(kw in classe_str for kw in MOTS_LYCEE_KW) or (
                                classe_entry and str(c_cyc).lower() in ["lycee", "lycée"]
                            )
                            cycle_nom = "Lycée" if is_lycee_cours else "Collège"

                            if cycle_nom == cycle_vacation:
                                duree_str = str(getattr(entry, "duree_seance", "1"))
                                chiffres = "".join(
                                    [c for c in duree_str if c.isdigit() or c == "."]
                                )
                                heures_auto += float(chiffres) if chiffres else 1.0

                col_calc1, col_calc2 = st.columns(2)
                with col_calc1:
                    taux_horaire = st.number_input(
                        "Taux Horaire (FCFA)",
                        min_value=0.0,
                        step=100.0,
                        key="vac_taux_horaire",
                    )
                    mode_saisie_heures = st.radio(
                        "Source du volume horaire",
                        ["Automatique (Cahier de texte)", "Saisie / Ajustement Manuel"],
                        horizontal=True,
                        key="vac_mode_heures",
                    )

                with col_calc2:
                    if mode_saisie_heures == "Automatique (Cahier de texte)":
                        nombre_heures = float(heures_auto)
                        st.info(f"📖 **Heures détectées ({mois_vacation}) :** {nombre_heures:g} h")
                    else:
                        nombre_heures = st.number_input(
                            "Nombre d'heures (Saisie / Ajustement manuel) *",
                            min_value=0.0,
                            step=0.5,
                            value=float(heures_auto),
                            key="vac_heures_manuelles",
                        )

                    montant_calcule = float(taux_horaire) * float(nombre_heures)
                    st.markdown(
                        f"💰 **Montant Total Calculé :** `{formater_fcfa(montant_calcule)} FCFA`"
                    )

                with st.form("form_valider_vacation"):
                    col_f1, col_f2 = st.columns(2)
                    with col_f1:
                        dernier_bon = (
                            db.query(Depense)
                            .filter(
                                Depense.school_id == target_school_id,
                                Depense.reference_piece.like("BC-VAC-%"),
                            )
                            .order_by(Depense.id.desc())
                            .first()
                        )
                        prochain_num = 1
                        if dernier_bon and dernier_bon.reference_piece:
                            try:
                                dernier_num = int(dernier_bon.reference_piece.split("-")[-1])
                                prochain_num = dernier_num + 1
                            except ValueError:
                                prochain_num = 1

                        defaut_ref_vac = f"BC-VAC-{prochain_num:03d}"
                        ref_piece = st.text_input(
                            "N° de Bon de Caisse / Pièce de paie *", value=defaut_ref_vac
                        )
                    with col_f2:
                        mode_paiement = st.selectbox(
                            "Mode de décaissement",
                            ["Espèces (Caisse)", "Virement Bancaire", "Mynita (Mobile Money)"],
                        )
                        date_depense = st.date_input(
                            "Date du versement", value=datetime.now().date()
                        )

                    submitted_vac = st.form_submit_button(
                        "💾 Valider et Enregistrer la Vacation", type="primary"
                    )
                    if submitted_vac:
                        ref_clean = ref_piece.strip()
                        libelle_final = (
                            f"Salaire Vacation ({cycle_vacation}) - {enseignant_concerne} "
                            f"(Mois : {mois_vacation}) [{nombre_heures:g}h @ {formater_fcfa(taux_horaire)}F] "
                            f"[{mode_paiement}]"
                        )
                        if (
                            not liste_profs
                            or enseignant_concerne == "Aucun enseignant enregistré"
                        ):
                            st.error("⚠️ Aucun enseignant sélectionné.")
                        elif nombre_heures <= 0 or montant_calcule <= 0:
                            st.error("⚠️ Veuillez saisir un volume horaire et un montant supérieurs à zéro.")
                        elif not ref_clean:
                            st.error("⚠️ Le numéro de bon de caisse est obligatoire.")
                        else:
                            _enregistrer_depense_securisee(
                                db=db,
                                target_school_id=target_school_id,
                                cycle_en_cours=cycle_en_cours,
                                libelle_final=libelle_final,
                                montant_val=montant_calcule,
                                categorie="Salaires Fixes & Personnel",
                                ref_clean=ref_clean,
                                date_obj=date_depense,
                                username_connecte=username_connecte,
                                verifier_meme_jour=False,
                                verifier_meme_mois_paie=True,
                                mois_paie_libelle=f"Mois : {mois_vacation}",
                                action_audit=f"Versement Vacation : {libelle_final} ({formater_fcfa(montant_calcule)} FCFA)",
                                message_succes="✅ Vacation enregistrée avec succès !",
                            )

            else:
                ref_auto_classique = generer_prochaine_reference_piece(db, target_school_id)
                with st.form("form_add_depense_classique"):
                    col1, col2 = st.columns(2)
                    with col1:
                        libelle_depense = st.text_input(
                            "Libellé / Motif de la dépense *",
                            placeholder="Ex: Recharge Compteur",
                        )
                        montant = st.number_input(
                            "Montant (FCFA) *", min_value=0.0, step=1000.0, value=0.0
                        )
                        categorie = st.selectbox(
                            "Catégorie",
                            [
                                "Charges administratives",
                                "Fournitures scolaires",
                                "Maintenance & Réparations",
                                "Énergie & Eau",
                                "Divers",
                            ],
                        )
                    with col2:
                        ref_piece = st.text_input(
                            "N° de Pièce Justificative / Facture *",
                            value=ref_auto_classique,
                            help="Rempli automatiquement selon la dernière pièce enregistrée.",
                        )
                        mode_paiement = st.selectbox(
                            "Mode de décaissement",
                            ["Espèces", "Chèque", "Virement Bancaire", "Mynita (Mobile Money)"],
                        )
                        date_depense = st.date_input(
                            "Date de la dépense", value=datetime.now().date()
                        )

                    submitted = st.form_submit_button("💾 Valider et Enregistrer", type="primary")
                    if submitted:
                        ref_clean = ref_piece.strip()
                        libelle_final = f"{libelle_depense.strip()} [{mode_paiement}]"
                        if not libelle_depense.strip() or montant <= 0:
                            st.error("⚠️ Veuillez renseigner des informations valides.")
                        elif not ref_clean:
                            st.error("⚠️ Le numéro de pièce justificative est obligatoire.")
                        else:
                            _enregistrer_depense_securisee(
                                db=db,
                                target_school_id=target_school_id,
                                cycle_en_cours=cycle_en_cours,
                                libelle_final=libelle_final,
                                montant_val=montant,
                                categorie=categorie,
                                ref_clean=ref_clean,
                                date_obj=date_depense,
                                username_connecte=username_connecte,
                                verifier_meme_jour=True,
                                verifier_meme_mois_paie=False,
                                action_audit=f"Dépense : {libelle_final} ({formater_fcfa(montant)} FCFA)",
                                message_succes="✅ Dépense enregistrée avec succès !",
                            )

        with tab_mynita:
            st.markdown(
                f"### 📲 Décaissement Rapide via **Mynita (Mobile Money)** — **{school_name}**"
            )
            st.markdown(
                "Sélectionnez l'enseignant et le mois concerné : le montant net et le numéro "
                "du bénéficiaire se remplissent automatiquement."
            )

            index_mois_mynita = get_index_mois_courant(MOIS_OPTIONS_PERIODE, fallback=2)

            col_sel1, col_sel2 = st.columns(2)
            with col_sel1:
                beneficiaire_mynita = st.selectbox(
                    "Bénéficiaire (Personnel / Enseignant) *",
                    options=(liste_profs if liste_profs else ["Aucun personnel disponible"]),
                    key="sel_prof_mynita",
                )
            with col_sel2:
                mois_mynita = st.selectbox(
                    "Mois concerné",
                    MOIS_OPTIONS_PERIODE,
                    index=index_mois_mynita,
                    key="sel_mois_mynita",
                )

            montant_net_exact = calculer_net_exact_depuis_paie(
                db, target_school_id, beneficiaire_mynita, mois_mynita
            )

            prof_selectionne_obj = next(
                (e for e in enseignants_db if f"{e.nom} {e.prenom}".strip() == beneficiaire_mynita),
                None,
            )
            tel_auto = ""
            if prof_selectionne_obj:
                tel_auto = (
                    getattr(prof_selectionne_obj, "telephone", "")
                    or getattr(prof_selectionne_obj, "phone", "")
                    or ""
                )

            with st.form("form_paiement_mynita_auto"):
                col_m1, col_m2 = st.columns(2)
                with col_m1:
                    montant_mynita = st.number_input(
                        "Montant du transfert Mynita (FCFA) *",
                        min_value=0.0,
                        step=500.0,
                        value=float(montant_net_exact),
                    )
                    numero_expediteur = st.text_input(
                        "N° Caisse École / Expéditeur Mynita (Saisie libre)",
                        placeholder="Ex: 96 00 00 00",
                    )

                with col_m2:
                    dernier_mynita = (
                        db.query(Depense)
                        .filter(
                            Depense.school_id == target_school_id,
                            Depense.reference_piece.like("MYNITA-%"),
                        )
                        .order_by(Depense.id.desc())
                        .first()
                    )
                    prochain_num_m = 1
                    if dernier_mynita and dernier_mynita.reference_piece:
                        try:
                            prochain_num_m = int(dernier_mynita.reference_piece.split("-")[-1]) + 1
                        except ValueError:
                            prochain_num_m = 1
                    defaut_ref_mynita = f"MYNITA-{prochain_num_m:03d}"

                    ref_mynita = st.text_input(
                        "Référence / N° de Reçu Mynita *", value=defaut_ref_mynita
                    )
                    numero_beneficiaire = st.text_input(
                        "N° de téléphone Mynita du bénéficiaire (Récepteur) *",
                        value=str(tel_auto),
                        placeholder="Ex: +227...",
                    )
                    date_mynita = st.date_input(
                        "Date du transfert Mynita",
                        value=datetime.now().date(),
                        key="date_mynita_picker",
                    )

                submitted_mynita = st.form_submit_button(
                    "🚀 Valider et Exécuter le Paiement Mynita", type="primary"
                )
                if submitted_mynita:
                    ref_clean_m = ref_mynita.strip()
                    libelle_mynita_final = (
                        f"Paiement Mynita - {beneficiaire_mynita} (Mois : {mois_mynita}) "
                        f"[Caisse/Exp: {numero_expediteur} -> Vers: {numero_beneficiaire}]"
                    )

                    if montant_mynita <= 0:
                        st.error("⚠️ Le montant du transfert Mynita doit être supérieur à zéro.")
                    elif not ref_clean_m:
                        st.error("⚠️ La référence Mynita est obligatoire.")
                    elif not numero_beneficiaire.strip():
                        st.error("⚠️ Le numéro de téléphone du bénéficiaire est obligatoire.")
                    else:
                        _enregistrer_depense_securisee(
                            db=db,
                            target_school_id=target_school_id,
                            cycle_en_cours=cycle_en_cours,
                            libelle_final=libelle_mynita_final,
                            montant_val=montant_mynita,
                            categorie="Salaires Fixes & Personnel",
                            ref_clean=ref_clean_m,
                            date_obj=date_mynita,
                            username_connecte=username_connecte,
                            verifier_meme_jour=False,
                            verifier_meme_mois_paie=True,
                            mois_paie_libelle=f"Mois : {mois_mynita}",
                            action_audit=(
                                f"Transfert Mynita (Caisse: {numero_expediteur} -> "
                                f"{numero_beneficiaire}) vers {beneficiaire_mynita} "
                                f"({formater_fcfa(montant_mynita)} FCFA) - Réf: {ref_clean_m}"
                            ),
                            module_audit="Gestion Mynita & Trésorerie",
                            message_succes=(
                                f"✅ Paiement Mynita de **{formater_fcfa(montant_mynita)} FCFA** "
                                f"validé pour **{beneficiaire_mynita}** (Réf: `{ref_clean_m}`) !"
                            ),
                        )

        with tab_historique:
            st.markdown(
                f"### Historique & Contre-Passation — **{school_name} ({cycle_en_cours})**"
            )
            query_depenses = db.query(Depense).filter(Depense.cycle == cycle_en_cours)
            if not is_super_admin and school_id:
                query_depenses = query_depenses.filter(Depense.school_id == school_id)
            depenses_list = query_depenses.order_by(Depense.date_depense.desc()).all()

            if not depenses_list:
                st.info(f"📌 Aucune sortie enregistrée pour le cycle **{cycle_en_cours}**.")
            else:
                total_depenses = sum(float(d.montant or 0.0) for d in depenses_list)
                st.metric(
                    "💵 Total des Charges, Salaires & Paiements du Cycle",
                    f"{formater_fcfa(total_depenses)} FCFA",
                )
                st.markdown("---")

                for d in depenses_list:
                    ref_p = (
                        d.reference_piece
                        if hasattr(d, "reference_piece") and d.reference_piece
                        else "Sans référence"
                    )
                    col_d1, col_d2, col_d3, col_d4 = st.columns([2, 1.5, 2.5, 1.5])
                    col_d1.write(f"**Pièce :** `{ref_p}`")
                    col_d2.write(f"**Montant :** {formater_fcfa(d.montant)} F")
                    col_d3.write(f"**Motif :** {d.libelle} *({d.categorie})*")

                    with col_d4:
                        if not str(ref_p).startswith("AVOIR-"):
                            if profil_autorise_annulation:
                                sub_col1, sub_col2 = st.columns(2)
                                with sub_col1:
                                    if st.button("🔄", key=f"contre_{d.id}", help="Contre-passer (Avoir)"):
                                        montant_d = float(d.montant or 0.0)
                                        depense_avoir = Depense(
                                            school_id=target_school_id,
                                            cycle=cycle_en_cours,
                                            libelle=f"CONTRE-PASSATION (Avoir) - Réf: {ref_p} ({d.libelle})",
                                            montant=-montant_d,
                                            categorie=d.categorie,
                                            reference_piece=f"AVOIR-{ref_p}",
                                            date_depense=datetime.now(),
                                            auteur=username_connecte,
                                        )
                                        db.add(depense_avoir)
                                        log_action_erp(
                                            module="Gestion des Dépenses & Acomptes",
                                            action=f"Contre-passation pièce {ref_p} ({formater_fcfa(montant_d)} FCFA)",
                                            statut="Critique",
                                            valeur_avant=f"{formater_fcfa(montant_d)} FCFA",
                                            valeur_apres=f"-{formater_fcfa(montant_d)} FCFA",
                                        )
                                        db.commit()
                                        st.success("✅ Contre-passation effectuée !")
                                        st.rerun()
                                with sub_col2:
                                    if st.button(
                                        "🗑️",
                                        key=f"suppr_{d.id}",
                                        help="Supprimer définitivement (Admin uniquement)",
                                    ):
                                        montant_d_suppr = float(d.montant or 0.0)
                                        log_action_erp(
                                            module="Gestion des Dépenses & Acomptes",
                                            action=f"Suppression dépense {ref_p} ({formater_fcfa(montant_d_suppr)} FCFA)",
                                            statut="Critique",
                                            valeur_avant=f"{formater_fcfa(montant_d_suppr)} FCFA",
                                            valeur_apres="Supprimé",
                                        )
                                        db.delete(d)
                                        db.commit()
                                        st.success("✅ Dépense supprimée !")
                                        st.rerun()
                            else:
                                st.caption("🔒 Consultation seule")

    except Exception as e:
        db.rollback()
        st.error(f"Erreur technique : {e}")
    finally:
        db.close()


afficher_depenses = afficher_depenses
afficher_gestion_depenses = afficher_depenses