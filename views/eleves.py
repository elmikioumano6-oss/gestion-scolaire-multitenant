from datetime import datetime
import random
import string
import unicodedata
import urllib.parse
from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import Classe, Eleve, Paiement, School, User
import pandas as pd
from sqlalchemy.exc import IntegrityError
import streamlit as st
from werkzeug.security import generate_password_hash


def _normaliser_reduction(type_reduction, montant_reduction):
    """Normalise le type et le montant de réduction pour éviter tout résidu si type == 'Aucune'."""
    type_clean = (type_reduction or "Aucune").strip()
    if not type_clean or type_clean.lower() == "aucune":
        return "Aucune", 0.0
    try:
        montant_clean = float(montant_reduction or 0.0)
    except (TypeError, ValueError):
        montant_clean = 0.0
    return type_clean, max(0.0, montant_clean)


def generer_lien_whatsapp(telephone, nom_parent, nom_eleve, username, password_clair):
    """Prépare le lien WhatsApp avec le texte pré-formaté pour l'envoi des identifiants."""
    telephone_propre = str(telephone).replace(" ", "").replace("+", "")
    message = (
        f"Bonjour {nom_parent}, 👋\n\n"
        f"Nous vous confirmons l'inscription de *{nom_eleve}* au sein de notre établissement.\n\n"
        f"Afin de suivre sa scolarité en temps réel (notes, versements, reliquat), voici vos identifiants sécurisés pour accéder à l'Espace Famille :\n\n"
        f"🌐 *Lien* : https://app.gestionscolairepro.com\n"
        f"👤 *Utilisateur* : {username}\n"
        f"🔑 *Mot de passe* : {password_clair}\n\n"
        f"Veuillez modifier ce mot de passe lors de votre première connexion.\n\n"
        f"Cordialement,\n*La Direction*"
    )
    texte_encode = urllib.parse.quote(message)
    return f"https://wa.me/{telephone_propre}?text={texte_encode}"


def _tracer_audit_safe(module, action, statut="Succès", valeur_avant="", valeur_apres=""):
    """Appelle log_action_erp sans passer school_id ou username en keyword argument."""
    try:
        log_action_erp(
            module=module,
            action=action,
            statut=statut,
            valeur_avant=valeur_avant,
            valeur_apres=valeur_apres,
        )
    except TypeError:
        try:
            log_action_erp(module, action, statut)
        except Exception:
            pass
    except Exception:
        pass


def _normaliser_identite(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().split())


def verifier_doublon_eleve(db, ecole_active_id, matricule, nom, prenom, tuteur=None, classe_id=None):
    """
    Retourne (bloque, message) :
    - bloque=True  : doublon certain (matricule, identifiant parent ou élève déjà inscrit) -> bloque.
    - bloque=False avec message non vide : doublon probable (même nom + prénom) -> avertissement.
    """
    mat_clean = (matricule or "").strip().upper()
    nom_norm = _normaliser_identite(nom)
    prenom_norm = _normaliser_identite(prenom)
    tuteur_clean = "".join(ch for ch in (tuteur or "") if ch.isdigit())

    eleves_ecole = db.query(Eleve).filter(Eleve.school_id == ecole_active_id).all()

    for el in eleves_ecole:
        if (el.matricule or "").strip().upper() == mat_clean:
            statut_el = "archivé" if getattr(el, "deleted_at", None) else "actif"
            return (
                True,
                f"⛔ Le matricule **{mat_clean}** est déjà attribué à **{el.nom} {el.prenom}** ({statut_el}).",
            )

    for el in eleves_ecole:
        if getattr(el, "deleted_at", None) is not None:
            continue
        el_nom = _normaliser_identite(el.nom)
        el_prenom = _normaliser_identite(el.prenom)
        el_tuteur = "".join(ch for ch in (el.tuteur or "") if ch.isdigit())

        if el_nom == nom_norm and el_prenom == prenom_norm:
            meme_classe = classe_id is not None and el.classe_id == classe_id
            meme_tel = bool(tuteur_clean) and tuteur_clean == el_tuteur
            if meme_classe or meme_tel:
                return (
                    True,
                    f"⛔ L'élève **{el.nom} {el.prenom}** (Matricule : **{el.matricule}**) est déjà inscrit.",
                )
            return (
                False,
                f"⚠️ Attention : un élève portant le même nom et prénom (**{el.nom} {el.prenom}**, Mat. **{el.matricule}**) existe déjà dans l'établissement.",
            )

    return False, ""


def afficher_eleves(niveau_actif="Collège"):
    st.subheader("🎓 Inscription et Gestion des Élèves")
    st.markdown(
        "Enregistrement des effectifs avec création automatique des comptes parents, "
        "génération de liens WhatsApp, encaissement initial et régularisation des quittances."
    )
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)
    username = st.session_state.get("username", "")

    # 🔒 Confinement strict de l'admin Rahmat
    if username and "rahmat" in username.lower():
        is_super_admin = False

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

        tab_liste, tab_ajout, tab_regul = st.tabs([
            "📋 Liste des Élèves",
            "➕ Inscrire un Élève",
            "🧾 Régularisation des Reçus (Souches Papier)",
        ])

        # --- REQUÊTE COMMUNE AVEC ISOLATION MULTI-TENANT ---
        query = (
            db.query(Eleve)
            .join(Classe)
            .filter(Classe.cycle == niveau_actif, Eleve.deleted_at.is_(None))
        )

        if not is_super_admin and ecole_active_id:
            query = query.filter(Eleve.school_id == ecole_active_id)

        eleves = query.order_by(Eleve.nom).all()

        with tab_liste:
            st.markdown(f"### Effectifs Enregistrés — Établissement ({niveau_actif})")

            classes_filtre_db = (
                db.query(Classe)
                .filter(
                    Classe.school_id == ecole_active_id,
                    Classe.cycle == niveau_actif,
                    Classe.deleted_at.is_(None),
                )
                .order_by(Classe.libelle)
                .all()
            )
            options_filtre_classe = ["Toutes les classes"] + [
                c.libelle.strip() for c in classes_filtre_db if c.libelle
            ]

            col_filt1, col_filt2 = st.columns([2, 2])
            with col_filt1:
                classe_filtre_choisie = st.selectbox(
                    "Filtrer par classe",
                    options=options_filtre_classe,
                    key=f"filtre_classe_liste_{niveau_actif}",
                )

            if classe_filtre_choisie != "Toutes les classes":
                eleves_affiches = [
                    e
                    for e in eleves
                    if e.classe and (e.classe.libelle or "").strip() == classe_filtre_choisie
                ]
            else:
                eleves_affiches = eleves

            if eleves_affiches:
                total_eleves = len(eleves_affiches)
                garcons = sum(
                    1
                    for e in eleves_affiches
                    if getattr(e, "sexe", "").lower() in ["masculin", "m", "garçon"]
                )
                filles = sum(
                    1
                    for e in eleves_affiches
                    if getattr(e, "sexe", "").lower() in ["féminin", "f", "fille"]
                )

                kpi1, kpi2, kpi3 = st.columns(3)
                with kpi1:
                    st.metric("Total Élèves Inscrits", total_eleves)
                with kpi2:
                    st.metric("Garçons", garcons)
                with kpi3:
                    st.metric("Filles", filles)

                st.markdown("---")

            if not eleves_affiches:
                st.info(
                    f"Aucun élève inscrit pour **{classe_filtre_choisie}** ({niveau_actif})."
                )
            else:
                groupes_par_classe = {}
                for e in eleves_affiches:
                    nom_cls = (
                        e.classe.libelle.strip()
                        if e.classe and e.classe.libelle
                        else "Sans classe"
                    )
                    groupes_par_classe.setdefault(nom_cls, []).append(e)

                for nom_cls, liste_cls in groupes_par_classe.items():
                    st.markdown(f"#### 🏫 Classe : **{nom_cls}** ({len(liste_cls)} élève(s))")

                    cols = st.columns([1.3, 1.8, 1.8, 1.1, 1.8, 1.6, 1.4, 2])
                    cols[0].markdown("**Matricule**")
                    cols[1].markdown("**Nom**")
                    cols[2].markdown("**Prénom**")
                    cols[3].markdown("**Sexe**")
                    cols[4].markdown("**Classe**")
                    cols[5].markdown("**Tél Parent**")
                    cols[6].markdown("**Réduction**")
                    cols[7].markdown("**Actions**")
                    st.markdown("---")

                    for e in liste_cls:
                        montant_red = getattr(e, "montant_reduction", 0.0) or 0.0
                        red_str = (
                            f"{montant_red:,.0f}".replace(",", " ") if montant_red > 0 else "0"
                        )

                        c = st.columns([1.3, 1.8, 1.8, 1.1, 1.8, 1.6, 1.4, 2])
                        c[0].write(e.matricule or "N/D")
                        c[1].write(e.nom)
                        c[2].write(e.prenom)
                        c[3].write(e.sexe or "N/D")
                        c[4].write(e.classe.libelle if e.classe else "N/D")
                        c[5].write(e.tuteur or "Non renseigné")
                        c[6].write(f"{red_str} FCFA")

                        btn_col1, btn_col2 = c[7].columns(2)
                        with btn_col1:
                            if st.button(
                                "✏️", key=f"edit_eleve_{e.id}", help="Modifier cet élève"
                            ):
                                st.session_state[f"editing_eleve_{e.id}"] = True
                        with btn_col2:
                            if st.button(
                                "🗑️",
                                key=f"del_eleve_{e.id}",
                                help="Archiver (Soft Delete) cet élève",
                            ):
                                st.session_state[f"deleting_eleve_{e.id}"] = True

                        if st.session_state.get(f"deleting_eleve_{e.id}", False):
                            st.warning(
                                f"Voulez-vous vraiment archiver l'élève **{e.nom} {e.prenom}** ?"
                            )
                            c_del1, c_del2 = st.columns(2)
                            with c_del1:
                                if st.button(
                                    "Confirmer l'archivage",
                                    key=f"conf_del_el_{e.id}",
                                    type="primary",
                                ):
                                    e.deleted_at = datetime.now()
                                    db.commit()

                                    _tracer_audit_safe(
                                        module="Inscription Élèves",
                                        action=f"Archivage (Soft Delete) de l'élève {e.nom} {e.prenom} (Mat: {e.matricule})",
                                        statut="Critique",
                                        valeur_avant="Actif",
                                        valeur_apres="Archivé / Supprimé logiquement",
                                    )
                                    st.success("Élève archivé avec succès !")
                                    st.session_state[f"deleting_eleve_{e.id}"] = False
                                    st.rerun()
                            with c_del2:
                                if st.button("Annuler", key=f"canc_del_el_{e.id}"):
                                    st.session_state[f"deleting_eleve_{e.id}"] = False
                                    st.rerun()

                        if st.session_state.get(f"editing_eleve_{e.id}", False):
                            with st.form(key=f"form_edit_eleve_{e.id}"):
                                st.markdown(f"**Modifier l'élève : {e.nom} {e.prenom}**")

                                classes_dispo_edit = (
                                    db.query(Classe)
                                    .filter(
                                        Classe.school_id == ecole_active_id,
                                        Classe.cycle == niveau_actif,
                                        Classe.deleted_at.is_(None),
                                    )
                                    .all()
                                )
                                options_classes_edit = {
                                    cl.libelle: cl.id for cl in classes_dispo_edit
                                }
                                current_classe_name = (
                                    e.classe.libelle
                                    if e.classe and e.classe.libelle in options_classes_edit
                                    else list(options_classes_edit.keys())[0]
                                    if options_classes_edit
                                    else ""
                                )

                                new_matricule = st.text_input(
                                    "Matricule", value=e.matricule or ""
                                )
                                new_nom = st.text_input("Nom", value=e.nom or "")
                                new_prenom = st.text_input("Prénom", value=e.prenom or "")
                                new_tuteur = st.text_input(
                                    "Téléphone Parent / Tuteur (WhatsApp)",
                                    value=e.tuteur or "",
                                )

                                sexes = ["Masculin", "Féminin"]
                                idx_sexe = sexes.index(e.sexe) if e.sexe in sexes else 0
                                new_sexe = st.selectbox("Sexe", sexes, index=idx_sexe)

                                class_names = list(options_classes_edit.keys())
                                idx_cls = (
                                    class_names.index(current_classe_name)
                                    if current_classe_name in class_names
                                    else 0
                                )
                                new_classe_nom = st.selectbox(
                                    "Classe", class_names, index=idx_cls
                                )

                                types_red = [
                                    "Aucune",
                                    "Bourse scolaire",
                                    "Cas social",
                                    "Enfant d'enseignant",
                                    "Autre",
                                ]
                                idx_red = (
                                    types_red.index(e.type_reduction)
                                    if e.type_reduction in types_red
                                    else 0
                                )
                                new_type_red = st.selectbox(
                                    "Type de réduction", types_red, index=idx_red
                                )

                                new_montant_red = st.number_input(
                                    "Montant de la réduction (FCFA)",
                                    min_value=0.0,
                                    value=float(e.montant_reduction or 0.0),
                                    step=5000.0,
                                )

                                sub_edit = st.form_submit_button(
                                    "Enregistrer les modifications", type="primary"
                                )
                                canc_edit = st.form_submit_button("Annuler")

                                if sub_edit:
                                    if not new_nom or not new_prenom or not new_matricule:
                                        st.error(
                                            "Le nom, le prénom et le matricule sont obligatoires."
                                        )
                                    else:
                                        type_red_edit_clean, montant_red_edit_effectif = (
                                            _normaliser_reduction(new_type_red, new_montant_red)
                                        )
                                        ancienne_valeurs = (
                                            f"Nom: {e.nom}, Prénom: {e.prenom}, Mat: {e.matricule}, "
                                            f"Réd: {e.type_reduction or 'Aucune'} ({e.montant_reduction or 0.0})"
                                        )

                                        e.matricule = new_matricule.strip()
                                        e.nom = new_nom.upper().strip()
                                        e.prenom = new_prenom.strip()
                                        e.tuteur = new_tuteur.strip() if new_tuteur else None
                                        e.sexe = new_sexe
                                        e.classe_id = options_classes_edit[new_classe_nom]
                                        e.type_reduction = type_red_edit_clean
                                        e.montant_reduction = montant_red_edit_effectif
                                        db.commit()

                                        nouvelles_valeurs = (
                                            f"Nom: {e.nom}, Prénom: {e.prenom}, Mat: {e.matricule}, "
                                            f"Réd: {e.type_reduction} ({e.montant_reduction})"
                                        )
                                        _tracer_audit_safe(
                                            module="Inscription Élèves",
                                            action=f"Modification des informations de l'élève ID {e.id}",
                                            statut="Critique",
                                            valeur_avant=ancienne_valeurs,
                                            valeur_apres=nouvelles_valeurs,
                                        )

                                        st.success(
                                            "Informations de l'élève modifiées et tracées avec succès !"
                                        )
                                        st.session_state[f"editing_eleve_{e.id}"] = False
                                        st.rerun()
                                if canc_edit:
                                    st.session_state[f"editing_eleve_{e.id}"] = False
                                    st.rerun()
                        st.markdown("---")

        # ==========================================
        # ONGLET 2 : INSCRIPTION, ACOMPTE & WHATSAPP
        # ==========================================
        with tab_ajout:
            st.markdown("### Formulaire d'Inscription")

            classes_dispo = (
                db.query(Classe)
                .filter(
                    Classe.school_id == ecole_active_id,
                    Classe.cycle == niveau_actif,
                    Classe.deleted_at.is_(None),
                )
                .all()
            )

            if not classes_dispo:
                st.warning(
                    f"⚠️ Veuillez d'abord créer des classes pour le cycle **{niveau_actif}**."
                )
                return

            dict_classes = {c.libelle: c for c in classes_dispo}
            options_classes = list(dict_classes.keys())

            classe_choisie_nom = st.selectbox(
                "Sélectionner la classe *",
                options_classes,
                key=f"select_classe_inscription_{niveau_actif}",
            )
            classe_obj_selectionnee = dict_classes.get(classe_choisie_nom)

            if classe_obj_selectionnee:
                scol_ref = f"{float(classe_obj_selectionnee.frais_scolarite or 0.0):,.0f}".replace(
                    ",", " "
                )
                insc_ref = f"{float(classe_obj_selectionnee.frais_inscription or 0.0):,.0f}".replace(
                    ",", " "
                )
                coges_ref = (
                    f"{float(getattr(classe_obj_selectionnee, 'frais_coges', 0.0) or 0.0):,.0f}".replace(
                        ",", " "
                    )
                )
                trans_ref = f"{float(classe_obj_selectionnee.frais_transport or 0.0):,.0f}".replace(
                    ",", " "
                )
                cant_ref = f"{float(classe_obj_selectionnee.frais_cantine or 0.0):,.0f}".replace(
                    ",", " "
                )

                st.info(
                    f"📌 **Grille tarifaire officielle ({classe_choisie_nom})** :\n"
                    f"- Scolarité : **{scol_ref} F** | Inscription : **{insc_ref} F** | COGES : **{coges_ref} F**\n"
                    f"- Transport : **{trans_ref} F** | Cantine : **{cant_ref} F**"
                )

            with st.form("form_inscription_eleve"):
                st.markdown("#### 1. Informations de l'élève")
                col1, col2 = st.columns(2)
                with col1:
                    nom_e = st.text_input("Nom de l'élève *")
                    prenom_e = st.text_input("Prénom de l'élève *")
                with col2:
                    sexe_e = st.selectbox("Sexe", ["Masculin", "Féminin"])
                    matricule_e = st.text_input("Matricule de l'élève *")

                tuteur_e = st.text_input(
                    "Téléphone Parent (Format avec indicatif, ex: 22790000000) *"
                )

                st.markdown("#### 2. Encaissement Initial (Acompte / 1ère tranche)")
                st.caption(
                    "ℹ️ *Saisissez uniquement le montant payé AUJOURD'HUI. Le reliquat sera calculé automatiquement et pourra être payé plus tard dans le module **Encaissements**.*"
                )

                col_r1, col_r2 = st.columns(2)
                with col_r1:
                    defaut_recu = f"REC-{datetime.now().strftime('%Y%m%d%H%M%S')}"
                    numero_recu = st.text_input("Numéro de Reçu / Quittance *", value=defaut_recu)
                with col_r2:
                    mode_reglement = st.selectbox(
                        "Mode de règlement",
                        ["Espèces", "Mobile Money", "Virement Bancaire", "Chèque"],
                    )

                col_v1, col_v2, col_v3 = st.columns(3)
                with col_v1:
                    versement_inscription = st.number_input(
                        "Frais d'Inscription (Fixe)",
                        min_value=0.0,
                        value=float(classe_obj_selectionnee.frais_inscription or 0.0)
                        if classe_obj_selectionnee
                        else 0.0,
                        step=1000.0,
                        key=f"insc_val_{classe_choisie_nom}",
                    )
                with col_v2:
                    versement_scolarite = st.number_input(
                        "Scolarité / Tranche 1", min_value=0.0, value=0.0, step=5000.0
                    )
                with col_v3:
                    versement_autre = st.number_input(
                        "Autres frais (Cantine/Transport/COGES)",
                        min_value=0.0,
                        value=0.0,
                        step=5000.0,
                    )

                types_red = [
                    "Aucune",
                    "Bourse scolaire",
                    "Cas social",
                    "Enfant d'enseignant",
                    "Autre",
                ]
                type_red_choice = st.selectbox("Type de réduction", types_red)
                montant_red_val = st.number_input(
                    "Montant de la réduction (FCFA)", min_value=0.0, value=0.0, step=5000.0
                )

                submit_inscription = st.form_submit_button(
                    "💾 Enregistrer l'inscription et générer le compte parent", type="primary"
                )

                if submit_inscription:
                    if not nom_e or not prenom_e or not matricule_e or not tuteur_e or not numero_recu:
                        st.error(
                            "Veuillez remplir tous les champs obligatoires (*), y compris le numéro de reçu."
                        )
                    elif not classe_obj_selectionnee:
                        st.error("Veuillez sélectionner une classe valide.")
                    else:
                        bloque, msg_doublon = verifier_doublon_eleve(
                            db=db,
                            ecole_active_id=ecole_active_id,
                            matricule=matricule_e,
                            nom=nom_e,
                            prenom=prenom_e,
                            tuteur=tuteur_e,
                            classe_id=classe_obj_selectionnee.id,
                        )
                        if bloque:
                            st.error(msg_doublon)
                        else:
                            if msg_doublon:
                                st.warning(msg_doublon)
                            try:
                                username_parent = f"parent_{matricule_e.strip().lower()}"
                                password_clair = "".join(
                                    random.choices(string.ascii_letters + string.digits, k=8)
                                )
                                hashed_pw = generate_password_hash(password_clair)

                                parent_user = User(
                                    school_id=ecole_active_id,
                                    username=username_parent,
                                    password=hashed_pw,
                                    role="parent",
                                    changer_mdp_requis=True,
                                )
                                db.add(parent_user)
                                db.flush()

                                type_red_clean, montant_red_effectif = _normaliser_reduction(
                                    type_red_choice, montant_red_val
                                )

                                nouvel_eleve = Eleve(
                                    school_id=ecole_active_id,
                                    nom=nom_e.upper().strip(),
                                    prenom=prenom_e.strip(),
                                    matricule=matricule_e.strip(),
                                    sexe=sexe_e,
                                    classe_id=classe_obj_selectionnee.id,
                                    tuteur=tuteur_e.strip(),
                                    type_reduction=type_red_clean,
                                    montant_reduction=montant_red_effectif,
                                    parent_id=parent_user.id,
                                )
                                db.add(nouvel_eleve)
                                db.flush()

                                total_paye = (
                                    versement_inscription + versement_scolarite + versement_autre
                                )
                                if total_paye > 0:
                                    paiement = Paiement(
                                        school_id=ecole_active_id,
                                        reference_recu=numero_recu.strip(),
                                        eleve_id=nouvel_eleve.id,
                                        montant=total_paye,
                                        mode_reglement=mode_reglement,
                                        motif="Inscription et 1ère tranche",
                                        nom_payeur=tuteur_e.strip(),
                                        agent_caisse=username,
                                        date_paiement=datetime.now(),
                                    )
                                    db.add(paiement)

                                db.commit()

                                _tracer_audit_safe(
                                    module="Inscription Élèves",
                                    action=(
                                        f"Inscription de l'élève {nouvel_eleve.nom} {nouvel_eleve.prenom} "
                                        f"(Mat: {nouvel_eleve.matricule}) avec reçu {numero_recu}"
                                    ),
                                    statut="Succès",
                                )

                                st.success(
                                    "Élève inscrit avec succès, compte parent généré et reçu enregistré !"
                                )

                                lien_wa = generer_lien_whatsapp(
                                    tuteur_e,
                                    "Parent",
                                    f"{nouvel_eleve.prenom} {nouvel_eleve.nom}",
                                    username_parent,
                                    password_clair,
                                )
                                st.markdown(
                                    f"📱 [Envoyer les identifiants par WhatsApp]({lien_wa})",
                                    unsafe_allow_html=True,
                                )
                            except IntegrityError:
                                db.rollback()
                                st.error(
                                    "⛔ Doublon détecté en base de données (matricule ou identifiant déjà existant)."
                                )

        # ==========================================
        # ONGLET 3 : REPORT DES SOUCHES PAPIER (Manuel)
        # ==========================================
        with tab_regul:
            st.markdown("### 🧾 Report Manuel des Souches Papier (Reçus du Comptable)")
            st.markdown(
                "Sélectionnez un élève pour lui attribuer ou corriger le numéro de quittance conformément au carnet à souches papier."
            )
            st.markdown("---")

            list_tous_eleves = query.order_by(Eleve.nom).all()

            if not list_tous_eleves:
                st.info("Aucun élève enregistré pour ce cycle.")
            else:
                with st.form("form_report_souche_papier"):
                    col_s1, col_s2 = st.columns(2)
                    with col_s1:
                        eleve_selectionne = st.selectbox(
                            "Sélectionner l'élève (Matricule - Nom & Prénom)",
                            options=list_tous_eleves,
                            format_func=lambda el: (
                                f"{el.matricule} - {el.nom} {el.prenom} "
                                f"({el.classe.libelle if el.classe else 'Sans classe'})"
                            ),
                        )
                    with col_s2:
                        paiement_existant = (
                            db.query(Paiement)
                            .filter(Paiement.eleve_id == eleve_selectionne.id)
                            .first()
                        )
                        recu_actuel_val = (
                            paiement_existant.reference_recu
                            if paiement_existant and paiement_existant.reference_recu
                            else ""
                        )

                        saisie_souche_papier = st.text_input(
                            "Numéro de reçu du carnet papier *",
                            value=recu_actuel_val,
                            placeholder="Ex: N° 04521 ou REC-2026-001",
                        )

                    col_montant_1, col_montant_2 = st.columns(2)
                    with col_montant_1:
                        montant_saisi = st.number_input(
                            "Montant initial versé (FCFA)",
                            min_value=0.0,
                            value=float(paiement_existant.montant) if paiement_existant else 0.0,
                            step=5000.0,
                        )
                    with col_montant_2:
                        mode_saisi = st.selectbox(
                            "Mode de règlement d'origine",
                            ["Espèces", "Mobile Money", "Virement Bancaire", "Chèque"],
                            index=0,
                        )

                    btn_enregistrer_souche = st.form_submit_button(
                        "💾 Enregistrer la souche papier", type="primary"
                    )

                    if btn_enregistrer_souche:
                        ref_clean = (saisie_souche_papier or "").strip()
                        if not ref_clean:
                            st.error("Veuillez saisir le numéro de reçu du carnet papier.")
                        else:
                            try:
                                if paiement_existant:
                                    ancienne_ref = paiement_existant.reference_recu
                                    paiement_existant.reference_recu = ref_clean
                                    paiement_existant.montant = float(montant_saisi)
                                    paiement_existant.mode_reglement = mode_saisi
                                    db.commit()
                                    _tracer_audit_safe(
                                        module="Régularisation Reçus",
                                        action=f"Mise à jour souche papier élève ID {eleve_selectionne.id}",
                                        statut="Critique",
                                        valeur_avant=str(ancienne_ref),
                                        valeur_apres=ref_clean,
                                    )
                                else:
                                    nouveau_paiement = Paiement(
                                        school_id=ecole_active_id,
                                        reference_recu=ref_clean,
                                        eleve_id=eleve_selectionne.id,
                                        montant=float(montant_saisi),
                                        mode_reglement=mode_saisi,
                                        motif="Report souche papier",
                                        nom_payeur=eleve_selectionne.tuteur or "Parent",
                                        agent_caisse=username,
                                        date_paiement=datetime.now(),
                                    )
                                    db.add(nouveau_paiement)
                                    db.commit()
                                    _tracer_audit_safe(
                                        module="Régularisation Reçus",
                                        action=f"Ajout souche papier élève ID {eleve_selectionne.id}",
                                        statut="Succès",
                                        valeur_apres=ref_clean,
                                    )
                                st.success("Souche papier enregistrée avec succès !")
                                st.rerun()
                            except IntegrityError:
                                db.rollback()
                                st.error("⛔ Ce numéro de reçu est déjà utilisé.")
    finally:
        db.close()