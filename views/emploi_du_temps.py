from datetime import datetime
import html
import unicodedata
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from database.db_config import SessionLocal
from database.models import Classe, EmploiDuTemps, School

try:
    from database.models import Enseignant
except ImportError:
    Enseignant = None


def _normaliser_texte(texte):
    if not texte or pd.isna(texte):
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(
        sans_accent.lower()
        .replace(".", " ")
        .replace("-", " ")
        .replace("_", " ")
        .replace("/", " ")
        .split()
    )


def _normaliser_matiere_edt(texte):
    s = _normaliser_texte(texte)
    synonymes = {
        "svt": "science de la vie et de la terre",
        "s v t": "science de la vie et de la terre",
        "sciences de la vie et de la terre": "science de la vie et de la terre",
        "science naturelle": "science de la vie et de la terre",
        "sciences naturelles": "science de la vie et de la terre",
        "pc": "physique chimie",
        "p c": "physique chimie",
        "physique chimie": "physique chimie",
        "sciences physiques": "physique chimie",
        "eps": "education physique et sportive",
        "e p s": "education physique et sportive",
        "education physique": "education physique et sportive",
        "efs": "economie familiale et sociale",
        "e f s": "economie familiale et sociale",
        "economie familiale": "economie familiale et sociale",
        "ecm": "education civique et morale",
        "e c m": "education civique et morale",
        "education civique": "education civique et morale",
        "hg": "histoire geographie",
        "h g": "histoire geographie",
        "histoire geographie": "histoire geographie",
        "maths": "mathematiques",
        "math": "mathematiques",
    }
    return synonymes.get(s, s)


def _extraire_elements_liste(valeur):
    if not valeur:
        return []
    if isinstance(valeur, (list, tuple, set)):
        morceaux = [str(v) for v in valeur if v]
    else:
        morceaux = str(valeur).replace(";", ",").replace("|", ",").split(",")
    return [m.strip() for m in morceaux if m and m.strip()]


def _resoudre_branding_ecole(ecole_courante, school_name):
    nom_clean = str(
        (getattr(ecole_courante, "nom", None) if ecole_courante else None)
        or school_name
        or "ÉTABLISSEMENT"
    ).strip()

    annee_scolaire = ""
    if ecole_courante:
        for attr in ("annee_scolaire", "annee_academique", "session_active"):
            val = getattr(ecole_courante, attr, None)
            if val and str(val).strip():
                annee_scolaire = str(val).strip()
                break
    if not annee_scolaire:
        now = datetime.now()
        annee_scolaire = (
            f"{now.year}-{now.year + 1}" if now.month >= 7 else f"{now.year - 1}-{now.year}"
        )

    devise_db = ""
    if ecole_courante:
        for attr in ("devise", "slogan", "motto", "devise_ecole"):
            val = getattr(ecole_courante, attr, None)
            if val and str(val).strip():
                devise_db = str(val).strip()
                break

    if not devise_db:
        devise_db = (
            st.session_state.get("school_devise")
            or st.session_state.get("devise_ecole")
            or ""
        )

    if not devise_db:
        if "rahmat" in _normaliser_texte(nom_clean):
            devise_db = "EXCELLENCE-PERSEVERANCE-REUSSITE"
        else:
            devise_db = f"DEVISE — {nom_clean.upper()}"

    return f"{nom_clean.upper()}/{annee_scolaire}", str(devise_db).strip().upper()


def _resoudre_enseignant_et_contact(enseignants_ecole, classe_nom, matiere_nom):
    c_cible = _normaliser_texte(classe_nom)
    m_cible = _normaliser_matiere_edt(matiere_nom)

    for ens in enseignants_ecole:
        cls_raw = (
            getattr(ens, "classes_attribuees", None)
            or getattr(ens, "classes", None)
            or ""
        )
        mat_raw = (
            getattr(ens, "matieres_attribuees", None)
            or getattr(ens, "matieres", None)
            or ""
        )

        liste_cls = [_normaliser_texte(x) for x in _extraire_elements_liste(cls_raw)]
        liste_mat = [
            _normaliser_matiere_edt(x) for x in _extraire_elements_liste(mat_raw)
        ]

        match_classe = any(
            c_cible == x or c_cible in x or x in c_cible for x in liste_cls
        )
        match_matiere = any(
            m_cible == x
            or (len(m_cible) > 2 and m_cible in x)
            or (len(x) > 2 and x in m_cible)
            for x in liste_mat
        )

        if match_classe and match_matiere:
            nom_complet = (
                f"{getattr(ens, 'nom', '') or ''} {getattr(ens, 'prenom', '') or ''}".strip()
            )
            if not nom_complet:
                nom_complet = str(getattr(ens, "username", "") or "").strip()
            if nom_complet:
                contact = (
                    getattr(ens, "telephone", None)
                    or getattr(ens, "tel", None)
                    or getattr(ens, "contact", None)
                    or "—"
                )
                return (nom_complet, str(contact).strip() if contact else "—")

    return ("Administration", "—")


def _construire_html_grille(
    headers_html,
    lignes_html,
    compact=False,
    titre_impression="",
    etablissement="",
    date_edition="",
    format_papier="A3",
    entete_officiel="",
    pied_officiel="",
):
    h_th = "5px 3px" if compact else "8px 6px"
    h_td = "3px 3px" if compact else "7px 6px"
    fs_th = "0.70rem" if compact else "0.82rem"
    fs_td = "0.68rem" if compact else "0.78rem"
    fs_mat = "0.70rem" if compact else "0.80rem"
    fs_prof = "0.62rem" if compact else "0.70rem"
    min_h = "" if compact else "height: 44px;"
    layout_mode = "table-layout: fixed;" if compact else "table-layout: auto;"
    fmt_clean = "A4" if str(format_papier).upper() == "A4" else "A3"
    page_size = f"{fmt_clean} landscape"

    entete_safe = html.escape(entete_officiel or etablissement or "ÉTABLISSEMENT")
    pied_safe = html.escape(pied_officiel or "")
    titre_safe = html.escape(titre_impression or "")
    meta_parts = [html.escape(p) for p in [etablissement, date_edition] if p]

    btn_print_html = (
        "<div class='no-print' style='text-align:right; margin-bottom:6px;'>"
        "<button type='button' onclick='window.print()' "
        "style='background:#1e3a8a; color:#fff; border:1px solid #3b82f6; border-radius:6px; "
        "padding:5px 12px; font-size:0.80rem; font-weight:600; cursor:pointer;'>"
        f"🖨️ Imprimer cette grille ({fmt_clean} Paysage — 1 page)</button></div>"
    )

    sous_titre_html = (
        f"<div style='font-size:10px; color:#334155; margin-top:2px;'>{' — '.join(meta_parts)}</div>"
        if meta_parts
        else ""
    )
    entete_doc = (
        "<div class='doc-header' style='border-bottom:1.5px solid #3b82f6; padding-bottom:5px; margin-bottom:6px;'>"
        f"<div class='doc-org' style='font-size:11px; font-weight:800; letter-spacing:0.6px; color:#60a5fa;'>{entete_safe}</div>"
        f"<h3 style='margin:2px 0 0 0; font-size:13px;'>{titre_safe}</h3>"
        f"{sous_titre_html}</div>"
    )
    pied_doc = (
        "<div class='doc-footer' style='border-top:1.5px solid #3b82f6; padding-top:5px; margin-top:8px; "
        "text-align:center; font-size:10.5px; font-weight:800; letter-spacing:1.2px; color:#93c5fd;'>"
        f"{pied_safe}</div>"
        if pied_safe
        else ""
    )

    lignes_css = [
        "<!DOCTYPE html>",
        "<html><head><meta charset='utf-8'>",
        "<style>",
        f"@page {{ size: {page_size}; margin: 4mm; }}",
        "@media print {",
        "  html, body { width: 100%; height: auto; margin: 0 !important; padding: 0 !important; background: #ffffff !important; color: #000000 !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }",
        "  .no-print { display: none !important; }",
        "  .doc-header { border-bottom-color: #0f172a !important; page-break-after: avoid; break-after: avoid; }",
        "  .doc-org { color: #0f172a !important; }",
        "  .doc-header h3 { color: #0f172a !important; }",
        "  .doc-footer { border-top-color: #0f172a !important; color: #0f172a !important; page-break-before: avoid; break-before: avoid; }",
        "  .grid-table { width: 100% !important; border-collapse: collapse !important; page-break-inside: avoid; break-inside: avoid; }",
        "  .grid-table thead { display: table-header-group; }",
        "  .grid-table tr { break-inside: avoid; page-break-inside: avoid; height: auto !important; }",
        "  .grid-table th { background: #1e293b !important; color: #ffffff !important; border: 1px solid #475569 !important; padding: 3px 3px !important; font-size: 8.5px !important; line-height: 1.1 !important; }",
        "  .grid-table td { background: #ffffff !important; color: #0f172a !important; border: 1px solid #94a3b8 !important; padding: 2.5px 3px !important; font-size: 8px !important; line-height: 1.08 !important; height: auto !important; }",
        "  .jour-col { background: #e2e8f0 !important; color: #0f172a !important; }",
        "  .heure-col { background: #f1f5f9 !important; color: #0f172a !important; }",
        "  .mat-txt { color: #065f46 !important; font-size: 8px !important; line-height: 1.08 !important; }",
        "  .prof-txt { color: #334155 !important; font-size: 7px !important; margin-top: 1px !important; line-height: 1.05 !important; }",
        "  .cell-sep { margin: 1.5px 0 !important; }",
        "}",
        "body { background-color: #0e1117; color: #f3f4f6; font-family: sans-serif; margin: 0; padding: 4px; }",
        f".grid-table {{ width: 100%; {layout_mode} border-collapse: collapse; border-radius: 8px; overflow: hidden; border: 1px solid #334155; }}",
        f".grid-table th {{ background-color: #1e293b; color: #e2e8f0; text-align: center; padding: {h_th}; font-size: {fs_th}; border-bottom: 2px solid #475569; border-right: 1px solid #334155; word-wrap: break-word; }}",
        f".grid-table td {{ background-color: #0f172a; color: #cbd5e0; text-align: center; vertical-align: middle; padding: {h_td}; font-size: {fs_td}; border-bottom: 1px solid #1e293b; border-right: 1px solid #1e293b; {min_h} word-wrap: break-word; }}",
        ".jour-col { font-weight: 700; background-color: #161e2e !important; color: #60a5fa !important; width: 72px; }",
        ".heure-col { font-weight: 600; background-color: #1e293b !important; color: #93c5fd !important; white-space: nowrap; width: 92px; }",
        f".mat-txt {{ color: #34d399; font-weight: 700; font-size: {fs_mat}; line-height: 1.15; }}",
        f".prof-txt {{ color: #94a3b8; font-size: {fs_prof}; margin-top: 1px; line-height: 1.1; }}",
        ".empty-cell { color: #64748b; }",
        ".cell-sep { border: 0; border-top: 1px dashed #334155; margin: 2px 0; }",
        "</style></head><body>",
        btn_print_html,
        entete_doc,
        "<table class='grid-table'>",
        f"<thead><tr>{headers_html}</tr></thead>",
        f"<tbody>{lignes_html}</tbody>",
        "</table>",
        pied_doc,
        "</body></html>",
    ]
    return "\n".join(lignes_css)


def _rendre_grille_matricielle_cycle(
    db,
    ecole_active_id,
    cycle_cible,
    jours_ordre,
    creneaux_horaires,
    school_name="",
    entete_officiel="",
    pied_officiel="",
):
    if not cycle_cible:
        st.warning("⚠️ Aucun cycle actif n'est sélectionné.")
        return

    cycle_norm = _normaliser_texte(cycle_cible)
    classes_ecole_q = db.query(Classe).filter(Classe.school_id == ecole_active_id)
    if hasattr(Classe, "deleted_at"):
        classes_ecole_q = classes_ecole_q.filter(Classe.deleted_at.is_(None))

    classes_cycle = [
        c
        for c in classes_ecole_q.all()
        if _normaliser_texte(getattr(c, "cycle", "")) == cycle_norm
    ]
    noms_classes_cycle = sorted(
        list({str(c.libelle).strip() for c in classes_cycle if getattr(c, "libelle", None)})
    )

    if not noms_classes_cycle:
        st.info(f"ℹ️ Aucune classe active trouvée pour le cycle **{cycle_cible}**.")
        return

    st.markdown(
        f'<div class="edt-banner-top">{html.escape(entete_officiel)}</div>'
        f'<h4 class="tab-title">🗓️ Grille Matricielle Globale — Cycle : {html.escape(str(cycle_cible))}</h4>',
        unsafe_allow_html=True,
    )
    st.caption(
        f"Classes incluses dans ce cycle ({len(noms_classes_cycle)}) : "
        + ", ".join(f"**{c}**" for c in noms_classes_cycle)
    )

    map_norm_classe = {_normaliser_texte(nom): nom for nom in noms_classes_cycle}
    ids_classes_cycle = {c.id for c in classes_cycle}

    edt_cycle_all = (
        db.query(EmploiDuTemps)
        .filter(EmploiDuTemps.school_id == ecole_active_id)
        .all()
    )

    matrice = {}
    jours_presents = set()
    heures_presentes = set()

    for item in edt_cycle_all:
        c_id = getattr(item, "classe_id", None)
        c_norm = _normaliser_texte(getattr(item, "classe", ""))

        classe_officielle = None
        if c_id in ids_classes_cycle:
            match_obj = next((c for c in classes_cycle if c.id == c_id), None)
            if match_obj and getattr(match_obj, "libelle", None):
                classe_officielle = str(match_obj.libelle).strip()
        if not classe_officielle and c_norm in map_norm_classe:
            classe_officielle = map_norm_classe[c_norm]

        if not classe_officielle:
            continue

        jour = str(getattr(item, "jour", "") or "").strip()
        heure = str(getattr(item, "heure", "") or "").strip()
        matiere = str(getattr(item, "matiere", "") or "").strip()
        enseignant = str(getattr(item, "enseignant", "") or "").strip()

        if not jour or not heure:
            continue

        jours_presents.add(jour)
        heures_presentes.add(heure)
        matrice.setdefault((jour, heure, classe_officielle), []).append(
            {"matiere": matiere, "enseignant": enseignant}
        )

    jours_actifs = [j for j in jours_ordre if j in jours_presents] or jours_ordre[:5]
    heures_actives = [h for h in creneaux_horaires if h in heures_presentes]
    for h in sorted(heures_presentes):
        if h not in heures_actives:
            heures_actives.append(h)
    if not heures_actives:
        heures_actives = creneaux_horaires

    lignes_csv = []
    for j in jours_actifs:
        for h in heures_actives:
            row_dict = {"Jour": j, "Heure / Créneau": h}
            for cls_nom in noms_classes_cycle:
                entries = matrice.get((j, h, cls_nom), [])
                if entries:
                    row_dict[cls_nom] = " / ".join(
                        f"{e['matiere']} ({e['enseignant']})"
                        if e["enseignant"]
                        else e["matiere"]
                        for e in entries
                    )
                else:
                    row_dict[cls_nom] = "—"
            lignes_csv.append(row_dict)

    df_cycle = pd.DataFrame(lignes_csv)
    csv_cycle = df_cycle.to_csv(index=False).encode("utf-8-sig")

    col_g1, col_g2 = st.columns([3, 1])
    with col_g1:
        st.download_button(
            label=f"📥 Exporter la Grille Globale {cycle_cible} (CSV)",
            data=csv_cycle,
            file_name=f"grille_matricielle_s{ecole_active_id}_{_normaliser_texte(cycle_cible)}.csv",
            mime="text/csv",
            use_container_width=True,
            key=f"dl_grille_matricielle_s{ecole_active_id}_{_normaliser_texte(cycle_cible)}",
        )
    with col_g2:
        format_papier = st.selectbox(
            "Format papier",
            options=["A3", "A4"],
            index=0,
            label_visibility="collapsed",
            key=f"fmt_papier_cycle_s{ecole_active_id}_{_normaliser_texte(cycle_cible)}",
        )

    st.markdown("---")

    headers_classes = (
        "<th>Jour</th><th>Heure / Créneau</th>"
        + "".join(f"<th>{html.escape(cls_nom)}</th>" for cls_nom in noms_classes_cycle)
    )
    tbody_html = ""

    for j in jours_actifs:
        for idx_h, h in enumerate(heures_actives):
            tbody_html += "<tr>"
            if idx_h == 0:
                tbody_html += (
                    f"<td rowspan='{len(heures_actives)}' class='jour-col'>{html.escape(j)}</td>"
                )
            tbody_html += f"<td class='heure-col'>{html.escape(h)}</td>"

            for cls_nom in noms_classes_cycle:
                entries = matrice.get((j, h, cls_nom), [])
                if entries:
                    blocs = []
                    for e in entries:
                        prof_txt = (
                            f"<div class='prof-txt'>👨‍🏫 {html.escape(e['enseignant'])}</div>"
                            if e["enseignant"]
                            else ""
                        )
                        blocs.append(
                            f"<div class='mat-txt'>📖 {html.escape(e['matiere'])}</div>{prof_txt}"
                        )
                    tbody_html += f"<td>{'<hr class=\"cell-sep\">'.join(blocs)}</td>"
                else:
                    tbody_html += "<td class='empty-cell'>—</td>"
            tbody_html += "</tr>"

    date_edition_str = f"Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}"
    html_grille_cycle = _construire_html_grille(
        headers_classes,
        tbody_html,
        compact=True,
        titre_impression=f"Grille Matricielle Globale — Cycle : {cycle_cible}",
        etablissement=school_name,
        date_edition=date_edition_str,
        format_papier=format_papier,
        entete_officiel=entete_officiel,
        pied_officiel=pied_officiel,
    )
    hauteur_estimee = max(440, min(980, 150 + len(jours_actifs) * len(heures_actives) * 44))
    components.html(html_grille_cycle, height=hauteur_estimee, scrolling=True)


def afficher_emploi_du_temps():
    st.markdown(
        """
        <style>
        .edt-banner-top {
            font-size: 0.90rem;
            font-weight: 800;
            letter-spacing: 0.8px;
            color: #60a5fa;
            margin-bottom: 6px;
        }
        .edt-card {
            background: linear-gradient(135deg, #1e3a8a 100%, #3b82f6 0%);
            border-radius: 12px;
            padding: 20px;
            color: white;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.15);
            margin-bottom: 25px;
            display: flex;
            align-items: center;
        }
        .edt-card h2 { margin: 0; color: #ffffff; font-weight: 600; font-size: 1.8rem; padding-bottom: 5px; }
        .edt-card p { margin: 0; opacity: 0.9; font-size: 1.0rem; color: #93c5fd; }
        .context-box {
            background-color: rgba(255,255,255,0.03);
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 10px;
            padding: 15px 20px 5px 20px;
            margin-bottom: 25px;
        }
        .tab-title {
            color: #3b82f6;
            font-weight: 600;
            margin-bottom: 15px;
        }
        .edt-footer-bar {
            margin-top: 24px;
            padding: 10px 14px;
            border-top: 1px solid rgba(148, 163, 184, 0.25);
            text-align: center;
            font-size: 0.85rem;
            font-weight: 800;
            letter-spacing: 1.4px;
            color: #93c5fd;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    school_id = st.session_state.get("school_id")
    is_super_admin = st.session_state.get("is_super_admin", False)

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
        ecole_courante = db.query(School).filter(School.id == ecole_active_id).first()
        school_name = (
            ecole_courante.nom
            if ecole_courante
            else st.session_state.get("school_name", "Établissement")
        )

        entete_officiel, pied_officiel = _resoudre_branding_ecole(
            ecole_courante, school_name
        )

        st.markdown(
            f'<div class="edt-banner-top">{html.escape(entete_officiel)}</div>'
            "## 🕒 Gestion et Grille Matricielle des Emplois du Temps",
            unsafe_allow_html=True,
        )
        st.markdown(
            "Saisissez et consultez les emplois du temps de manière fluide et rapide sous forme de grille interactive."
        )
        st.markdown("---")

        classes_q = db.query(Classe).filter(Classe.school_id == ecole_active_id)
        if hasattr(Classe, "deleted_at"):
            classes_q = classes_q.filter(Classe.deleted_at.is_(None))
        classes_query = classes_q.all()

        if not classes_query:
            st.warning(
                f"⚠️ Aucune classe n'est configurée dans l'établissement **{school_name}**."
            )
            st.markdown(
                f'<div class="edt-footer-bar">{html.escape(pied_officiel)}</div>',
                unsafe_allow_html=True,
            )
            return

        cycle_actif_sidebar = st.session_state.get("cycle_actif")
        cycle_norm = _normaliser_texte(cycle_actif_sidebar) if cycle_actif_sidebar else ""

        classes_du_cycle = (
            [c for c in classes_query if _normaliser_texte(getattr(c, "cycle", "")) == cycle_norm]
            if cycle_norm
            else classes_query
        )
        classes_disponibles = classes_du_cycle if classes_du_cycle else classes_query
        noms_classes = [c.libelle for c in classes_disponibles if c.libelle]

        card_html = (
            '<div class="edt-card">'
            '<div style="font-size: 3.5rem; margin-right: 25px;">🕒</div>'
            "<div>"
            f'<div style="font-size: 0.85rem; font-weight: 700; letter-spacing: 0.8px; color: #dbeafe;">{html.escape(entete_officiel)}</div>'
            f"<h2>Emploi du Temps — {html.escape(school_name)}</h2>"
            "<p>Édition rapide par grille matricielle et consultation officielle</p>"
            "</div>"
            "</div>"
        )
        st.markdown(card_html, unsafe_allow_html=True)

        st.markdown('<div class="context-box">', unsafe_allow_html=True)
        st.markdown("#### 🎯 Sélection de la classe")
        classe_selectionnee = st.selectbox(
            "Choisir une classe",
            noms_classes,
            key=f"edt_admin_classe_select_s{ecole_active_id}_{cycle_norm or 'all'}",
        )
        st.markdown("</div>", unsafe_allow_html=True)

        classe_obj = next(
            (c for c in classes_disponibles if c.libelle == classe_selectionnee), None
        )

        if classe_obj:
            jours_ordre = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]
            creneaux_horaires = [
                "08h00 - 09h00",
                "09h00 - 10h00",
                "10h00 - 11h00",
                "11h30 - 12h30",
                "12h30 - 13h30",
                "13h30 - 14h30",
            ]
            cycle_cible = (
                cycle_actif_sidebar or getattr(classe_obj, "cycle", None) or "Collège"
            )

            tab_saisie_grille, tab_consultation, tab_grille_cycle = st.tabs(
                [
                    "✏️ Grille de Saisie Interactive",
                    "📊 Consultation & Exportation",
                    f"🗓️ Grille Matricielle Globale ({cycle_cible})",
                ]
            )

            with tab_saisie_grille:
                st.markdown(
                    f'<h4 class="tab-title">✏️ Édition directe de l’Emploi du Temps — Classe : {html.escape(classe_selectionnee)}</h4>',
                    unsafe_allow_html=True,
                )
                st.markdown(
                    "Remplissez directement les cellules avec les matières (ex: *Mathématiques*, *S.V.T*, *Français*). Laissez `-` si pas de cours."
                )

                edt_existants = (
                    db.query(EmploiDuTemps)
                    .filter(
                        EmploiDuTemps.school_id == ecole_active_id,
                        (EmploiDuTemps.classe_id == classe_obj.id)
                        | (EmploiDuTemps.classe == classe_selectionnee),
                    )
                    .all()
                )

                dict_existant = {(e.heure, e.jour): e.matiere for e in edt_existants}

                data_grille_edit = []
                for h in creneaux_horaires:
                    ligne = {"Heure / Créneau": h}
                    for j in jours_ordre:
                        ligne[j] = dict_existant.get((h, j), "-")
                    data_grille_edit.append(ligne)

                df_editable = pd.DataFrame(data_grille_edit)

                edited_df = st.data_editor(
                    df_editable,
                    use_container_width=True,
                    num_rows="fixed",
                    key=f"editor_edt_s{ecole_active_id}_{classe_obj.id}",
                )

                if st.button(
                    "💾 Enregistrer toute la grille",
                    type="primary",
                    use_container_width=True,
                    key=f"save_edt_s{ecole_active_id}_{classe_obj.id}",
                ):
                    enseignants_ecole = []
                    if Enseignant is not None:
                        ens_q = db.query(Enseignant).filter(
                            Enseignant.school_id == ecole_active_id
                        )
                        if hasattr(Enseignant, "deleted_at"):
                            ens_q = ens_q.filter(Enseignant.deleted_at.is_(None))
                        enseignants_ecole = ens_q.all()

                    db.query(EmploiDuTemps).filter(
                        EmploiDuTemps.school_id == ecole_active_id,
                        (EmploiDuTemps.classe_id == classe_obj.id)
                        | (EmploiDuTemps.classe == classe_selectionnee),
                    ).delete(synchronize_session=False)

                    for _, row in edited_df.iterrows():
                        heure_creneau = row["Heure / Créneau"]
                        for jour in jours_ordre:
                            val_matiere = str(row.get(jour, "")).strip()
                            if (
                                val_matiere
                                and val_matiere != "-"
                                and val_matiere.lower() != "nan"
                            ):
                                nom_prof, contact_prof = _resoudre_enseignant_et_contact(
                                    enseignants_ecole, classe_selectionnee, val_matiere
                                )
                                nouveau_cours = EmploiDuTemps(
                                    school_id=ecole_active_id,
                                    classe_id=classe_obj.id,
                                    classe=classe_selectionnee,
                                    jour=jour,
                                    heure=heure_creneau,
                                    matiere=val_matiere,
                                    enseignant=nom_prof,
                                    contact=contact_prof,
                                )
                                db.add(nouveau_cours)

                    db.commit()
                    st.success(
                        f"✅ Emploi du temps de la classe **{classe_selectionnee}** mis à jour avec succès !"
                    )
                    st.rerun()

            with tab_consultation:
                st.markdown(
                    f'<h4 class="tab-title">📊 Consultation & Exportation — Classe : {html.escape(classe_selectionnee)}</h4>',
                    unsafe_allow_html=True,
                )

                edt_list = (
                    db.query(EmploiDuTemps)
                    .filter(
                        EmploiDuTemps.school_id == ecole_active_id,
                        (EmploiDuTemps.classe_id == classe_obj.id)
                        | (EmploiDuTemps.classe == classe_selectionnee),
                    )
                    .all()
                )

                if edt_list:
                    data_brute = [
                        {
                            "Jour": getattr(e, "jour", "—"),
                            "Heure": getattr(e, "heure", "—"),
                            "Matière": getattr(e, "matiere", "—"),
                            "Enseignant": getattr(e, "enseignant", "—"),
                            "Contact": getattr(e, "contact", "—"),
                        }
                        for e in edt_list
                    ]
                    df_brut = pd.DataFrame(data_brute)

                    col_e1, col_e2 = st.columns(2)
                    with col_e1:
                        csv_data = df_brut.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            label="📥 Exporter en CSV",
                            data=csv_data,
                            file_name=f"emploi_du_temps_s{ecole_active_id}_{classe_selectionnee}.csv",
                            mime="text/csv",
                            use_container_width=True,
                            key=f"dl_edt_classe_s{ecole_active_id}_{classe_obj.id}",
                        )
                    with col_e2:
                        if st.button(
                            "🖨️ Imprimer / PDF",
                            use_container_width=True,
                            key=f"btn_print_classe_s{ecole_active_id}_{classe_obj.id}",
                        ):
                            st.info(
                                "💡 Utilisez le bouton **Imprimer cette grille** dans le tableau ci-dessous ou le raccourci **Ctrl + P**."
                            )

                    st.markdown("---")
                    st.markdown("##### 📅 Grille Matricielle Officielle")

                    heures_presents = sorted(
                        list({e.heure for e in edt_list if getattr(e, "heure", None)})
                    )
                    jours_presents = {e.jour for e in edt_list if getattr(e, "jour", None)}
                    jours_actifs = [j for j in jours_ordre if j in jours_presents]

                    edt_dict = {(e.jour, e.heure): e for e in edt_list}

                    grille_data = []
                    for h in heures_presents:
                        ligne = {"Heure / Créneau": h}
                        for j in jours_actifs:
                            match_cours = edt_dict.get((j, h))
                            if match_cours:
                                mat = getattr(match_cours, "matiere", "—")
                                prof = getattr(match_cours, "enseignant", "")
                                prof_html = (
                                    f"<br><span style='font-size:0.75rem; color:#94a3b8;'>👨‍🏫 {html.escape(str(prof))}</span>"
                                    if prof
                                    else ""
                                )
                                ligne[j] = f"📖 {html.escape(str(mat))}{prof_html}"
                            else:
                                ligne[j] = "—"
                        grille_data.append(ligne)

                    if grille_data:
                        df_grille = pd.DataFrame(grille_data)
                        headers_html = "".join(
                            f"<th>{html.escape(str(col))}</th>" for col in df_grille.columns
                        )
                        lignes_html = ""
                        for _, row in df_grille.iterrows():
                            ligne_tr = "<tr>"
                            for col in df_grille.columns:
                                val = row[col]
                                if col == "Heure / Créneau":
                                    ligne_tr += (
                                        f"<td style='font-weight: 600; background-color: #1e293b; color: #60a5fa;'>{html.escape(str(val))}</td>"
                                    )
                                else:
                                    ligne_tr += (
                                        f"<td style='text-align: center; vertical-align: middle;'>{val}</td>"
                                    )
                            ligne_tr += "</tr>"
                            lignes_html += ligne_tr

                        date_edition_cls = (
                            f"Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}"
                        )
                        html_grille = _construire_html_grille(
                            headers_html,
                            lignes_html,
                            compact=False,
                            titre_impression=f"Emploi du Temps — Classe : {classe_selectionnee}",
                            etablissement=school_name,
                            date_edition=date_edition_cls,
                            format_papier="A4",
                            entete_officiel=entete_officiel,
                            pied_officiel=pied_officiel,
                        )
                        components.html(html_grille, height=410, scrolling=True)

                    st.markdown("---")
                    st.markdown("##### 📋 Liste Détaillée")
                    st.dataframe(df_brut, use_container_width=True)
                else:
                    st.info(
                        f"ℹ️ Aucun emploi du temps n'a encore été enregistré pour la classe de **{classe_selectionnee}**. Utilisez l'onglet **Grille de Saisie Interactive** pour le remplir en un clin d'œil !"
                    )

            with tab_grille_cycle:
                _rendre_grille_matricielle_cycle(
                    db,
                    ecole_active_id,
                    cycle_cible,
                    jours_ordre,
                    creneaux_horaires,
                    school_name=school_name,
                    entete_officiel=entete_officiel,
                    pied_officiel=pied_officiel,
                )
        else:
            st.warning("⚠️ Veuillez sélectionner une classe valide.")

        st.markdown(
            f'<div class="edt-footer-bar">{html.escape(pied_officiel)}</div>',
            unsafe_allow_html=True,
        )
    finally:
        db.close()


run = afficher_emploi_du_temps
main = afficher_emploi_du_temps
render = afficher_emploi_du_temps