from datetime import datetime
import html
from io import BytesIO
import unicodedata

from database.db_config import SessionLocal
from database.models import ActivityLog, Classe, Eleve, Matiere, Note, School
import pandas as pd
import streamlit as st

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    REPORTLAB_DISPO = True
    REPORTLAB_ERR = ""
except Exception as _rl_err:
    REPORTLAB_DISPO = False
    REPORTLAB_ERR = str(_rl_err)

SYNONYMES_MATIERES = {
    "sciences physiques": "physique chimie",
    "physique chimie": "physique chimie",
    "svt": "science de la vie et de la terre",
    "science de la vie et de la terre": "science de la vie et de la terre",
    "eps": "education physique et sportive",
    "education physique et sportive": "education physique et sportive",
    "economie familiale": "economie familiale et sociale",
    "economie familiale et sociale": "economie familiale et sociale",
    "histoire geographie": "histoire geographie",
    "histoire-geographie": "histoire geographie",
}


def normaliser_chaine(texte):
    if not texte or pd.isna(texte):
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join([c for c in nfkd if not unicodedata.combining(c)])
    nettoye = " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())
    return SYNONYMES_MATIERES.get(nettoye, nettoye)


def _cle_tri_alphabetique(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join([c for c in nfkd if not unicodedata.combining(c)])
    return " ".join(sans_accent.lower().split())


def _extraire_devise_ecole(ecole_obj=None):
    if ecole_obj is not None:
        for attr in ("devise", "motto", "slogan"):
            val = getattr(ecole_obj, attr, None)
            if val and str(val).strip():
                return str(val).strip()
    for key in ("school_devise", "devise_ecole"):
        val = st.session_state.get(key)
        if val and str(val).strip():
            return str(val).strip()
    return "Excellence — Persévérance — Réussite"


def generer_pv_deliberation_pdf(
    df_delib: pd.DataFrame,
    school_name: str,
    devise_ecole: str,
    cycle_en_cours: str,
    classe_choisie: str,
    periode_choisie: str,
    mode_tri: str,
    stats_resume: dict,
) -> bytes:
    """Génère le Procès-Verbal officiel de Délibération au format PDF paysage A4."""
    if not REPORTLAB_DISPO:
        raise RuntimeError(f"ReportLab indisponible : {REPORTLAB_ERR}")

    buffer = BytesIO()
    page_size = landscape(A4)
    marge_x = 12 * mm
    marge_haut = 25 * mm
    marge_bas = 18 * mm

    titre_document = f"PROCÈS-VERBAL DE DÉLIBÉRATION DU CONSEIL DE CLASSE — {str(classe_choisie).upper()}"

    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=marge_x,
        rightMargin=marge_x,
        topMargin=marge_haut,
        bottomMargin=marge_bas,
        title=titre_document,
    )

    styles = getSampleStyleSheet()
    style_meta = ParagraphStyle(
        "MetaPV",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=4,
    )
    style_th = ParagraphStyle(
        "ThPV",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.white,
        alignment=1,
    )
    style_td_left = ParagraphStyle(
        "TdPVLeft",
        parent=styles["Normal"],
        fontSize=7.8,
        leading=9.8,
        textColor=colors.HexColor("#0F172A"),
        alignment=0,
    )
    style_td_center = ParagraphStyle(
        "TdPVCenter",
        parent=styles["Normal"],
        fontSize=7.8,
        leading=9.8,
        textColor=colors.HexColor("#0F172A"),
        alignment=1,
    )
    style_sig = ParagraphStyle(
        "SigPV",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#0F172A"),
        alignment=1,
    )

    elements = []
    largeur_utile = page_size[0] - (2 * marge_x)

    info_gauche = (
        f"<b>Établissement :</b> {html.escape(str(school_name))} ({html.escape(str(cycle_en_cours))})<br/>"
        f"<b>Classe :</b> {html.escape(str(classe_choisie))} &nbsp;|&nbsp; "
        f"<b>Période :</b> {html.escape(str(periode_choisie))}"
    )
    info_droite = (
        f"<b>Effectif :</b> {stats_resume.get('effectif', 0)} élèves &nbsp;|&nbsp; "
        f"<b>Admis :</b> {stats_resume.get('admis', 0)} &nbsp;|&nbsp; "
        f"<b>Ajournés :</b> {stats_resume.get('ajournes', 0)}<br/>"
        f"<b>Moyenne de classe :</b> {html.escape(str(stats_resume.get('moyenne_classe', '—')))} &nbsp;|&nbsp; "
        f"<b>Classement :</b> {html.escape(str(mode_tri))}"
    )

    bloc_info = Table(
        [[Paragraph(info_gauche, style_meta), Paragraph(info_droite, style_meta)]],
        colWidths=[largeur_utile * 0.50, largeur_utile * 0.50],
    )
    bloc_info.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    elements.append(bloc_info)
    elements.append(Spacer(1, 4 * mm))

    colonnes = list(df_delib.columns)
    donnees_table = [[Paragraph(f"<b>{html.escape(str(col))}</b>", style_th) for col in colonnes]]

    for _, row in df_delib.iterrows():
        ligne_pdf = []
        for col in colonnes:
            c_low = str(col).lower()
            is_left = any(k in c_low for k in ("nom", "mention", "décision", "decision"))
            p_cell_style = style_td_left if is_left else style_td_center

            raw_val = row[col]
            if pd.isna(raw_val) or str(raw_val).strip() == "":
                val_escaped = "—"
            else:
                val_escaped = html.escape(str(raw_val))

            if "décision" in c_low or "decision" in c_low:
                low_val = val_escaped.lower()
                if "admis" in low_val:
                    val_escaped = f"<font color='#15803D'><b>{val_escaped}</b></font>"
                elif "redoublant" in low_val or "ajourn" in low_val:
                    val_escaped = f"<font color='#B91C1C'><b>{val_escaped}</b></font>"

            ligne_pdf.append(Paragraph(val_escaped, p_cell_style))
        donnees_table.append(ligne_pdf)

    poids = []
    for col in colonnes:
        c_low = str(col).lower()
        if "rang" in c_low:
            poids.append(0.9)
        elif "matricule" in c_low:
            poids.append(1.25)
        elif "nom" in c_low:
            poids.append(2.7)
        elif "moy" in c_low:
            poids.append(1.3)
        elif "mention" in c_low:
            poids.append(2.1)
        elif "décision" in c_low or "decision" in c_low:
            poids.append(2.15)
        else:
            poids.append(1.2)

    somme_poids = sum(poids) or 1.0
    col_widths = [largeur_utile * (p / somme_poids) for p in poids]

    tableau = Table(donnees_table, colWidths=col_widths, repeatRows=1)
    tableau.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(tableau)
    elements.append(Spacer(1, 9 * mm))

    table_signatures = Table(
        [
            [
                Paragraph("<b>Le Professeur Principal</b><br/><br/><br/>___________________________", style_sig),
                Paragraph("<b>Le Censeur / Surveillant Général</b><br/><br/><br/>___________________________", style_sig),
                Paragraph("<b>Le Chef d'Établissement</b><br/><br/><br/>___________________________", style_sig),
            ]
        ],
        colWidths=[largeur_utile / 3.0] * 3,
    )
    table_signatures.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(table_signatures)

    def _dessiner_entete_pied(canvas, doc_obj):
        canvas.saveState()
        w, h = page_size

        canvas.setFillColor(colors.HexColor("#0F172A"))
        canvas.setFont("Helvetica-Bold", 11.5)
        canvas.drawString(marge_x, h - 12 * mm, titre_document)

        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawRightString(w - marge_x, h - 12 * mm, str(school_name))

        canvas.setStrokeColor(colors.HexColor("#94A3B8"))
        canvas.setLineWidth(0.7)
        canvas.line(marge_x, h - 15.5 * mm, w - marge_x, h - 15.5 * mm)

        canvas.line(marge_x, 13 * mm, w - marge_x, 13 * mm)
        canvas.setFont("Helvetica-Oblique", 8.5)
        canvas.setFillColor(colors.HexColor("#1E293B"))
        canvas.drawString(marge_x, 8 * mm, f"Devise : {devise_ecole}")

        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        date_edit = datetime.now().strftime("%d/%m/%Y à %H:%M")
        canvas.drawRightString(w - marge_x, 8 * mm, f"Page {doc_obj.page} — Édité le {date_edit}")

        canvas.restoreState()

    doc.build(elements, onFirstPage=_dessiner_entete_pied, onLaterPages=_dessiner_entete_pied)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def afficher_conseil_classe():
    st.subheader("🏆 Conseil de Classe & Délibérations Officielles")
    st.markdown(
        "Synthèse des résultats, attribution automatique des décisions "
        "réglementaires (Admission, Redoublement), mentions, clôture des "
        "délibérations et exports professionnels (Excel & PDF Paysage A4) aux normes de "
        "l'enseignement au Niger."
    )
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)

    db = SessionLocal()
    try:
        ecole_courante = None
        if school_id:
            ecole_courante = db.query(School).filter(School.id == school_id).first()
            school_name = (
                ecole_courante.nom
                if ecole_courante
                else st.session_state.get("school_name", "Établissement")
            )
        else:
            school_name = st.session_state.get("school_name", "Établissement")
        devise_ecole = _extraire_devise_ecole(ecole_courante)
    finally:
        db.close()

    cycle_en_cours = st.session_state.get("cycle_actif", "Collège")

    if not school_id and not is_super_admin:
        st.warning("⚠️ Veuillez vous connecter pour accéder à cette section.")
        return

    db = SessionLocal()
    try:
        target_school_id = school_id
        if is_super_admin and not target_school_id:
            ecole_defaut = db.query(School).first()
            target_school_id = ecole_defaut.id if ecole_defaut else 1
            if not ecole_courante and ecole_defaut:
                ecole_courante = ecole_defaut
                devise_ecole = _extraire_devise_ecole(ecole_courante)

        resolved_school_id = school_id if school_id else target_school_id

        classes_query = db.query(Classe).filter(Classe.cycle == cycle_en_cours)
        if not is_super_admin and school_id:
            classes_query = classes_query.filter(Classe.school_id == school_id)
        else:
            classes_query = classes_query.filter(Classe.school_id == target_school_id)

        if hasattr(Classe, "deleted_at"):
            classes_query = classes_query.filter(Classe.deleted_at.is_(None))
        classes_cycle = classes_query.all()

        st.markdown(f"### Conseil de Classe — **{school_name} ({cycle_en_cours})**")

        if not classes_cycle:
            st.warning(
                f"⚠️ Aucune classe n'est actuellement configurée pour le cycle"
                f" **{cycle_en_cours}** dans l'établissement **{school_name}**."
            )
            st.info(
                "Veuillez d'abord enregistrer vos classes dans le module **Classes &"
                " Tarifs** du menu latéral."
            )
            return

        noms_classes = [c.libelle for c in classes_cycle]

        col_cc1, col_cc2 = st.columns(2)
        with col_cc1:
            classe_choisie = st.selectbox(
                "Sélectionner la classe pour les délibérations", noms_classes, key="conseil_classe_sel"
            )
        with col_cc2:
            periode_choisie = st.selectbox(
                "Période de délibération",
                [
                    "Semestre 1",
                    "Semestre 2",
                    "Trimestre 1",
                    "Trimestre 2",
                    "Trimestre 3",
                    "Annuel",
                ],
                key="conseil_periode_sel",
            )

        classe_obj = next((c for c in classes_cycle if c.libelle == classe_choisie), None)
        if classe_obj:
            eleves_query = db.query(Eleve).filter(Eleve.classe_id == classe_obj.id)
            if not is_super_admin and school_id:
                eleves_query = eleves_query.filter(Eleve.school_id == school_id)
            else:
                eleves_query = eleves_query.filter(Eleve.school_id == target_school_id)
            if hasattr(Eleve, "deleted_at"):
                eleves_query = eleves_query.filter(Eleve.deleted_at.is_(None))
            eleves = eleves_query.order_by(Eleve.nom).all()

            matieres_query = db.query(Matiere).filter(
                Matiere.classe_id == classe_obj.id,
                Matiere.school_id == resolved_school_id,
            )
            if hasattr(Matiere, "deleted_at"):
                matieres_query = matieres_query.filter(Matiere.deleted_at.is_(None))
            matieres_classe = matieres_query.all()

            if not matieres_classe:
                st.warning(f"Aucune matière configurée pour la classe de **{classe_choisie}**.")
            elif not eleves:
                st.info(
                    f"Aucun élève enregistré dans la classe de **{classe_choisie}**."
                )
            else:
                st.success(
                    f"Délibérations en cours pour la classe de **{classe_choisie}**"
                    f" ({periode_choisie}) [{len(eleves)} élèves]."
                )

                notes_query = (
                    db.query(Note)
                    .join(Eleve)
                    .filter(
                        Note.school_id == target_school_id,
                        Eleve.classe_id == classe_obj.id,
                    )
                )
                if periode_choisie != "Annuel":
                    notes_query = notes_query.filter(Note.semestre == periode_choisie)
                toutes_notes = notes_query.all()

                dict_coeffs = {m.id: float(getattr(m, "coefficient", 1.0) or 1.0) for m in matieres_classe}
                stats_eleves = {e.id: {"total_points": 0.0, "total_coeffs": 0.0} for e in eleves}

                for n in toutes_notes:
                    if n.eleve_id in stats_eleves and n.valeur is not None:
                        coeff = dict_coeffs.get(n.matiere_id, 1.0)
                        stats_eleves[n.eleve_id]["total_points"] += float(n.valeur) * coeff
                        stats_eleves[n.eleve_id]["total_coeffs"] += coeff

                synthese_data = []
                for e in eleves:
                    st_el = stats_eleves[e.id]
                    moyenne = (
                        round(st_el["total_points"] / st_el["total_coeffs"], 2)
                        if st_el["total_coeffs"] > 0
                        else None
                    )
                    synthese_data.append({
                        "eleve_id": e.id,
                        "Matricule": getattr(e, "matricule", "N/D"),
                        "Nom & Prénom": f"{e.nom} {e.prenom}",
                        "sexe": str(getattr(e, "sexe", "M")).strip().upper(),
                        "Moyenne": moyenne,
                        "moy_brute": moyenne if moyenne is not None else -1.0,
                    })

                synthese_data.sort(
                    key=lambda x: (-x["moy_brute"], _cle_tri_alphabetique(x["Nom & Prénom"]))
                )

                enregistrements_delib = []
                rang_actuel = 1
                nb_admis = 0
                nb_ajournes = 0
                moyennes_valides = []

                for idx, item in enumerate(synthese_data):
                    moy_val = item["moy_brute"]
                    if moy_val >= 0:
                        if idx > 0 and moy_val != synthese_data[idx - 1]["moy_brute"]:
                            rang_actuel = idx + 1
                        is_feminin = item["sexe"] in ["F", "FÉMININ", "FEMININ", "FILLE"]
                        if rang_actuel == 1:
                            rang_str = "1ère" if is_feminin else "1er"
                        else:
                            rang_str = f"{rang_actuel}ère" if is_feminin else f"{rang_actuel}e"
                        moy_str = f"{moy_val:.2f}"
                        moyennes_valides.append(moy_val)

                        if moy_val >= 16:
                            mention = "Félicitations & Tableau d'Honneur"
                        elif moy_val >= 14:
                            mention = "Tableau d'Honneur (Bien)"
                        elif moy_val >= 12:
                            mention = "Encouragements (Assez Bien)"
                        elif moy_val >= 10:
                            mention = "Passable"
                        else:
                            mention = "Insuffisant"

                        if moy_val >= 10:
                            decision = "Admis(e) en classe supérieure"
                            nb_admis += 1
                        else:
                            decision = "Redoublant(e) / Ajourné(e)"
                            nb_ajournes += 1
                    else:
                        rang_str = "En attente"
                        moy_str = "—"
                        mention = "—"
                        decision = "En attente de notes"

                    enregistrements_delib.append({
                        "_moy_brute": moy_val,
                        "Rang": rang_str,
                        "Matricule": item["Matricule"],
                        "Nom & Prénom": item["Nom & Prénom"],
                        "Moyenne Générale": moy_str,
                        "Mentions & Distinctions": mention,
                        "Décision du Conseil": decision,
                    })

                tableau_delib_final = [
                    {k: v for k, v in row.items() if k != "_moy_brute"}
                    for row in enregistrements_delib
                ]

                df_synthese = pd.DataFrame(tableau_delib_final)
                st.dataframe(df_synthese, use_container_width=True)

                st.markdown("#### 📤 Exports du Procès-Verbal de Délibération")
                col_exp1, col_exp2, col_exp3 = st.columns([2, 2, 2])

                with col_exp1:
                    mode_tri_export = st.selectbox(
                        "Ordre de classement (PDF)",
                        options=["Ordre de mérite", "Ordre alphabétique"],
                        key="conseil_pdf_mode_tri",
                    )

                if mode_tri_export == "Ordre alphabétique":
                    lignes_pdf = sorted(
                        enregistrements_delib,
                        key=lambda x: _cle_tri_alphabetique(x["Nom & Prénom"]),
                    )
                else:
                    lignes_pdf = enregistrements_delib

                df_pour_pdf = pd.DataFrame(
                    [{k: v for k, v in row.items() if k != "_moy_brute"} for row in lignes_pdf]
                )

                moy_classe_str = (
                    f"{(sum(moyennes_valides) / len(moyennes_valides)):.2f}/20"
                    if moyennes_valides
                    else "—"
                )
                stats_resume = {
                    "effectif": len(eleves),
                    "admis": nb_admis,
                    "ajournes": nb_ajournes,
                    "moyenne_classe": moy_classe_str,
                }

                with col_exp2:
                    st.write("")
                    if REPORTLAB_DISPO:
                        try:
                            pdf_bytes = generer_pv_deliberation_pdf(
                                df_delib=df_pour_pdf,
                                school_name=school_name,
                                devise_ecole=devise_ecole,
                                cycle_en_cours=cycle_en_cours,
                                classe_choisie=classe_choisie,
                                periode_choisie=periode_choisie,
                                mode_tri=mode_tri_export,
                                stats_resume=stats_resume,
                            )
                            st.download_button(
                                label="📄 Télécharger le PV Officiel (.pdf — Paysage A4)",
                                data=pdf_bytes,
                                file_name=(
                                    f"PV_Deliberations_{classe_choisie}_{periode_choisie.replace(' ', '')}_"
                                    f"{mode_tri_export.lower().replace(' ', '_')}.pdf"
                                ),
                                mime="application/pdf",
                                type="primary",
                                key="btn_dl_pv_pdf",
                            )
                        except Exception as err_pdf:
                            st.error(f"Erreur PDF : {err_pdf}")
                    else:
                        st.warning(f"Export PDF indisponible : {REPORTLAB_ERR}")

                def to_excel_buffer(df):
                    output = BytesIO()
                    with pd.ExcelWriter(output, engine="openpyxl") as writer:
                        df.to_excel(writer, index=False, sheet_name="Deliberations")
                    return output.getvalue()

                excel_bytes = to_excel_buffer(df_synthese)

                with col_exp3:
                    st.write("")
                    st.download_button(
                        label="📥 Télécharger le PV Officiel (.xlsx)",
                        data=excel_bytes,
                        file_name=(
                            f"PV_Deliberations_{classe_choisie}_{periode_choisie.replace(' ', '')}.xlsx"
                        ),
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key="btn_dl_pv_xlsx",
                    )

                st.markdown("---")
                with st.form("form_cloture_conseil"):
                    st.markdown("#### 🔒 Clôture & Visa du Conseil de Classe")
                    observations_conseil = st.text_area(
                        "Remarques générales du Conseil de Classe",
                        placeholder=(
                            "Ex: Trimestre globalement satisfaisant, insister sur le"
                            " suivi des élèves en difficulté..."
                        ),
                    )
                    btn_valider = st.form_submit_button(
                        "⚖️ Valider et Clôturer les Délibérations du Conseil",
                        type="primary",
                    )

                    if btn_valider:
                        nouveau_log = ActivityLog(
                            school_id=target_school_id,
                            timestamp=datetime.now(),
                            username=st.session_state.get("username", "admin"),
                            action=(
                                f"Clôture des délibérations du Conseil de classe pour"
                                f" {classe_choisie} ({periode_choisie})"
                            ),
                            module="Conseil de classe",
                            statut="Validé",
                        )
                        db.add(nouveau_log)
                        db.commit()

                        st.success(
                            "✅ Les délibérations de la classe de"
                            f" **{classe_choisie}** ({periode_choisie}) ont été clôturées,"
                            " validées et archivées avec succès dans l'ERP !"
                        )
                        st.rerun()

    finally:
        db.close()


afficher_conseil_de_classe = afficher_conseil_classe