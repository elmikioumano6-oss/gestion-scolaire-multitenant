from datetime import datetime
from io import BytesIO
import unicodedata
from database.db_config import SessionLocal
from database.models import AnneeScolaire, Classe, Eleve, Matiere, Note, School
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
import streamlit as st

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

ABREVIATIONS_MATIERES = {
    "physique chimie": "Phys.-Chimie",
    "physique-chimie": "Phys.-Chimie",
    "sciences physiques": "Phys.-Chimie",
    "science de la vie et de la terre": "SVT",
    "svt": "SVT",
    "histoire geographie": "Hist.-Géo",
    "histoire-geographie": "Hist.-Géo",
    "histoire-géographie": "Hist.-Géo",
    "mathematiques": "Maths",
    "mathématiques": "Maths",
    "education physique et sportive": "EPS",
    "eps": "EPS",
    "economie familiale et sociale": "Éco. Fam.",
    "economie familiale sociale": "Éco. Fam.",
    "économie familiale sociale": "Éco. Fam.",
    "education civique et morale": "ECM",
    "éducation civique et morale": "ECM",
}


def normaliser_chaine(texte):
    if not texte or pd.isna(texte):
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join([c for c in nfkd if not unicodedata.combining(c)])
    nettoye = " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())
    return SYNONYMES_MATIERES.get(nettoye, nettoye)


def _formater_entete_matiere(nom_matiere):
    if not nom_matiere:
        return ""
    s_raw = str(nom_matiere).strip()
    nfkd = unicodedata.normalize("NFKD", s_raw)
    cle = " ".join("".join([c for c in nfkd if not unicodedata.combining(c)]).lower().split())
    if cle in ABREVIATIONS_MATIERES:
        return ABREVIATIONS_MATIERES[cle]
    cle_sans_tiret = cle.replace("-", " ")
    if cle_sans_tiret in ABREVIATIONS_MATIERES:
        return ABREVIATIONS_MATIERES[cle_sans_tiret]
    return s_raw if len(s_raw) <= 13 else f"{s_raw[:12]}."


def _cle_tri_alphabetique(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join([c for c in nfkd if not unicodedata.combining(c)])
    return " ".join(sans_accent.lower().split())


def _extraire_devise_ecole(ecole_obj):
    if ecole_obj is not None:
        for attr in ("devise", "motto", "slogan"):
            val = getattr(ecole_obj, attr, None)
            if val and str(val).strip():
                return str(val).strip()
    session_devise = st.session_state.get("school_devise") or st.session_state.get("devise_ecole")
    if session_devise and str(session_devise).strip():
        return str(session_devise).strip()
    return "Excellence — Persévérance — Réussite"


def _preparer_donnees_export(lignes_avec_meta, mode_tri):
    """Trie les lignes par ordre de mérite ou alphabétique en gardant 'Rang' juste après 'Moyenne'."""
    if not lignes_avec_meta:
        return pd.DataFrame()

    copies = [dict(item) for item in lignes_avec_meta]

    copies.sort(
        key=lambda x: (
            -float(x.get("_moy_val", 0.0)),
            _cle_tri_alphabetique(x.get("Nom & Prénom", "")),
        )
    )

    rang_actuel = 1
    for idx, item in enumerate(copies):
        if idx > 0 and float(item.get("_moy_val", 0.0)) != float(copies[idx - 1].get("_moy_val", 0.0)):
            rang_actuel = idx + 1

        sexe_val = str(item.get("_sexe", "M")).strip().upper()
        is_feminin = sexe_val in ["F", "FÉMININ", "FEMININ", "FILLE"]

        if rang_actuel == 1:
            item["Rang"] = "1ère" if is_feminin else "1er"
        else:
            item["Rang"] = f"{rang_actuel}ère" if is_feminin else f"{rang_actuel}ème"

    if mode_tri == "Ordre alphabétique":
        copies.sort(key=lambda x: _cle_tri_alphabetique(x.get("Nom & Prénom", "")))
    else:
        copies.sort(
            key=lambda x: (
                -float(x.get("_moy_val", 0.0)),
                _cle_tri_alphabetique(x.get("Nom & Prénom", "")),
            )
        )

    for item in copies:
        item.pop("_moy_val", None)
        item.pop("_sexe", None)

    df_export = pd.DataFrame(copies)
    cols = list(df_export.columns)
    cols_debut = [c for c in ["Matricule", "Nom & Prénom"] if c in cols]
    cols_matieres = [c for c in cols if c not in cols_debut and c not in ("Moyenne", "Rang")]
    cols_fin = [c for c in ["Moyenne", "Rang"] if c in cols]
    df_export = df_export[cols_debut + cols_matieres + cols_fin]

    return df_export


def generer_pdf_paysage(
    df_notes,
    titre_entete,
    sous_titre,
    nom_ecole,
    devise_ecole,
):
    """Génère un PDF esthétique en format paysage (A4) avec la colonne 'Rang' après 'Moyenne'."""
    buffer = BytesIO()
    page_size = landscape(A4)
    marge_x = 10 * mm
    marge_haut = 23 * mm
    marge_bas = 21 * mm

    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=marge_x,
        rightMargin=marge_x,
        topMargin=marge_haut,
        bottomMargin=marge_bas,
        title=titre_entete,
    )

    styles = getSampleStyleSheet()
    style_bandeau = ParagraphStyle(
        "BandeauInfoPDF",
        parent=styles["Normal"],
        fontSize=8.2,
        leading=10.5,
        textColor=colors.HexColor("#1E293B"),
        backColor=colors.HexColor("#F1F5F9"),
        borderColor=colors.HexColor("#CBD5E1"),
        borderWidth=0.5,
        borderPadding=5,
        spaceAfter=4,
    )
    style_entete_col = ParagraphStyle(
        "EnteteColPDF",
        parent=styles["Normal"],
        fontSize=7.3,
        leading=8.8,
        textColor=colors.white,
        alignment=1,
    )
    style_entete_moy = ParagraphStyle(
        "EnteteMoyPDF",
        parent=styles["Normal"],
        fontSize=7.3,
        leading=8.8,
        textColor=colors.white,
        alignment=1,
    )
    style_cellule_base = ParagraphStyle(
        "CelluleBasePDF",
        parent=styles["Normal"],
        fontSize=7.3,
        leading=8.8,
        textColor=colors.HexColor("#0F172A"),
    )
    style_resume_bas = ParagraphStyle(
        "ResumeBasPDF",
        parent=styles["Normal"],
        fontSize=8.0,
        leading=10.0,
        textColor=colors.HexColor("#0F172A"),
    )

    elements = []
    if sous_titre:
        elements.append(Paragraph(f"<b>Informations :</b> {sous_titre}", style_bandeau))
        elements.append(Spacer(1, 2 * mm))

    moyennes_numeriques = []
    if df_notes.empty:
        elements.append(Paragraph("Aucune donnée disponible pour cet export.", styles["Normal"]))
    else:
        colonnes = list(df_notes.columns)
        en_tete_tableau = []
        moy_col_idx = None

        for idx_c, col in enumerate(colonnes):
            c_low = str(col).lower().strip()
            if c_low == "moyenne":
                moy_col_idx = idx_c
                en_tete_tableau.append(Paragraph("<b>Moyenne</b>", style_entete_moy))
            elif c_low in ("rang", "matricule", "nom & prénom", "nom & prenom"):
                en_tete_tableau.append(Paragraph(f"<b>{str(col)}</b>", style_entete_col))
            else:
                en_tete_tableau.append(
                    Paragraph(f"<b>{_formater_entete_matiere(col)}</b>", style_entete_col)
                )

        donnees_tableau = [en_tete_tableau]
        styles_conditionnels = []

        if moy_col_idx is not None:
            styles_conditionnels.append(
                ("BACKGROUND", (moy_col_idx, 0), (moy_col_idx, 0), colors.HexColor("#800020"))
            )

        for row_idx, (_, row) in enumerate(df_notes.iterrows(), start=1):
            ligne_pdf = []
            for col_idx, col in enumerate(colonnes):
                col_low = str(col).lower().strip()
                val_str = str(row[col])

                if "nom" in col_low:
                    align_val = 0
                    txt_cell = f"<b>{val_str}</b>"
                elif col_low == "rang":
                    align_val = 1
                    txt_cell = f"<b>{val_str}</b>"
                    if val_str in ("1er", "1ère"):
                        styles_conditionnels.append(
                            ("BACKGROUND", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#FEF3C7"))
                        )
                        styles_conditionnels.append(
                            ("TEXTCOLOR", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#92400E"))
                        )
                elif col_low == "moyenne":
                    align_val = 1
                    if val_str.strip() in ("—", "-"):
                        txt_cell = "<font color='#64748B'>-</font>"
                    else:
                        txt_cell = f"<b>{val_str}</b>"
                        try:
                            num_moy = float(val_str.split("/")[0].strip())
                            moyennes_numeriques.append(num_moy)
                            if num_moy >= 10.0:
                                styles_conditionnels.append(
                                    ("BACKGROUND", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#DCFCE7"))
                                )
                                styles_conditionnels.append(
                                    ("TEXTCOLOR", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#166534"))
                                )
                            else:
                                styles_conditionnels.append(
                                    ("BACKGROUND", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#FEE2E2"))
                                )
                                styles_conditionnels.append(
                                    ("TEXTCOLOR", (col_idx, row_idx), (col_idx, row_idx), colors.HexColor("#991B1B"))
                                )
                        except ValueError:
                            pass
                else:
                    align_val = 1
                    if val_str.strip() in ("—", "-"):
                        txt_cell = "<font color='#64748B'>-</font>"
                    else:
                        try:
                            val_f = float(val_str)
                            if val_f < 10.0:
                                txt_cell = f"<font color='#B91C1C'>{val_str}</font>"
                            else:
                                txt_cell = val_str
                        except ValueError:
                            txt_cell = val_str

                p_style = ParagraphStyle(
                    f"CellStyle_{row_idx}_{col_idx}",
                    parent=style_cellule_base,
                    alignment=align_val,
                )
                ligne_pdf.append(Paragraph(txt_cell, p_style))
            donnees_tableau.append(ligne_pdf)

        largeur_utile = page_size[0] - (2 * marge_x)
        poids_colonnes = []
        for col in colonnes:
            c_low = str(col).lower().strip()
            if "matricule" in c_low:
                poids_colonnes.append(1.15)
            elif "nom" in c_low:
                poids_colonnes.append(3.1)
            elif c_low == "moyenne":
                poids_colonnes.append(1.15)
            elif c_low == "rang":
                poids_colonnes.append(0.75)
            else:
                poids_colonnes.append(1.0)

        total_poids = sum(poids_colonnes)
        largeurs_cols = [largeur_utile * (p / total_poids) for p in poids_colonnes]

        tableau = Table(donnees_tableau, colWidths=largeurs_cols, repeatRows=1)
        style_base_table = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.HexColor("#0F172A")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.0),
        ] + styles_conditionnels

        tableau.setStyle(TableStyle(style_base_table))
        elements.append(tableau)
        elements.append(Spacer(1, 3 * mm))

        effectif_total = len(df_notes)
        if moyennes_numeriques:
            moy_gen = f"{(sum(moyennes_numeriques) / len(moyennes_numeriques)):.2f}/20"
            moy_max = f"{max(moyennes_numeriques):.2f}/20"
            moy_min = f"{min(moyennes_numeriques):.2f}/20"
        else:
            moy_gen = "-"
            moy_max = "-"
            moy_min = "-"

        ligne_stats = (
            f"<b>Effectif :</b> {effectif_total} élève(s) &nbsp;|&nbsp; "
            f"<b>Moyenne de classe :</b> {moy_gen} &nbsp;|&nbsp; "
            f"<b>Plus forte :</b> {moy_max} &nbsp;|&nbsp; "
            f"<b>Plus faible :</b> {moy_min} &nbsp;|&nbsp; "
            f"<font color='#64748B'>(<b>-</b> : note non saisie)</font>"
        )
        elements.append(Paragraph(ligne_stats, style_resume_bas))

    def _dessiner_entete_et_pied(canvas, doc_obj):
        canvas.saveState()
        largeur_page, hauteur_page = page_size

        canvas.setFillColor(colors.HexColor("#0F172A"))
        canvas.rect(
            marge_x,
            hauteur_page - 14.5 * mm,
            largeur_page - 2 * marge_x,
            7.5 * mm,
            fill=1,
            stroke=0,
        )

        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 10.0)
        canvas.drawString(marge_x + 3 * mm, hauteur_page - 12.0 * mm, titre_entete)

        canvas.setFont("Helvetica-Bold", 8.2)
        canvas.drawRightString(
            largeur_page - marge_x - 3 * mm, hauteur_page - 12.0 * mm, nom_ecole
        )

        canvas.setStrokeColor(colors.HexColor("#94A3B8"))
        canvas.setLineWidth(0.6)
        canvas.line(marge_x, 14.5 * mm, largeur_page - marge_x, 14.5 * mm)

        canvas.setFont("Helvetica-Oblique", 8.2)
        canvas.setFillColor(colors.HexColor("#800020"))
        canvas.drawString(marge_x, 9.5 * mm, f"Devise : {devise_ecole}")

        canvas.setFont("Helvetica-Bold", 8.0)
        canvas.setFillColor(colors.HexColor("#0F172A"))
        canvas.drawCentredString(
            largeur_page / 2.0, 9.5 * mm, "Visa de la Direction : ______________________"
        )

        canvas.setFont("Helvetica", 7.8)
        canvas.setFillColor(colors.HexColor("#475569"))
        date_str = datetime.now().strftime("%d/%m/%Y %H:%M")
        canvas.drawRightString(
            largeur_page - marge_x, 9.5 * mm, f"Page {doc_obj.page} — Édité le {date_str}"
        )

        canvas.restoreState()

    doc.build(
        elements,
        onFirstPage=_dessiner_entete_et_pied,
        onLaterPages=_dessiner_entete_et_pied,
    )
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def afficher_consultation_notes():
    st.markdown(
        """
    <style>
        @media print {
            body { background-color: white !important; color: black !important; }
            .stButton, .stSelectbox, sidebar, header, footer, [data-testid="stSidebar"] { display: none !important; }
            .printable-area { width: 100% !important; padding: 10px !important; margin: 0 !important; }
            .print-footer { position: fixed; bottom: 0; left: 0; right: 0; text-align: center; font-size: 8pt; border-top: 1px solid #ccc; padding-top: 8px; color: #333; background-color: white; }
        }
    </style>
    """,
        unsafe_allow_html=True,
    )

    st.subheader("📊 Consultation Détaillée des Notes & Résultats")
    st.markdown(
        "Recherche et affichage dynamique des notes par évaluation, ou des moyennes par semestre et annuelle."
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
        annee_active = (
            db.query(AnneeScolaire)
            .filter(AnneeScolaire.school_id == school_id, AnneeScolaire.active == True)
            .first()
        )
        libelle_annee = annee_active.libelle if annee_active else str(datetime.now().year)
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

        classes_query = db.query(Classe).filter(Classe.cycle == cycle_en_cours)

        if not is_super_admin and school_id:
            classes_query = classes_query.filter(Classe.school_id == school_id)
        else:
            classes_query = classes_query.filter(Classe.school_id == target_school_id)

        classes_cycle = classes_query.all()

        st.markdown('<div class="printable-area">', unsafe_allow_html=True)
        st.markdown(
            f"### Consultation des Notes ({libelle_annee}) — **{school_name} ({cycle_en_cours})**"
        )

        if not classes_cycle:
            st.warning(f"⚠️ Aucune classe disponible pour le cycle **{cycle_en_cours}**.")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        noms_classes = [c.libelle for c in classes_cycle]

        col_c1, col_c2, col_c3 = st.columns(3)
        with col_c1:
            classe_choisie = st.selectbox(
                "Sélectionner la classe", noms_classes, key="consult_notes_classe"
            )
        with col_c2:
            semestre_choisi = st.selectbox(
                "Semestre / Période",
                ["Semestre 1", "Semestre 2", "Trimestre 1", "Trimestre 2", "Trimestre 3"],
                key="consult_notes_semestre",
            )
        with col_c3:
            type_vue = st.selectbox(
                "Type d'affichage / Évaluation",
                [
                    "Interro 1",
                    "Interro 2",
                    "Devoir 1",
                    "Devoir 2",
                    "Compo",
                    "Moyen-S1",
                    "Moyen-S2",
                    "Moyen-an",
                ],
                key="consult_notes_vue",
            )

        classe_obj = next((c for c in classes_cycle if c.libelle == classe_choisie), None)
        if classe_obj:
            matieres_query = db.query(Matiere).filter(Matiere.classe_id == classe_obj.id)
            if not is_super_admin and school_id:
                matieres_query = matieres_query.filter(Matiere.school_id == school_id)
            else:
                matieres_query = matieres_query.filter(Matiere.school_id == target_school_id)
            if hasattr(Matiere, "deleted_at"):
                matieres_query = matieres_query.filter(Matiere.deleted_at.is_(None))

            matieres_classe = matieres_query.all()

            eleves_query = db.query(Eleve).filter(Eleve.classe_id == classe_obj.id)
            if not is_super_admin and school_id:
                eleves_query = eleves_query.filter(Eleve.school_id == school_id)
            else:
                eleves_query = eleves_query.filter(Eleve.school_id == target_school_id)
            eleves = eleves_query.order_by(Eleve.nom).all()

            if not matieres_classe:
                st.info(f"Aucune matière configurée pour la classe de **{classe_choisie}**.")
                st.markdown("</div>", unsafe_allow_html=True)
            elif not eleves:
                st.info(f"Aucun élève enregistré dans la classe de **{classe_choisie}**.")
                st.markdown("</div>", unsafe_allow_html=True)
            else:
                st.success(
                    f"Résultats affichés pour la classe de **{classe_choisie}** — Vue : **{type_vue}** ({semestre_choisi}) [{len(eleves)} élèves]."
                )

                if type_vue in ["Interro 1", "Interro 2", "Devoir 1", "Devoir 2", "Compo"]:
                    notes_db = (
                        db.query(Note)
                        .join(Eleve)
                        .filter(
                            Note.school_id == target_school_id,
                            Eleve.classe_id == classe_obj.id,
                            Note.semestre == semestre_choisi,
                            Note.type_evaluation == type_vue,
                        )
                        .all()
                    )

                    dict_notes = {
                        (n.eleve_id, n.matiere_id): float(n.valeur)
                        for n in notes_db
                        if n.valeur is not None
                    }
                    dict_coeffs = {m.id: (m.coefficient or 1.0) for m in matieres_classe}

                    data_tableau = []
                    for e in eleves:
                        sexe_eleve = str(getattr(e, "sexe", "M")).strip().upper()
                        ligne = {
                            "Matricule": e.matricule,
                            "Nom & Prénom": f"{e.nom} {e.prenom}",
                            "_sexe": sexe_eleve,
                        }
                        total_pts = 0.0
                        total_coefs = 0.0
                        a_au_moins_une_note = False

                        for mat in matieres_classe:
                            mat_lib = (
                                mat.libelle
                                if hasattr(mat, "libelle")
                                else getattr(mat, "nom", "")
                            ).title()
                            c_val = dict_coeffs.get(mat.id, 1.0)
                            if (e.id, mat.id) in dict_notes:
                                val_note = dict_notes[(e.id, mat.id)]
                                ligne[mat_lib] = f"{val_note:.2f}"
                                total_pts += val_note * c_val
                                total_coefs += c_val
                                a_au_moins_une_note = True
                            else:
                                ligne[mat_lib] = "-"

                        if a_au_moins_une_note and total_coefs > 0:
                            moy_val = round(total_pts / total_coefs, 2)
                            ligne["_moy_val"] = moy_val
                            ligne["Moyenne"] = f"{moy_val:.2f}/20"
                        else:
                            ligne["_moy_val"] = 0.0
                            ligne["Moyenne"] = "-"
                        data_tableau.append(ligne)

                    mode_tri_actuel = st.session_state.get(
                        "export_pdf_tri_mode", "Ordre de mérite"
                    )

                    df_res = _preparer_donnees_export(
                        data_tableau, mode_tri=mode_tri_actuel
                    )
                    st.dataframe(df_res, width="stretch", hide_index=True)

                    st.markdown("---")
                    st.markdown("#### 📄 Export PDF (Format Paysage)")
                    col_exp1, col_exp2 = st.columns([2, 2])
                    with col_exp1:
                        mode_tri_pdf = st.selectbox(
                            "Classement dans le PDF",
                            ["Ordre de mérite", "Ordre alphabétique"],
                            key="export_pdf_tri_mode",
                        )

                    df_pdf = _preparer_donnees_export(
                        data_tableau, mode_tri=mode_tri_pdf
                    )
                    titre_pdf = f"Relevé de Notes ({classe_choisie}) — {type_vue} ({semestre_choisi})"
                    sous_titre_pdf = f"Établissement : {school_name} | Cycle : {cycle_en_cours} | Année : {libelle_annee} | Tri : {mode_tri_pdf}"
                    pdf_bytes = generer_pdf_paysage(
                        df_notes=df_pdf,
                        titre_entete=titre_pdf,
                        sous_titre=sous_titre_pdf,
                        nom_ecole=school_name,
                        devise_ecole=devise_ecole,
                    )
                    nom_fichier_pdf = (
                        f"notes_{classe_choisie}_{semestre_choisi}_{type_vue}_{mode_tri_pdf.lower().replace(' ', '_')}.pdf"
                    ).replace(" ", "_")

                    with col_exp2:
                        st.write("")
                        st.download_button(
                            label="⬇️ Télécharger le PDF (Paysage)",
                            data=pdf_bytes,
                            file_name=nom_fichier_pdf,
                            mime="application/pdf",
                            type="primary",
                            key="btn_download_pdf_notes",
                        )

                    st.markdown("---")
                    st.markdown("#### 🗑️ Supprimer une note ou réinitialiser une évaluation")
                    notes_a_supprimer = (
                        db.query(Note)
                        .join(Eleve)
                        .filter(
                            Note.school_id == target_school_id,
                            Eleve.classe_id == classe_obj.id,
                            Note.semestre == semestre_choisi,
                            Note.type_evaluation == type_vue,
                        )
                        .all()
                    )

                    if notes_a_supprimer:
                        options_notes = {
                            f"Élève ID {n.eleve_id} — Matière ID {n.matiere_id} — Valeur : {n.valeur} ({n.type_evaluation})": n.id
                            for n in notes_a_supprimer
                        }
                        note_selectionnee_label = st.selectbox(
                            "Sélectionner la note spécifique à supprimer",
                            list(options_notes.keys()),
                            key="select_suppr_note",
                        )
                        if st.button("🗑️ Supprimer cette note", type="secondary"):
                            id_note_del = options_notes[note_selectionnee_label]
                            note_obj_del = db.query(Note).filter(Note.id == id_note_del).first()
                            if note_obj_del:
                                db.delete(note_obj_del)
                                db.commit()
                                st.success("✅ Note supprimée avec succès !")
                                st.rerun()
                    else:
                        st.info("Aucune note enregistrée pour cette période/évaluation.")

                else:
                    st.info(
                        "Sélectionnez une évaluation (Interro, Devoir, Compo) pour consulter le détail par matière."
                    )

        st.markdown("</div>", unsafe_allow_html=True)
    finally:
        db.close()


afficher_consultation_notes = afficher_consultation_notes
afficher_consultation_des_notes = afficher_consultation_notes
afficher_consultations_notes = afficher_consultation_notes