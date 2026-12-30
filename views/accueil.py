from datetime import datetime, date, time, timedelta
import io
import pandas as pd
from database.db_config import SessionLocal
from database.models import (
    Classe,
    Depense,
    Eleve,
    Enseignant,
    JournalActivite,
    Paiement,
    School,
    User,
)
from sqlalchemy import and_, desc, func, or_
import streamlit as st


@st.cache_data(ttl=30)
def get_dashboard_stats(school_id, is_super_admin):
    """Récupère et met en cache toutes les métriques et indicateurs macroscopiques globaux."""
    db = SessionLocal()
    try:
        nom_ecole = "Plateforme Scolaire"
        devise_ecole = "Excellence - Travail - Succès"
        adresse_ecole = "Quartier, Niamey - Niger"
        contacts_ecole = "N/D"

        if school_id:
            ecole = db.query(School).filter(School.id == school_id).first()
            if ecole:
                nom_ecole = ecole.nom
                devise_ecole = ecole.devise or "Excellence - Travail - Succès"
                adresse_ecole = getattr(ecole, "adresse", "Quartier, Niamey - Niger")
                contacts_ecole = getattr(ecole, "contacts", "N/D")

        # Filtrage global de l'établissement (tous cycles confondus)
        q_eleves = db.query(Eleve).filter(Eleve.deleted_at.is_(None))
        q_classes = db.query(Classe).filter(Classe.deleted_at.is_(None))
        q_users = db.query(User)
        q_profs_table = db.query(Enseignant)

        if not is_super_admin and school_id:
            q_eleves = q_eleves.filter(Eleve.school_id == school_id)
            q_classes = q_classes.filter(Classe.school_id == school_id)
            q_users = q_users.filter(User.school_id == school_id)
            q_profs_table = q_profs_table.filter(Enseignant.school_id == school_id)

        total_eleves = q_eleves.count()
        total_classes = q_classes.count()
        total_utilisateurs = q_users.count()

        # Calcul robuste du corps professoral global
        total_profs_db = q_profs_table.count()
        if total_profs_db > 0:
            total_profs = total_profs_db
        else:
            total_profs = (
                q_users.filter(
                    or_(User.role == "prof", User.role == "enseignant")
                ).count()
                if hasattr(User, "role")
                else 0
            )

        # Calculs financiers globaux
        q_paiements = db.query(Paiement)
        q_depenses = db.query(Depense)

        if not is_super_admin and school_id:
            q_paiements = q_paiements.filter(Paiement.school_id == school_id)
            q_depenses = q_depenses.filter(Depense.school_id == school_id)

        total_recettes = (
            q_paiements.with_entities(func.sum(Paiement.montant)).scalar() or 0.0
        )
        
        # --- CORRECTION DE LA SOMME DES DÉPENSES (Alignement sur l'exercice actif) ---
        depenses_list = q_depenses.all()
        annee_courante_str = str(datetime.now().year)
        
        total_depenses = 0.0
        for d in depenses_list:
            montant_d = float(d.montant or 0.0)
            if d.date_depense:
                # On ne comptabilise que les dépenses de l'année en cours pour écarter les tests obsolètes
                if str(d.date_depense.year) == annee_courante_str:
                    total_depenses += montant_d
            else:
                total_depenses += montant_d

        solde_net = float(total_recettes) - float(total_depenses)

        total_attendu = total_eleves * 65000
        taux_recouvrement = (
            (total_recettes / total_attendu * 100) if total_attendu > 0 else 0.0
        )

        # Répartition globale des effectifs par classe (tous cycles)
        classes_list = q_classes.all()
        effectifs_data = []
        if classes_list:
            for c in classes_list:
                nom_c = getattr(c, "libelle", getattr(c, "nom", f"Classe {c.id}"))
                nb_e = (
                    db.query(Eleve)
                    .filter(Eleve.classe_id == c.id, Eleve.deleted_at.is_(None))
                    .count()
                )
                effectifs_data.append({"Classe": nom_c, "Élèves": nb_e})

        return {
            "nom_ecole": nom_ecole,
            "devise_ecole": devise_ecole,
            "adresse_ecole": adresse_ecole,
            "contacts_ecole": contacts_ecole,
            "total_eleves": total_eleves,
            "total_classes": total_classes,
            "total_utilisateurs": total_utilisateurs,
            "total_profs": total_profs,
            "total_recettes": float(total_recettes),
            "total_depenses": float(total_depenses),
            "solde_net": solde_net,
            "taux_recouvrement": taux_recouvrement,
            "effectifs_data": effectifs_data,
        }
    finally:
        db.close()


def afficher_accueil():
    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)
    username = st.session_state.get("username", "")

    # 🔒 Confinement strict de l'admin Rahmat
    if username and "rahmat" in username.lower():
        is_super_admin = False

    # Récupération des statistiques globales (sans filtre de cycle actif)
    stats = get_dashboard_stats(school_id, is_super_admin)

    # --- 2. EN-TÊTE INSTITUTIONNEL ÉPURÉ ---
    st.markdown(
        f"""
        <div style="background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%); padding: 25px; border-radius: 12px; border-left: 6px solid #D97706; box-shadow: 0 4px 6px rgba(0,0,0,0.1); margin-bottom: 25px;">
            <h1 style="color: #FFFFFF; font-size: 1.8rem; font-weight: 800; margin: 0 0 8px 0;">🏫 {stats['nom_ecole']}</h1>
            <p style="color: #FBBF24; font-size: 1.05rem; font-weight: 600; margin: 0 0 12px 0;">Devise : {stats['devise_ecole']}</p>
            <p style="color: #94A3B8; font-size: 0.9rem; margin: 0;">📍 <b>Adresse / Quartier :</b> {stats['adresse_ecole']} | 📞 <b>Contacts :</b> {stats['contacts_ecole']}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("📊 Tableau de Bord ERP & Pilotage Exécutif")
    st.markdown(
        "Synthèse analytique globale en temps réel (tous cycles confondus) :"
        " indicateurs académiques, santé financière et flux d'audit de sécurité."
    )
    st.markdown("---")

    # --- 4. INDICATEURS CLÉS DE PERFORMANCE (KPIs GLOBAUX) ---
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("👨‍🎓 Élèves Actifs", f"{stats['total_eleves']}", delta="Total École")
    with col2:
        st.metric(
            "👩‍🏫 Corps Professoral",
            f"{stats['total_profs'] if stats['total_profs'] > 0 else '0'}",
            delta="Enseignants",
        )
    with col3:
        st.metric("🏫 Classes Actives", f"{stats['total_classes']}", delta="Pédagogie")
    with col4:
        st.metric(
            "👤 Comptes Utilisateurs", f"{stats['total_utilisateurs']}", delta="Sécurité"
        )

    st.markdown("---")

    # --- 5. SECTION FINANCIÈRE & RÉPARTITION ---
    col_f1, col_f2 = st.columns(2)

    with col_f1:
        st.markdown("### 💰 Santé Financière & Trésorerie Globale")

        st.metric("🟢 Recettes Globales", f"{stats['total_recettes']:,.0f} FCFA")
        st.metric("🔴 Dépenses Opérationnelles", f"- {stats['total_depenses']:,.0f} FCFA")
        st.metric(
            "💶 Solde Net en Caisse",
            f"{stats['solde_net']:,.0f} FCFA",
            delta="Disponible",
            delta_color="normal" if stats['solde_net'] >= 0 else "inverse",
        )

        st.markdown("Progression annuelle globale des encaissements :")
        st.progress(min(max(int(stats['taux_recouvrement']), 0), 100) / 100.0)

    with col_f2:
        st.markdown("### 📈 Répartition des Effectifs par Classe (Global)")
        if stats['effectifs_data']:
            df_eff = pd.DataFrame(stats['effectifs_data'])
            st.bar_chart(df_eff.set_index("Classe"))
        else:
            st.info("Aucune classe enregistrée pour générer le graphique.")

    st.markdown("---")

    # --- 6. FLUX D'AUDIT DE SÉCURITÉ & RACCOURCIS ---
    col_a1, col_a2 = st.columns([1.5, 1])

    with col_a1:
        st.markdown("### 🛡️ Journal d'Activité (Actions Récentes)")

        db = SessionLocal()
        try:
            q_logs = db.query(JournalActivite)
            if is_super_admin:
                pass
            else:
                user_obj = db.query(User).filter(func.lower(User.username) == func.lower(username)).first()
                user_role = (
                    getattr(user_obj, "role", "").lower() if user_obj else ""
                )
                is_school_admin = user_role in [
                    "admin",
                    "directeur",
                    "proviseur",
                    "censeur",
                ] or "admin" in username.lower()

                if is_school_admin and school_id:
                    q_logs = q_logs.filter(
                        and_(
                            JournalActivite.username != "admin",
                            JournalActivite.school_id == school_id,
                        )
                    )
                else:
                    q_logs = q_logs.filter(JournalActivite.username == username)

            derniers_logs = (
                q_logs.order_by(desc(JournalActivite.timestamp)).limit(5).all()
            )

            if derniers_logs:
                for log in derniers_logs:
                    heure = (
                        log.timestamp.strftime("%H:%M") if log.timestamp else "N/D"
                    )
                    couleur_statut = (
                        "#EF4444"
                        if getattr(log, "statut", "") in ["Critique", "Avertissement"]
                        else "#10B981"
                    )

                    st.markdown(
                        f"""
                        <div style="border-left: 3px solid {couleur_statut}; padding-left: 10px; margin-bottom: 8px; background-color: rgba(255,255,255,0.02); padding: 8px; border-radius: 4px;">
                            <span style="color: #94A3B8; font-size: 0.85rem;">{heure}</span> - 
                            <b>{log.username}</b> 
                            <span style="color: {couleur_statut}; font-size: 0.85rem; padding: 2px 6px; border-radius: 10px; border: 1px solid {couleur_statut}40; margin-left: 5px;">{log.module}</span><br>
                            <span style="font-size: 0.95rem;">{log.action}</span>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
            else:
                st.info(
                    "Aucune activité récente enregistrée dans le journal d'audit pour "
                    "cet établissement."
                )
        finally:
            db.close()

    with col_a2:
        st.markdown("### ⚡ Raccourcis Opérationnels")
        if st.button("➕ Inscription Élève", use_container_width=True):
            st.info("Utilisez le menu latéral 'Inscription Élèves'.")
        if st.button("📝 Saisie des Notes", use_container_width=True):
            st.info("Utilisez le menu latéral 'Saisie des notes'.")
        if st.button("💵 Encaissement", use_container_width=True):
            st.info("Utilisez le menu latéral 'Encaissement'.")
        if st.button("📉 Saisir une Dépense", use_container_width=True):
            st.info("Utilisez le menu latéral 'Gestion des Dépenses'.")


# Alias de compatibilité
afficher_accueil = afficher_accueil