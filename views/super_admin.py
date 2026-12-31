from datetime import datetime, timedelta
import logging
import urllib.parse

import bcrypt
import pandas as pd
from sqlalchemy import func
import streamlit as st

from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import Eleve, School, User
from database.queries import get_classes_cached, get_matieres_cached

logger = logging.getLogger(__name__)


def _normalize_dt(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, datetime.min.time())


def _restore_super_admin_context():
    prev_id = st.session_state.pop("super_admin_previous_school_id", None)
    prev_name = st.session_state.pop("super_admin_previous_school_name", None)
    prev_code = st.session_state.pop("super_admin_previous_school_code", None)
    st.session_state["super_admin_impersonating"] = False
    st.session_state["school_id"] = prev_id
    st.session_state["school_name"] = prev_name or "Gestion Scolaire Pro"
    if prev_code:
        st.session_state["school_code"] = prev_code
    else:
        st.session_state.pop("school_code", None)
    st.cache_data.clear()
    logger.info(
        "Super-admin '%s' a quitté le contexte tenant (retour school_id=%s)",
        st.session_state.get("username"),
        prev_id,
    )


def afficher_super_admin():
    # --- Injection CSS pour un design Premium Super Admin ---
    st.markdown(
        """
        <style>
        .super-admin-card {
            background: linear-gradient(135deg, #111827 0%, #374151 100%);
            border-radius: 12px;
            padding: 20px;
            color: white;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.2);
            margin-bottom: 25px;
            display: flex;
            align-items: center;
            border-left: 5px solid #f59e0b; /* Liseré doré (Privilège) */
        }
        .super-admin-card h2 { margin: 0; color: #ffffff; font-weight: 600; font-size: 1.8rem; padding-bottom: 5px; }
        .super-admin-card p { margin: 0; opacity: 0.9; font-size: 1rem; color: #e2e8f0; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if not bool(st.session_state.get("is_super_admin", False)):
        st.warning("⚠️ Accès strictement réservé au Super Administrateur.")
        return

    # --- En-tête Design ---
    st.markdown(
        """
        <div class="super-admin-card">
            <div style="font-size: 3.5rem; margin-right: 25px;">🌐</div>
            <div>
                <h2>Administration Globale (Tenants)</h2>
                <p>Pilotage centralisé des établissements, gestion des abonnements et auto-suspension.</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.get("super_admin_impersonating"):
        col_imp1, col_imp2 = st.columns([3, 1])
        with col_imp1:
            st.info(
                f"🧭 Mode inspection actif sur l'établissement : "
                f"**{st.session_state.get('school_name')}** (ID: `{st.session_state.get('school_id')}`)"
            )
        with col_imp2:
            if st.button("↩️ Quitter le tenant", key="exit_tenant_impersonation"):
                _restore_super_admin_context()
                st.rerun()

    db = SessionLocal()
    try:
        # =========================================================
        # 🧹 AUTO-NETTOYAGE BLINDÉ : DÉSACTIVATION DES COMPTES EXPIRÉS
        # =========================================================
        aujourd_hui = datetime.now()
        ecoles_actives = db.query(School).filter(School.actif == True).all()
        nb_suspendus = 0

        for ecole in ecoles_actives:
            dates_a_verifier = [
                getattr(ecole, "date_expiration", None),
                getattr(ecole, "trial_expires_at", None),
                getattr(ecole, "date_fin_essai", None),
            ]
            dates_valides = [
                dt for d in dates_a_verifier if (dt := _normalize_dt(d)) is not None
            ]

            if dates_valides and max(dates_valides) < aujourd_hui:
                ecole.actif = False
                utilisateurs_ecole = (
                    db.query(User).filter(User.school_id == ecole.id).all()
                )
                for u in utilisateurs_ecole:
                    if hasattr(u, "actif"):
                        u.actif = False
                nb_suspendus += 1

        if nb_suspendus > 0:
            db.commit()
            st.toast(
                f"🔒 {nb_suspendus} établissement(s) expiré(s) automatiquement suspendu(s) !"
            )
            st.rerun()
        # =========================================================

        # --- 1. KPI'S GLOBAUX DU SUPER ADMIN ---
        total_ecoles = db.query(School).count()
        total_eleves_plateforme = (
            db.query(Eleve).filter(Eleve.deleted_at.is_(None)).count()
        )
        total_users_plateforme = db.query(User).count()

        kpi1, kpi2, kpi3 = st.columns(3)
        with kpi1:
            st.metric(
                "🏢 Établissements Partenaires",
                f"{total_ecoles}",
                delta="Actifs / Inscrits",
            )
        with kpi2:
            st.metric(
                "👨‍🎓 Élèves (Global Plateforme)",
                f"{total_eleves_plateforme}",
                delta="Tous tenants",
            )
        with kpi3:
            st.metric(
                "👤 Utilisateurs Totaux",
                f"{total_users_plateforme}",
                delta="Sécurité IAM",
            )

        st.markdown("---")

        # --- 2. SECTION DE SÉCURITÉ GLOBALE ---
        with st.expander(
            "🔒 Sécurité et Mises à jour globales des comptes", expanded=False
        ):
            st.markdown(
                "Si vous avez des comptes administrateurs ou censeurs créés avant la "
                "mise en place de la sécurité, forcez ici l'exigence d'un changement "
                "de mot de passe à leur prochaine connexion."
            )
            confirmer_force_mdp = st.checkbox(
                "Je confirme vouloir forcer le changement de mot de passe pour tous les comptes non super-admin.",
                key="confirm_force_pwd_reset",
            )
            if st.button(
                "🔑 Forcer le changement de mot de passe pour TOUS les administrateurs existants",
                type="primary",
                disabled=not confirmer_force_mdp,
            ):
                db_sec_all = SessionLocal()
                try:
                    cibles_q = db_sec_all.query(User).filter(User.role != "super_admin")
                    nb_cibles = cibles_q.count()
                    nb_maj = cibles_q.update(
                        {User.changer_mdp_requis: True}, synchronize_session=False
                    )

                    log_action_erp(
                        module="Super Admin",
                        action=(
                            f"Forçage global du changement de mot de passe pour "
                            f"{nb_maj}/{nb_cibles} utilisateurs (initié par "
                            f"{st.session_state.get('username')})."
                        ),
                        statut="Critique",
                        valeur_avant="Sécurité standard",
                        valeur_apres="Mise à jour obligatoire du mot de passe",
                    )

                    db_sec_all.commit()
                    st.success(
                        f"✅ Succès ! {nb_maj} compte(s) configuré(s) pour exiger un changement de mot de passe."
                    )
                except Exception as ex:
                    db_sec_all.rollback()
                    st.error(f"Erreur lors de la mise à jour globale : {ex}")
                finally:
                    db_sec_all.close()

        st.markdown("---")

        # --- 3. AFFICHAGE DES DERNIERS ACCÈS CRÉÉS (WHATSAPP) ---
        if "last_created_credentials" in st.session_state:
            cred = st.session_state["last_created_credentials"]
            st.success(
                f"✅ Compte généré avec succès pour **{cred['school_name']}** !"
            )

            lien_plateforme = "https://app.gestionscolairepro.com"
            msg = (
                f"Bonjour, votre espace de gestion pour l'établissement "
                f"*{cred['school_name']}* est actif sur la plateforme Gestion Scolaire Pro.\n\n"
                f"🔗 *Lien d'accès* : {lien_plateforme}\n"
                f"👤 *Identifiant* : {cred['username']}\n"
                f"🔑 *Mot de passe provisoire* : {cred['password']}\n\n"
                f"⚠️ Un changement de mot de passe vous sera demandé à la première connexion."
            )
            encoded_msg = urllib.parse.quote(msg)

            raw_contacts = str(cred.get("contacts", ""))
            liste_brute = [
                p.strip()
                for p in raw_contacts.replace(",", "/").replace("-", "/").split("/")
                if p.strip()
            ]

            numeros_valides = []
            for num in liste_brute:
                clean_num = "".join(filter(str.isdigit, num))
                if len(clean_num) == 8:
                    clean_num = "227" + clean_num
                if len(clean_num) >= 8:
                    numeros_valides.append((num, clean_num))

            col_wa1, col_wa2 = st.columns([2, 1])
            with col_wa1:
                if numeros_valides:
                    if len(numeros_valides) > 1:
                        choix_label = st.selectbox(
                            "📱 Cet établissement a plusieurs numéros. Lequel voulez-vous utiliser pour WhatsApp ?",
                            options=[n[0] for n in numeros_valides],
                            key="select_whatsapp_number",
                        )
                        selected_clean = next(
                            n[1] for n in numeros_valides if n[0] == choix_label
                        )
                    else:
                        choix_label, selected_clean = numeros_valides[0]

                    wa_url = f"https://wa.me/{selected_clean}?text={encoded_msg}"
                    st.markdown(
                        f"""
                        <a href="{wa_url}" target="_blank" style="display:inline-block;background-color:#25D366;color:white;padding:10px 20px;border-radius:5px;text-decoration:none;font-weight:bold;margin-bottom:10px;">
                            📲 Envoyer les accès par WhatsApp au {choix_label}
                        </a>
                        """,
                        unsafe_allow_html=True,
                    )
                else:
                    st.warning(
                        "⚠️ Aucun numéro de téléphone valide n'a été renseigné pour ce contact."
                    )

            with col_wa2:
                if st.button("Fermer cet encadré"):
                    del st.session_state["last_created_credentials"]
                    st.rerun()

            st.text_area(
                "Copier le message d'accès (si besoin) :", value=msg, height=140
            )
            st.markdown("---")

        # --- Déclaration des onglets ---
        tab1, tab2 = st.tabs(
            [
                "🏫 Gestion des Établissements & Abonnements",
                "➕ Enregistrer un Nouvel Établissement",
            ]
        )

        with tab1:
            st.markdown("### Liste des Établissements Partenaires")

            ecoles = db.query(School).order_by(School.id.asc()).all()
            if not ecoles:
                st.info(
                    "Aucun établissement enregistré pour le moment sur la plateforme."
                )
            else:
                for ecole in ecoles:
                    statut_texte = (
                        "✅ Actif"
                        if getattr(ecole, "actif", True)
                        else "⛔ Suspendu"
                    )
                    badge_essai = (
                        " 🧪 [ESSAI]" if getattr(ecole, "is_trial", False) else ""
                    )

                    nb_eleves_ecole = (
                        db.query(Eleve)
                        .filter(
                            Eleve.school_id == ecole.id,
                            Eleve.deleted_at.is_(None),
                        )
                        .count()
                    )

                    with st.expander(
                        f"🏫 {ecole.nom}{badge_essai} (ID: {ecole.id}) [Code: {ecole.code}] "
                        f"— Statut : {statut_texte} | Élèves : {nb_eleves_ecole}"
                    ):
                        current_active_school = st.session_state.get("school_id")
                        if current_active_school == ecole.id:
                            st.success(
                                "🟢 Cet établissement est actuellement actif dans votre session de travail."
                            )
                        else:
                            if st.button(
                                f"🚀 Basculer vers {ecole.nom}",
                                key=f"switch_school_{ecole.id}",
                                type="primary",
                            ):
                                if not st.session_state.get(
                                    "super_admin_impersonating"
                                ):
                                    st.session_state[
                                        "super_admin_previous_school_id"
                                    ] = current_active_school
                                    st.session_state[
                                        "super_admin_previous_school_name"
                                    ] = st.session_state.get("school_name")
                                    st.session_state[
                                        "super_admin_previous_school_code"
                                    ] = st.session_state.get("school_code")
                                st.session_state["school_id"] = ecole.id
                                st.session_state["school_name"] = ecole.nom
                                st.session_state["school_code"] = getattr(
                                    ecole, "code", ""
                                )
                                st.session_state["super_admin_impersonating"] = True
                                st.cache_data.clear()
                                logger.info(
                                    "Super-admin '%s' bascule sur school_id=%s (%s)",
                                    st.session_state.get("username"),
                                    ecole.id,
                                    ecole.nom,
                                )
                                st.success(
                                    f"✅ Basculement réussi vers **{ecole.nom}** ! Redirection..."
                                )
                                st.rerun()

                        st.markdown("---")

                        with st.form(key=f"form_update_{ecole.id}"):
                            col1, col2 = st.columns(2)

                            with col1:
                                st.write(
                                    f"**Code :** {getattr(ecole, 'code', 'N/D')}"
                                )
                                st.write(
                                    f"**Sous-domaine :** `{getattr(ecole, 'subdomain', 'N/D')}`"
                                )
                                st.write(
                                    f"**Devise :** {getattr(ecole, 'devise', 'N/D')}"
                                )
                                st.write(
                                    f"**Adresse :** {getattr(ecole, 'adresse', 'N/D')}"
                                )
                                st.write(
                                    f"**Contacts :** {getattr(ecole, 'contacts', 'N/D')}"
                                )
                                if getattr(ecole, "is_trial", False):
                                    st.warning("🧪 Compte en mode Essai / Démo")
                                    if (
                                        hasattr(ecole, "trial_expires_at")
                                        and ecole.trial_expires_at
                                    ):
                                        st.write(
                                            f"**Fin d'essai :** {ecole.trial_expires_at.strftime('%d/%m/%Y')}"
                                        )

                            with col2:
                                date_exp_actuelle = getattr(
                                    ecole, "date_expiration", None
                                )
                                statut_actuel = getattr(ecole, "actif", True)

                                if not date_exp_actuelle:
                                    date_exp_actuelle = datetime.now() + timedelta(
                                        days=30
                                    )

                                nouveau_statut_actif = st.checkbox(
                                    "Établissement Actif",
                                    value=statut_actuel,
                                    key=f"actif_{ecole.id}",
                                )

                                if isinstance(date_exp_actuelle, datetime):
                                    d_val = date_exp_actuelle.date()
                                else:
                                    d_val = (
                                        datetime.now().date() + timedelta(days=30)
                                    )

                                nouvelle_date_exp = st.date_input(
                                    "Date limite d'accès / Fin d'abonnement",
                                    value=d_val,
                                    key=f"exp_{ecole.id}",
                                )

                                submitted_update = st.form_submit_button(
                                    "💾 Mettre à jour l'établissement"
                                )
                                if submitted_update:
                                    ecole_maj = (
                                        db.query(School)
                                        .filter(School.id == ecole.id)
                                        .first()
                                    )
                                    if ecole_maj:
                                        ecole_maj.actif = nouveau_statut_actif
                                        ecole_maj.date_expiration = (
                                            datetime.combine(
                                                nouvelle_date_exp,
                                                datetime.min.time(),
                                            )
                                        )

                                        utilisateurs_ecole = (
                                            db.query(User)
                                            .filter(User.school_id == ecole.id)
                                            .all()
                                        )
                                        for u in utilisateurs_ecole:
                                            if hasattr(u, "actif"):
                                                u.actif = nouveau_statut_actif

                                        log_action_erp(
                                            module="Gestion des Tenants",
                                            action=(
                                                f"Mise à jour des droits pour "
                                                f"l'établissement {ecole_maj.nom}"
                                            ),
                                            statut=(
                                                "Critique"
                                                if not nouveau_statut_actif
                                                else "Succès"
                                            ),
                                            valeur_avant=(
                                                f"Actif: {statut_actuel} | "
                                                f"Exp: {d_val}"
                                            ),
                                            valeur_apres=(
                                                f"Actif: {nouveau_statut_actif} | "
                                                f"Exp: {nouvelle_date_exp}"
                                            ),
                                        )

                                        db.commit()
                                        st.success(
                                            f"✅ Paramètres mis à jour pour {ecole_maj.nom} !"
                                        )
                                        st.rerun()

                        st.markdown("---")
                        st.markdown(
                            "#### 👤 Gestion des Comptes Administrateurs / Censeurs"
                        )

                        utilisateurs_ecole = (
                            db.query(User)
                            .filter(User.school_id == ecole.id)
                            .all()
                        )
                        if utilisateurs_ecole:
                            noms_vus_super = set()
                            for u in utilisateurs_ecole:
                                if u.username not in noms_vus_super:
                                    noms_vus_super.add(u.username)
                                    st.markdown(
                                        f"- **Utilisateur :** `{u.username}` | "
                                        f"**Rôle :** `{u.role}` | "
                                        f"**Mot de passe à changer :** "
                                        f"`{'Oui' if u.changer_mdp_requis else 'Non'}`"
                                    )
                        else:
                            st.warning(
                                "⚠️ Aucun compte utilisateur n'est encore associé à cet établissement."
                            )

                        with st.form(key=f"form_admin_existant_{ecole.id}"):
                            st.write(
                                "Créer ou réinitialiser un accès administrateur pour cette école :"
                            )
                            adm_username = st.text_input(
                                "Identifiant de connexion",
                                key=f"adm_user_{ecole.id}",
                            )
                            adm_password = st.text_input(
                                "Mot de passe provisoire",
                                type="password",
                                key=f"adm_pass_{ecole.id}",
                            )
                            btn_save_adm = st.form_submit_button(
                                "Créer / Réinitialiser le compte Admin"
                            )

                            if btn_save_adm:
                                if not adm_username.strip() or not adm_password.strip():
                                    st.error(
                                        "Veuillez renseigner l'identifiant et le mot de passe."
                                    )
                                elif len(adm_password) < 6:
                                    st.error(
                                        "Le mot de passe provisoire doit contenir au moins 6 caractères."
                                    )
                                else:
                                    existing_usr = (
                                        db.query(User)
                                        .filter(
                                            func.lower(User.username)
                                            == func.lower(adm_username.strip())
                                        )
                                        .first()
                                    )
                                    if existing_usr:
                                        if existing_usr.school_id == ecole.id:
                                            existing_usr.password = bcrypt.hashpw(
                                                adm_password.encode("utf-8"),
                                                bcrypt.gensalt(),
                                            ).decode("utf-8")
                                            existing_usr.role = "admin"
                                            existing_usr.changer_mdp_requis = True

                                            log_action_erp(
                                                module="Gestion des Tenants",
                                                action=(
                                                    f"Réinitialisation du compte "
                                                    f"administrateur '{adm_username.strip()}' "
                                                    f"pour {ecole.nom}"
                                                ),
                                                statut="Critique",
                                                valeur_avant="Ancien mot de passe",
                                                valeur_apres=(
                                                    "Nouveau mot de passe provisoire exigé"
                                                ),
                                            )
                                            db.commit()

                                            st.session_state[
                                                "last_created_credentials"
                                            ] = {
                                                "school_name": ecole.nom,
                                                "username": adm_username.strip(),
                                                "password": adm_password.strip(),
                                                "contacts": ecole.contacts or "",
                                            }
                                            st.success(
                                                f"✅ Compte {adm_username.strip()} mis à jour avec succès !"
                                            )
                                            st.rerun()
                                        else:
                                            st.error(
                                                "⛔ Cet identifiant est déjà utilisé par un autre utilisateur dans une autre école."
                                            )
                                    else:
                                        hashed_p = bcrypt.hashpw(
                                            adm_password.encode("utf-8"),
                                            bcrypt.gensalt(),
                                        ).decode("utf-8")
                                        nouveau_compte = User(
                                            school_id=ecole.id,
                                            username=adm_username.strip(),
                                            password=hashed_p,
                                            role="admin",
                                            changer_mdp_requis=True,
                                        )
                                        db.add(nouveau_compte)

                                        log_action_erp(
                                            module="Gestion des Tenants",
                                            action=(
                                                f"Création d'un nouveau compte "
                                                f"administrateur '{adm_username.strip()}' "
                                                f"pour {ecole.nom}"
                                            ),
                                            statut="Succès",
                                            valeur_avant="Inexistant",
                                            valeur_apres=(
                                                "Compte actif avec mot de passe provisoire"
                                            ),
                                        )
                                        db.commit()

                                        st.session_state[
                                            "last_created_credentials"
                                        ] = {
                                            "school_name": ecole.nom,
                                            "username": adm_username.strip(),
                                            "password": adm_password.strip(),
                                            "contacts": ecole.contacts or "",
                                        }
                                        st.success(
                                            f"✅ Compte administrateur `{adm_username.strip()}` "
                                            f"créé avec succès pour {ecole.nom} !"
                                        )
                                        st.rerun()

        with tab2:
            st.markdown(
                "### Enregistrer un Nouvel Établissement et son Administrateur"
            )
            with st.form("form_create_school"):
                st.markdown("#### 1. Informations de l'établissement")
                code_ecole = st.text_input(
                    "Code unique de l'établissement (ex: RAHMAT, CHALLENGE)"
                )
                nom_ecole = st.text_input("Nom de l'établissement")
                devise_ecole = st.text_input(
                    "Devise", value="Discipline - Qualité - Réussite"
                )
                adresse_ecole = st.text_input(
                    "Adresse / Quartier, Ville", value="Niamey, Niger"
                )
                contacts_ecole = st.text_input(
                    "Numéros de téléphone (séparés par /)"
                )

                periode_essai_jours = st.number_input(
                    "Période d'essai (en jours)",
                    min_value=1,
                    max_value=365,
                    value=14,
                )

                st.markdown("#### 2. Compte Administrateur / Censeur initial")
                admin_username = st.text_input(
                    "Identifiant de connexion (ex: admin_rahmat)"
                )
                admin_password = st.text_input(
                    "Mot de passe provisoire", type="password"
                )

                submitted_school = st.form_submit_button(
                    "Créer l'établissement et générer le compte"
                )

                if submitted_school:
                    if not nom_ecole.strip() or not code_ecole.strip():
                        st.error(
                            "⚠️ Le nom et le code unique de l'établissement sont obligatoires."
                        )
                    elif not admin_username.strip() or not admin_password.strip():
                        st.error(
                            "⚠️ L'identifiant et le mot de passe administrateur sont obligatoires."
                        )
                    elif len(admin_password) < 6:
                        st.error(
                            "⚠️ Le mot de passe provisoire doit contenir au moins 6 caractères."
                        )
                    else:
                        code_nettoye = code_ecole.strip().upper()
                        code_existant = (
                            db.query(School)
                            .filter(School.code == code_nettoye)
                            .first()
                        )

                        if code_existant:
                            st.error(
                                f"⚠️ Un établissement avec le code '{code_nettoye}' existe déjà."
                            )
                        else:
                            user_existant = (
                                db.query(User)
                                .filter(
                                    func.lower(User.username)
                                    == func.lower(admin_username.strip())
                                )
                                .first()
                            )

                            if user_existant:
                                st.error(
                                    f"⚠️ L'identifiant '{admin_username.strip()}' est déjà utilisé."
                                )
                            else:
                                date_expiration_val = datetime.now() + timedelta(
                                    days=periode_essai_jours
                                )

                                nouvelle_ecole = School(
                                    code=code_nettoye,
                                    nom=nom_ecole.strip(),
                                    devise=devise_ecole.strip(),
                                    adresse=adresse_ecole.strip(),
                                    contacts=contacts_ecole.strip(),
                                    actif=True,
                                    date_expiration=date_expiration_val,
                                    is_trial=True,
                                    trial_expires_at=date_expiration_val,
                                )
                                db.add(nouvelle_ecole)
                                db.commit()
                                db.refresh(nouvelle_ecole)

                                hashed_pwd = bcrypt.hashpw(
                                    admin_password.encode("utf-8"),
                                    bcrypt.gensalt(),
                                ).decode("utf-8")
                                nouvel_admin = User(
                                    school_id=nouvelle_ecole.id,
                                    username=admin_username.strip(),
                                    password=hashed_pwd,
                                    role="admin",
                                    changer_mdp_requis=True,
                                )
                                db.add(nouvel_admin)

                                log_action_erp(
                                    module="Gestion des Tenants",
                                    action=(
                                        f"Création du nouvel établissement "
                                        f"'{nom_ecole.strip()}' (Code: {code_nettoye})"
                                    ),
                                    statut="Succès",
                                    valeur_avant="Inexistant",
                                    valeur_apres=(
                                        f"Créé avec admin '{admin_username.strip()}' "
                                        f"(Essai {periode_essai_jours}j)"
                                    ),
                                )
                                db.commit()

                                st.session_state["last_created_credentials"] = {
                                    "school_name": nom_ecole.strip(),
                                    "username": admin_username.strip(),
                                    "password": admin_password.strip(),
                                    "contacts": contacts_ecole.strip(),
                                }

                                st.success(
                                    f"✅ L'établissement **{nom_ecole}** et son compte "
                                    f"administrateur ont été créés avec succès "
                                    f"(Essai de {periode_essai_jours} jours) !"
                                )
                                st.rerun()

    finally:
        db.close()


afficher_super_admin_global = afficher_super_admin