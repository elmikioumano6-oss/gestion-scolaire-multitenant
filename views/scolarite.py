from datetime import datetime
import streamlit as st
from sqlalchemy import func
from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import Classe, Eleve, Paiement


def _get_montant_du(eleve, classe):
    for obj in (eleve, classe):
        if obj is None:
            continue
        for attr in (
            "montant_du",
            "montant_scolarite",
            "frais_scolarite",
            "scolarite_due",
            "ecolage",
        ):
            if hasattr(obj, attr):
                val = getattr(obj, attr)
                if isinstance(val, (int, float)) and val > 0:
                    return float(val)
    return None


def _rendre_historique_et_suppression(db, school_id, eleve_actif):
    st.markdown("---")
    st.markdown("#### 🧾 Versements enregistrés pour cet élève")

    paiements = (
        db.query(Paiement)
        .filter(
            Paiement.school_id == school_id,
            Paiement.eleve_id == eleve_actif.id,
        )
        .order_by(Paiement.id.desc())
        .all()
    )

    if not paiements:
        st.caption("Aucun versement enregistré pour cet élève.")
        return

    for p in paiements:
        mnt = float(getattr(p, "montant", 0) or 0)
        ref = getattr(p, "reference_recu", "") or "—"
        motif = getattr(p, "motif", "") or "—"
        mode = getattr(p, "mode_reglement", "") or "—"
        date_p = getattr(p, "date_paiement", None)
        date_str = (
            date_p.strftime("%d/%m/%Y %H:%M")
            if hasattr(date_p, "strftime")
            else str(date_p or "—")
        )

        with st.container(border=True):
            c1, c2, c3 = st.columns([4, 2, 2])
            with c1:
                st.markdown(f"**Reçu N° `{ref}`** — **{mnt:,.0f} FCFA** ({mode})")
                st.caption(f"Date : {date_str} • Motif : {motif}")
            with c2:
                conf_key = f"conf_del_paiement_{p.id}"
                confirme = st.checkbox("Confirmer", key=conf_key)
            with c3:
                if st.button(
                    "🗑️ Supprimer",
                    key=f"btn_del_paiement_{p.id}",
                    use_container_width=True,
                ):
                    if not confirme:
                        st.warning(
                            "Cochez **Confirmer** avant de supprimer ce versement."
                        )
                    else:
                        log_action_erp(
                            module="Encaissement",
                            action=(
                                f"Suppression du versement de {mnt:,.0f} FCFA "
                                f"(Reçu N° {ref}) pour l'élève {eleve_actif.nom} "
                                f"{eleve_actif.prenom} (Matricule {eleve_actif.matricule})"
                            ),
                            statut="Critique",
                            valeur_avant=f"{mnt:,.0f} FCFA (Reçu {ref})",
                            valeur_apres="Supprimé",
                        )
                        db.delete(p)
                        db.commit()
                        st.success(
                            f"Versement de **{mnt:,.0f} FCFA** (Reçu `{ref}`) supprimé."
                        )
                        st.rerun()


def afficher_encaissement(niveau_actif="Collège"):
    st.subheader("💰 Gestion des Encaissements & Quittances")
    st.markdown(
        "Enregistrement des versements scolaires avec ventilation multi-rubriques et saisie manuelle des reçus."
    )
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    if not school_id:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    if "encaissement_seq" not in st.session_state:
        st.session_state["encaissement_seq"] = 0

    seq = st.session_state["encaissement_seq"]

    db = SessionLocal()
    try:
        classes = (
            db.query(Classe)
            .filter(
                Classe.school_id == school_id,
                Classe.cycle == niveau_actif,
                Classe.deleted_at.is_(None),
            )
            .all()
        )

        if not classes:
            st.warning(f"Aucune classe trouvée pour le cycle {niveau_actif}.")
            return

        def get_classe_libelle(c):
            for attr in ["libelle", "nom", "name", "titre"]:
                if hasattr(c, attr) and getattr(c, attr):
                    return getattr(c, attr)
            return f"Classe {c.id}"

        options_classes = {get_classe_libelle(c): c.id for c in classes}
        choix_classe = st.selectbox(
            "Sélectionner la classe",
            list(options_classes.keys()),
            key="enc_select_classe",
        )

        classe_id_sel = options_classes[choix_classe]
        classe_obj = next((c for c in classes if c.id == classe_id_sel), None)

        eleves = (
            db.query(Eleve)
            .filter(
                Eleve.school_id == school_id,
                Eleve.classe_id == classe_id_sel,
                Eleve.deleted_at.is_(None),
            )
            .all()
        )

        if not eleves:
            st.info("Aucun élève inscrit dans cette classe.")
            return

        placeholder_eleve = "-- Sélectionner un élève --"
        options_eleves = {
            f"{e.nom} {e.prenom} (Matricule: {e.matricule})": e.id for e in eleves
        }
        choix_eleve_str = st.selectbox(
            "Sélectionner l'élève",
            [placeholder_eleve] + list(options_eleves.keys()),
            index=0,
            key=f"enc_select_eleve_{seq}",
        )

        if choix_eleve_str == placeholder_eleve:
            st.info(
                "👆 Veuillez sélectionner un élève dans la liste déroulante pour ouvrir le formulaire d'encaissement."
            )
            return

        eleve_id_sel = options_eleves[choix_eleve_str]
        eleve_actif = db.query(Eleve).filter(Eleve.id == eleve_id_sel).first()

        total_deja_paye = float(
            db.query(func.coalesce(func.sum(Paiement.montant), 0.0))
            .filter(
                Paiement.school_id == school_id,
                Paiement.eleve_id == eleve_id_sel,
            )
            .scalar()
            or 0.0
        )
        montant_du = _get_montant_du(eleve_actif, classe_obj)

        resume_eleve = (
            f"Élève sélectionné : **{eleve_actif.nom} {eleve_actif.prenom}** "
            f"(Matricule : `{eleve_actif.matricule}` | Classe : **{choix_classe}**) — "
            f"Déjà payé : **{total_deja_paye:,.0f} FCFA**"
        )
        if montant_du is not None:
            solde_restant = montant_du - total_deja_paye
            resume_eleve += (
                f" | Montant dû : **{montant_du:,.0f} FCFA** "
                f"| Solde restant : **{solde_restant:,.0f} FCFA**"
            )

        st.info(resume_eleve)

        compte_deja_solde = montant_du is not None and total_deja_paye >= montant_du
        if compte_deja_solde:
            st.warning(
                "⚠️ Cet élève a déjà soldé son montant dû. Cochez la confirmation ci-dessous uniquement si un versement supplémentaire est intentionnel."
            )

        with st.form(f"form_encaissement_multiple_{seq}", clear_on_submit=False):
            st.markdown("#### 📝 Ventilation du Versement Global")

            ref_recu = st.text_input(
                "Référence du Reçu / N° de Quittance (Requis)",
                value="",
                key=f"ref_recu_{seq}",
            )

            col_r1, col_r2 = st.columns(2)

            with col_r1:
                payer_scolarite = st.checkbox(
                    "Scolarité", value=True, key=f"chk_scol_{seq}"
                )
                montant_scolarite = st.number_input(
                    "Montant Scolarité (FCFA)",
                    min_value=0.0,
                    value=0.0,
                    step=5000.0,
                    key=f"mnt_scol_{seq}",
                )

                payer_inscription = st.checkbox(
                    "Inscription", value=False, key=f"chk_insc_{seq}"
                )
                montant_inscription = st.number_input(
                    "Montant Inscription (FCFA)",
                    min_value=0.0,
                    value=0.0,
                    step=1000.0,
                    key=f"mnt_insc_{seq}",
                )

                payer_coges = st.checkbox(
                    "COGES", value=False, key=f"chk_coges_{seq}"
                )
                montant_coges = st.number_input(
                    "Montant COGES (FCFA)",
                    min_value=0.0,
                    value=0.0,
                    step=500.0,
                    key=f"mnt_coges_{seq}",
                )

            with col_r2:
                payer_cantine = st.checkbox(
                    "Cantine", value=False, key=f"chk_cant_{seq}"
                )
                montant_cantine = st.number_input(
                    "Montant Cantine (FCFA)",
                    min_value=0.0,
                    value=0.0,
                    step=1000.0,
                    key=f"mnt_cant_{seq}",
                )

                payer_transport = st.checkbox(
                    "Transport", value=False, key=f"chk_trans_{seq}"
                )
                montant_transport = st.number_input(
                    "Montant Transport (FCFA)",
                    min_value=0.0,
                    value=0.0,
                    step=1000.0,
                    key=f"mnt_trans_{seq}",
                )

                mode_reglement = st.selectbox(
                    "Mode de règlement",
                    [
                        "Espèces",
                        "Orange Money / Moov Money",
                        "Virement Bancaire",
                        "Chèque",
                    ],
                    key=f"mode_reg_{seq}",
                )
                tuteur_val = (
                    getattr(eleve_actif, "tuteur", None)
                    or getattr(eleve_actif, "nom_parent", None)
                    or ""
                )
                nom_payeur = st.text_input(
                    "Nom du payeur (Parent / Tuteur)",
                    value=tuteur_val,
                    key=f"payeur_{seq}",
                )

            confirmer_depassement = st.checkbox(
                f"Je confirme enregistrer un versement pour {eleve_actif.nom} {eleve_actif.prenom} (compte déjà soldé ou versement complémentaire)",
                value=not compte_deja_solde,
                key=f"conf_dep_{seq}",
            )

            total_versement = (
                (montant_scolarite if payer_scolarite else 0)
                + (montant_inscription if payer_inscription else 0)
                + (montant_coges if payer_coges else 0)
                + (montant_cantine if payer_cantine else 0)
                + (montant_transport if payer_transport else 0)
            )

            st.markdown(f"### 💵 Montant Total Perçu : **{total_versement:,.0f} FCFA**")

            submitted = st.form_submit_button(
                "Valider l'encaissement global et éditer la quittance",
                type="primary",
            )
            if submitted:
                if not ref_recu.strip():
                    st.error("Veuillez saisir la référence ou le numéro du reçu.")
                elif total_versement <= 0:
                    st.error("Le montant total du versement doit être supérieur à zéro.")
                elif compte_deja_solde and not confirmer_depassement:
                    st.error(
                        "Ce compte est déjà soldé : cochez la case de confirmation pour valider un versement supplémentaire."
                    )
                else:
                    existant = (
                        db.query(Paiement)
                        .filter(
                            Paiement.school_id == school_id,
                            Paiement.reference_recu == ref_recu.strip(),
                        )
                        .first()
                    )

                    if existant:
                        st.error(
                            f"Erreur : La référence de reçu '{ref_recu}' existe déjà."
                        )
                    else:
                        motifs_concernes = []
                        if payer_scolarite and montant_scolarite > 0:
                            motifs_concernes.append(f"Scolarité: {montant_scolarite}F")
                        if payer_inscription and montant_inscription > 0:
                            motifs_concernes.append(
                                f"Inscription: {montant_inscription}F"
                            )
                        if payer_coges and montant_coges > 0:
                            motifs_concernes.append(f"COGES: {montant_coges}F")
                        if payer_cantine and montant_cantine > 0:
                            motifs_concernes.append(f"Cantine: {montant_cantine}F")
                        if payer_transport and montant_transport > 0:
                            motifs_concernes.append(f"Transport: {montant_transport}F")

                        motif_global = (
                            " | ".join(motifs_concernes)
                            if motifs_concernes
                            else "Versement global"
                        )

                        nouveau_paiement = Paiement(
                            school_id=school_id,
                            reference_recu=ref_recu.strip(),
                            eleve_id=eleve_id_sel,
                            montant=total_versement,
                            mode_reglement=mode_reglement,
                            motif=motif_global,
                            nom_payeur=nom_payeur,
                            agent_caisse=st.session_state.get("username", "admin"),
                            date_paiement=datetime.now(),
                        )
                        db.add(nouveau_paiement)

                        log_action_erp(
                            module="Encaissement",
                            action=(
                                f"Enregistrement du versement de {total_versement:,.0f} FCFA "
                                f"pour l'élève {eleve_actif.nom} {eleve_actif.prenom} "
                                f"(Matricule {eleve_actif.matricule}, Reçu N° {ref_recu.strip()})"
                            ),
                            statut="Critique",
                            valeur_avant=f"{total_deja_paye:,.0f} FCFA",
                            valeur_apres=(
                                f"{total_deja_paye + total_versement:,.0f} FCFA "
                                f"({mode_reglement})"
                            ),
                        )

                        db.commit()

                        st.session_state["encaissement_seq"] = seq + 1
                        st.success(
                            f"Encaissement de **{total_versement:,.0f} FCFA** validé pour **{eleve_actif.nom} {eleve_actif.prenom}** ! Reçu N° : **{ref_recu}**"
                        )
                        st.balloons()
                        st.rerun()

        _rendre_historique_et_suppression(db, school_id, eleve_actif)
    finally:
        db.close()


# Alias de compatibilité
afficher_encaissement = afficher_encaissement