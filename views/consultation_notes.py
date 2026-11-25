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

# Dictionnaire de correspondance universel pour unifier les synonymes de matières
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
    """Trie les lignes par ordre de mérite ou alphabétique et retourne un DataFrame propre."""
    if not lignes_avec_meta:
        return pd.DataFrame()

    copies = [dict(item) for item in lignes_avec_meta]

    # Tri sur les métadonnées numériques/alphabétiques avant nettoyage
    copies.sort(key=lambda x: (-float(x.get("_moy_val", 0.0)), _cle_tri_alphabetique(x.get("Nom & Prénom", ""))))

    # Attribution du rang de mérite avec gestion des ex-æquo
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
        copies.sort(key=lambda x: (-float(x.get("_moy_val", 0.0)), _cle_tri_alphabetique(x.get("Nom & Prénom", ""))))

    for item in copies:
        item.pop("_moy_val", None)
        item.pop("_sexe", None)

    df_export = pd.DataFrame(copies)
    cols = list(df_export.columns)
    if "Rang" in cols:
        cols.remove("Rang")
        cols = ["Rang"] + cols
        df_export = df_export[cols]

    return df_export


def generer_pdf_paysage(
    df_notes,
    titre_entete,
    sous_titre,
    nom_ecole,
    devise_ecole,
):
    """Génère un PDF en format paysage (A4) avec titre en en-tête et devise de l'école en pied de page."""
    buffer = BytesIO()
    page_size = landscape(A4)
    marge_x = 12 * mm
    marge_haut = 24 * mm
    marge_bas = 18 * mm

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
    style_sous_titre = ParagraphStyle(
        "SousTitrePDF",
        parent=styles["Normal"],
        fontSize=8.5,
        textColor=colors.HexColor("#475569"),
        spaceAfter=4,
    )
    style_entete_col = ParagraphStyle(
        "EnteteColPDF",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=8.8,
        textColor=colors.white,
        alignment=1,
    )
    style_cellule_base = ParagraphStyle(
        "CelluleBasePDF",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=8.8,
        textColor=colors.HexColor("#0F172A"),
    )

    elements = []
    if sous_titre:
        elements.append(Paragraph(sous_titre, style_sous_titre))
        elements.append(Spacer(1, 2.5 * mm))

    if df_notes.empty:
        elements.append(Paragraph("Aucune donnée disponible pour cet export.", styles["Normal"]))
    else:
        colonnes = list(df_notes.columns)
        en_tete_tableau = [Paragraph(f"<b>{str(col)}</b>", style_entete_col) for col in colonnes]
        donnees_tableau = [en_tete_tableau]

        for _, row in df_notes.iterrows():
            ligne_pdf = []
            for idx, col in enumerate(colonnes):
                col_low = str(col).lower()
                align_val = 0 if ("nom" in col_low or "prénom" in col_low or "prenom" in col_low) else 1
                p_style = ParagraphStyle(
                    f"CellStyle_{idx}",
                    parent=style_cellule_base,
                    alignment=align_val,
                )
                ligne_pdf.append(Paragraph(str(row[col]), p_style))
            donnees_tableau.append(ligne_pdf)

        largeur_utile = page_size[0] - (2 * marge_x)
        poids_colonnes = []
        for col in colonnes:
            c_low = str(col).lower()
            if c_low == "rang":
                poids_colonnes.append(0.75)
            elif "matricule" in c_low:
                poids_colonnes.append(1.25)
            elif "nom" in c_low:
                poids_colonnes.append(2.5)
            elif "moyenne" in c_low:
                poids_colonnes.append(1.25)
            else:
                poids_colonnes.append(1.1)

        total_poids = sum(poids_colonnes)
        largeurs_cols = [largeur_utile * (p / total_poids) for p in poids_colonnes]

        tableau = Table(donnees_tableau, colWidths=largeurs_cols, repeatRows=1)
        tableau.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        elements.append(tableau)

    def _dessiner_entete_et_pied(canvas, doc_obj):
        canvas.saveState()
        largeur_page, hauteur_page = page_size

        # En-tête : Titre du document
        canvas.setFillColor(colors.HexColor("#0F172A"))
        canvas.setFont("Helvetica-Bold", 11.5)
        canvas.drawString(marge_x, hauteur_page - 12 * mm, titre_entete)

        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawRightString(largeur_page - marge_x, hauteur_page - 12 * mm, nom_ecole)

        canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
        canvas.setLineWidth(0.6)
        canvas.line(marge_x, hauteur_page - 15 * mm, largeur_page - marge_x, hauteur_page - 15 * mm)

        # Pied de page : Devise de l'école
        canvas.line(marge_x, 13 * mm, largeur_page - marge_x, 13 * mm)
        canvas.setFont("Helvetica-Oblique", 8.5)
        canvas.setFillColor(colors.HexColor("#1E293B"))
        canvas.drawString(marge_x, 8 * mm, f"Devise : {devise_ecole}")

        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        date_str = datetime.now().strftime("%d/%m/%Y %H:%M")
        canvas.drawRightString(largeur_page - marge_x, 8 * mm, f"Page {doc_obj.page} — Édité le {date_str}")

        canvas.restoreState()

    doc.build(elements, onFirstPage=_dessiner_entete_et_pied, onLaterPages=_dessiner_entete_et_pied)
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
    st.markdown("Recherche et affichage dynamique des notes par évaluation, ou des moyennes par semestre et annuelle.")
    st.markdown("---")

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)

    db = SessionLocal()
    try:
        ecole_courante = None
        if school_id:
            ecole_courante = db.query(School).filter(School.id == school_id).first()
            school_name = ecole_courante.nom if ecole_courante else st.session_state.get("school_name", "Établissement")
        else:
            school_name = st.session_state.get("school_name", "Établissement")

        devise_ecole = _extraire_devise_ecole(ecole_courante)
        annee_active = db.query(AnneeScolaire).filter(AnneeScolaire.school_id == school_id, AnneeScolaire.active == True).first()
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
        st.markdown(f"### Consultation des Notes ({libelle_annee}) — **{school_name} ({cycle_en_cours})**")

        if not classes_cycle:
            st.warning(f"⚠️ Aucune classe disponible pour le cycle **{cycle_en_cours}**.")
            st.markdown("</div>", unsafe_allow_html=True)
            return

        noms_classes = [c.libelle for c in classes_cycle]

        col_c1, col_c2, col_c3 = st.columns(3)
        with col_c1:
            classe_choisie = st.selectbox("Sélectionner la classe", noms_classes, key="consult_notes_classe")
        with col_c2:
            semestre_choisi = st.selectbox("Semestre / Période", ["Semestre 1", "Semestre 2", "Trimestre 1", "Trimestre 2", "Trimestre 3"], key="consult_notes_semestre")
        with col_c3:
            type_vue = st.selectbox("Type d'affichage / Évaluation", ["Interro 1", "Interro 2", "Devoir 1", "Devoir 2", "Compo", "Moyen-S1", "Moyen-S2", "Moyen-an"], key="consult_notes_vue")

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
                st.success(f"Résultats affichés pour la classe de **{classe_choisie}** — Vue : **{type_vue}** ({semestre_choisi}) [{len(eleves)} élèves].")

                if type_vue in ["Interro 1", "Interro 2", "Devoir 1", "Devoir 2", "Compo"]:
                    notes_db = db.query(Note).join(Eleve).filter(
                        Note.school_id == target_school_id,
                        Eleve.classe_id == classe_obj.id,
                        Note.semestre == semestre_choisi,
                        Note.type_evaluation == type_vue
                    ).all()

                    dict_notes = {(n.eleve_id, n.matiere_id): float(n.valeur) for n in notes_db if n.valeur is not None}
                    dict_coeffs = {m.id: (m.coefficient or 1.0) for m in matieres_classe}

                    data_tableau = []
                    for e in eleves:
                        sexe_eleve = str(getattr(e, "sexe", "M")).strip().upper()
                        ligne = {"Matricule": e.matricule, "Nom & Prénom": f"{e.nom} {e.prenom}", "_sexe": sexe_eleve}
                        total_pts = 0.0
                        total_coefs = 0.0

                        for mat in matieres_classe:
                            mat_lib = (mat.libelle if hasattr(mat, "libelle") else getattr(mat, "nom", "")).title()
                            val_note = dict_notes.get((e.id, mat.id), 0.0)
                            ligne[mat_lib] = f"{val_note:.2f}"
                            c_val = dict_coeffs.get(mat.id, 1.0)
                            total_pts += val_note * c_val
                            total_coefs += c_val

                        moy_val = round(total_pts / total_coefs, 2) if total_coefs > 0 else 0.0
                        ligne["_moy_val"] = moy_val
                        ligne["Moyenne"] = f"{moy_val:.2f}/20"
                        data_tableau.append(ligne)

                    # --- TRI ET ATTRIBUTION SÉCURISÉE DES RANGS AVEC EX-ÆQUO ---
                    data_tableau = sorted(data_tableau, key=lambda x: (-x["_moy_val"], _cle_tri_alphabetique(x["Nom & Prénom"])))

                    rang_actuel = 1
                    for idx, item in enumerate(data_tableau):
                        if idx > 0 and item["_moy_val"] != data_tableau[idx - 1]["_moy_val"]:
                            rang_actuel = idx + 1

                        sexe_val = item.get("_sexe", "M")
                        is_feminin = sexe_val in ["F", "FÉMININ", "FEMININ", "FILLE"]

                        if rang_actuel == 1:
                            item["Rang"] = "1ère" if is_feminin else "1er"
                        else:
                            item["Rang"] = f"{rang_actuel}ère" if is_feminin else f"{rang_actuel}ème"

                    df_res = pd.DataFrame([
                        {k: v for k, v in item.items() if k not in ("_moy_val", "_sexe")}
                        for item in data_tableau
                    ])
                    st.dataframe(df_res, use_container_width=True)

                    # --- EXPORT PDF PAYSAGE (MÉRITE OU ALPHABÉTIQUE) ---
                    st.markdown("---")
                    st.markdown("#### 📄 Export PDF (Format Paysage)")
                    col_exp1, col_exp2 = st.columns([2, 2])
                    with col_exp1:
                        mode_tri_pdf = st.selectbox(
                            "Classement dans le PDF",
                            ["Ordre de mérite", "Ordre alphabétique"],
                            key="export_pdf_tri_mode",
                        )

                    df_pdf = _preparer_donnees_export(data_tableau, mode_tri=mode_tri_pdf)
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
                        .replace(" ", "_")
                    )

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

                    # --- SECTION DE SUPPRESSION CIBLÉE DES NOTES D'ESSAI ---
                    st.markdown("---")
                    st.markdown("#### 🗑️ Supprimer une note ou réinitialiser une évaluation")
                    notes_a_supprimer = db.query(Note).join(Eleve).filter(
                        Note.school_id == target_school_id,
                        Eleve.classe_id == classe_obj.id,
                        Note.semestre == semestre_choisi,
                        Note.type_evaluation == type_vue
                    ).all()

                    if notes_a_supprimer:
                        options_notes = {
                            f"Élève ID {n.eleve_id} — Matière ID {n.matiere_id} — Valeur : {n.valeur} ({n.type_evaluation})": n.id
                            for n in notes_a_supprimer
                        }
                        note_selectionnee_label = st.selectbox("Sélectionner la note spécifique à supprimer", list(options_notes.keys()), key="select_suppr_note")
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
                    st.info("Sélectionnez une évaluation (Interro, Devoir, Compo) pour consulter le détail par matière.")

        st.markdown("</div>", unsafe_allow_html=True)
    finally:
        db.close()


afficher_consultation_notes = afficher_consultation_notes
afficher_consultation_des_notes = afficher_consultation_notes
afficher_consultations_notes = afficher_consultation_notes