from datetime import datetime
import unicodedata
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from database.db_config import SessionLocal
from database.models import Classe, EmploiDuTemps, School


def _normaliser_texte(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())


def _rendre_grille_matricielle_cycle(
    db, ecole_active_id, cycle_cible, jours_ordre, creneaux_horaires
):
    """Affiche une seule grille matricielle pour le cycle donné avec uniquement les classes de ce cycle."""
    if not cycle_cible:
        st.warning("⚠️ Le cycle de la classe sélectionnée n'est pas défini.")
        return

    classes_cycle_q = db.query(Classe).filter(
        Classe.school_id == ecole_active_id,
        Classe.cycle == cycle_cible,
    )
    if hasattr(Classe, "deleted_at"):
        classes_cycle_q = classes_cycle_q.filter(Classe.deleted_at.is_(None))

    classes_cycle = classes_cycle_q.all()
    noms_classes_cycle = sorted(
        list({str(c.libelle).strip() for c in classes_cycle if getattr(c, "libelle", None)})
    )

    if not noms_classes_cycle:
        st.info(f"ℹ️ Aucune classe active trouvée pour le cycle **{cycle_cible}**.")
        return

    st.markdown(
        f'<h4 class="tab-title">🗓️ Grille Matricielle Globale — Cycle : {cycle_cible}</h4>',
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

    matrice = {}  # (jour, heure, classe_officielle) -> list of dict(matiere, enseignant)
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

    # Export CSV de la grille globale du cycle
    lignes_csv = []
    for j in jours_actifs:
        for h in heures_actives:
            row_dict = {"Jour": j, "Heure / Créneau": h}
            for cls_nom in noms_classes_cycle:
                entries = matrice.get((j, h, cls_nom), [])
                if entries:
                    row_dict[cls_nom] = " / ".join(
                        f"{e['matiere']} ({e['enseignant']})"
                        if e["enseignant"] and e["enseignant"] != "Administration"
                        else e["matiere"]
                        for e in entries
                    )
                else:
                    row_dict[cls_nom] = "—"
            lignes_csv.append(row_dict)

    df_cycle = pd.DataFrame(lignes_csv)
    csv_cycle = df_cycle.to_csv(index=False).encode("utf-8-sig")

    col_g1, col_g2 = st.columns(2)
    with col_g1:
        st.download_button(
            label=f"📥 Exporter la Grille Globale {cycle_cible} (CSV)",
            data=csv_cycle,
            file_name=f"grille_matricielle_{_normaliser_texte(cycle_cible)}.csv",
            mime="text/csv",
            use_container_width=True,
            key=f"dl_grille_matricielle_{_normaliser_texte(cycle_cible)}",
        )
    with col_g2:
        if st.button(
            "🖨️ Imprimer / PDF",
            use_container_width=True,
            key=f"btn_print_grille_{_normaliser_texte(cycle_cible)}",
        ):
            st.info(
                "💡 Utilisez le raccourci **Ctrl + P** de votre navigateur pour imprimer ou enregistrer en PDF."
            )

    st.markdown("---")

    # Construction de la grille matricielle HTML unique du cycle
    headers_classes = "".join(f"<th>{cls_nom}</th>" for cls_nom in noms_classes_cycle)
    tbody_html = ""

    for j in jours_actifs:
        for idx_h, h in enumerate(heures_actives):
            tbody_html += "<tr>"
            if idx_h == 0:
                tbody_html += (
                    f"<td rowspan='{len(heures_actives)}' class='jour-col'>{j}</td>"
                )
            tbody_html += f"<td class='heure-col'>{h}</td>"

            for cls_nom in noms_classes_cycle:
                entries = matrice.get((j, h, cls_nom), [])
                if entries:
                    blocs = []
                    for e in entries:
                        prof_txt = (
                            f"<div class='prof-txt'>👨‍🏫 {e['enseignant']}</div>"
                            if e["enseignant"] and e["enseignant"] != "Administration"
                            else ""
                        )
                        blocs.append(
                            f"<div class='mat-txt'>📖 {e['matiere']}</div>{prof_txt}"
                        )
                    tbody_html += f"<td>{'<hr class=\"cell-sep\">'.join(blocs)}</td>"
                else:
                    tbody_html += "<td class='empty-cell'>—</td>"
            tbody_html += "</tr>"

    html_grille_cycle = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <style>
            @page {{ size: A4 landscape; margin: 8mm; }}
            @media print {{
                body {{ background: #ffffff !important; color: #000000 !important; }}
                .grid-table th {{ background: #1e293b !important; color: #ffffff !important; }}
                .grid-table td {{ background: #ffffff !important; color: #000000 !important; border: 1px solid #94a3b8 !important; }}
            }}
            body {{
                background-color: #0e1117;
                color: #f3f4f6;
                font-family: sans-serif;
                margin: 0;
                padding: 4px;
            }}
            .grid-table {{
                width: 100%;
                border-collapse: collapse;
                border-radius: 8px;
                overflow: hidden;
                border: 1px solid #334155;
            }}
            .grid-table th {{
                background-color: #1e293b;
                color: #e2e8f0;
                text-align: center;
                padding: 10px 8px;
                font-size: 0.85rem;
                border-bottom: 2px solid #475569;
                border-right: 1px solid #334155;
            }}
            .grid-table td {{
                background-color: #0f172a;
                color: #cbd5e0;
                text-align: center;
                vertical-align: middle;
                padding: 8px 6px;
                font-size: 0.80rem;
                border-bottom: 1px solid #1e293b;
                border-right: 1px solid #1e293b;
            }}
            .jour-col {{
                font-weight: 700;
                background-color: #161e2e !important;
                color: #60a5fa !important;
                width: 90px;
            }}
            .heure-col {{
                font-weight: 600;
                background-color: #1e293b !important;
                color: #93c5fd !important;
                white-space: nowrap;
                width: 115px;
            }}
            .mat-txt {{
                color: #34d399;
                font-weight: 700;
                font-size: 0.82rem;
            }}
            .prof-txt {{
                color: #94a3b8;
                font-size: 0.72rem;
                margin-top: 2px;
            }}
            .empty-cell {{
                color: #64748b;
            }}
            .cell-sep {{
                border: 0;
                border-top: 1px dashed #334155;
                margin: 4px 0;
            }}
        </style>
    </head>
    <body>
        <table class="grid-table">
            <thead>
                <tr>
                    <th>Jour</th>
                    <th>Heure / Créneau</th>
                    {headers_classes}
                </tr>
            </thead>
            <tbody>
                {tbody_html}
            </tbody>
        </table>
    </body>
    </html>
    """
    hauteur_estimee = max(380, min(920, 90 + len(jours_actifs) * len(heures_actives) * 44))
    components.html(html_grille_cycle, height=hauteur_estimee, scrolling=True)


def afficher_emploi_du_temps():
    st.markdown("""
        <style>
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
        </style>
    """, unsafe_allow_html=True)

    st.markdown("## 🕒 Gestion et Grille Matricielle des Emplois du Temps")
    st.markdown("Saisissez et consultez les emplois du temps de manière fluide et rapide sous forme de grille interactive.")
    st.markdown("---")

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
        school_name = ecole_courante.nom if ecole_courante else st.session_state.get("school_name", "Établissement")

        classes_q = db.query(Classe).filter(Classe.school_id == ecole_active_id)
        if hasattr(Classe, "deleted_at"):
            classes_q = classes_q.filter(Classe.deleted_at.is_(None))
        classes_query = classes_q.all()

        if not classes_query:
            st.warning(f"⚠️ Aucune classe n'est configurée dans l'établissement **{school_name}**.")
            return

        noms_classes = [c.libelle for c in classes_query if c.libelle]

        card_html = (
            '<div class="edt-card">'
            '<div style="font-size: 3.5rem; margin-right: 25px;">🕒</div>'
            '<div>'
            f'<h2>Emploi du Temps — {school_name}</h2>'
            '<p>Édition rapide par grille matricielle et consultation officielle</p>'
            '</div>'
            '</div>'
        )
        st.markdown(card_html, unsafe_allow_html=True)

        st.markdown('<div class="context-box">', unsafe_allow_html=True)
        st.markdown("#### 🎯 Sélection de la classe")
        classe_selectionnee = st.selectbox("Choisir une classe", noms_classes, key="edt_admin_classe_select")
        st.markdown('</div>', unsafe_allow_html=True)

        classe_obj = next((c for c in classes_query if c.libelle == classe_selectionnee), None)

        if classe_obj:
            jours_ordre = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]
            creneaux_horaires = [
                "08h00 - 09h00", "09h00 - 10h00", "10h00 - 11h00",
                "11h30 - 12h30", "12h30 - 13h30", "13h30 - 14h30"
            ]
            cycle_cible = getattr(classe_obj, "cycle", None) or st.session_state.get("cycle_actif", "Collège")

            tab_saisie_grille, tab_consultation, tab_grille_cycle = st.tabs([
                "✏️ Grille de Saisie Interactive",
                "📊 Consultation & Exportation",
                f"🗓️ Grille Matricielle Globale ({cycle_cible})",
            ])

            with tab_saisie_grille:
                st.markdown(f'<h4 class="tab-title">✏️ Édition directe de l’Emploi du Temps — Classe : {classe_selectionnee}</h4>', unsafe_allow_html=True)
                st.markdown("Remplissez directement les cellules avec les matières (ex: *Mathématiques*, *S.V.T*, *Français*). Laissez `-` si pas de cours.")

                edt_existants = db.query(EmploiDuTemps).filter(
                    EmploiDuTemps.school_id == ecole_active_id,
                    (EmploiDuTemps.classe_id == classe_obj.id) | (EmploiDuTemps.classe == classe_selectionnee)
                ).all()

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
                    key=f"editor_edt_{classe_selectionnee}"
                )

                if st.button("💾 Enregistrer toute la grille", type="primary", use_container_width=True):
                    db.query(EmploiDuTemps).filter(
                        EmploiDuTemps.school_id == ecole_active_id,
                        (EmploiDuTemps.classe_id == classe_obj.id) | (EmploiDuTemps.classe == classe_selectionnee)
                    ).delete(synchronize_session=False)

                    for _, row in edited_df.iterrows():
                        heure_creneau = row["Heure / Créneau"]
                        for jour in jours_ordre:
                            val_matiere = str(row.get(jour, "")).strip()
                            if val_matiere and val_matiere != "-" and val_matiere != "nan":
                                nouveau_cours = EmploiDuTemps(
                                    school_id=ecole_active_id,
                                    classe_id=classe_obj.id,
                                    classe=classe_selectionnee,
                                    jour=jour,
                                    heure=heure_creneau,
                                    matiere=val_matiere,
                                    enseignant="Administration",
                                    contact="—"
                                )
                                db.add(nouveau_cours)

                    db.commit()
                    st.success(f"✅ Emploi du temps de la classe **{classe_selectionnee}** mis à jour avec succès !")
                    st.rerun()

            with tab_consultation:
                st.markdown(f'<h4 class="tab-title">📊 Consultation & Exportation — Classe : {classe_selectionnee}</h4>', unsafe_allow_html=True)

                edt_list = db.query(EmploiDuTemps).filter(
                    EmploiDuTemps.school_id == ecole_active_id,
                    (EmploiDuTemps.classe_id == classe_obj.id) | (EmploiDuTemps.classe == classe_selectionnee)
                ).all()

                if edt_list:
                    data_brute = []
                    for e in edt_list:
                        data_brute.append({
                            "Jour": getattr(e, 'jour', '—'),
                            "Heure": getattr(e, 'heure', '—'),
                            "Matière": getattr(e, 'matiere', '—'),
                            "Enseignant": getattr(e, 'enseignant', '—'),
                            "Contact": getattr(e, 'contact', '—')
                        })
                    df_brut = pd.DataFrame(data_brute)

                    col_e1, col_e2 = st.columns(2)
                    with col_e1:
                        csv_data = df_brut.to_csv(index=False).encode('utf-8')
                        st.download_button(
                            label="📥 Exporter en CSV",
                            data=csv_data,
                            file_name=f"emploi_du_temps_{classe_selectionnee}.csv",
                            mime="text/csv",
                            use_container_width=True,
                            key=f"dl_edt_classe_{classe_selectionnee}",
                        )
                    with col_e2:
                        if st.button("🖨️ Imprimer / PDF", use_container_width=True, key=f"btn_print_classe_{classe_selectionnee}"):
                            st.info("💡 Utilisez le raccourci **Ctrl + P** de votre navigateur pour imprimer ou enregistrer en PDF.")

                    st.markdown("---")
                    st.markdown("##### 📅 Grille Matricielle Officielle")

                    heures_presents = sorted(list(set(e.heure for e in edt_list if e.heure)))
                    jours_presents = set(e.jour for e in edt_list if e.jour)
                    jours_actifs = [j for j in jours_ordre if j in jours_presents]

                    edt_dict = {(e.jour, e.heure): e for e in edt_list}

                    grille_data = []
                    for h in heures_presents:
                        ligne = {"Heure / Créneau": h}
                        for j in jours_actifs:
                            match_cours = edt_dict.get((j, h))
                            if match_cours:
                                mat = getattr(match_cours, 'matiere', '—')
                                prof = getattr(match_cours, 'enseignant', '')
                                ligne[j] = f"📖 {mat}" + (f"<br><span style='font-size:0.75rem; color:#94a3b8;'>👨‍🏫 {prof}</span>" if prof else "")
                            else:
                                ligne[j] = "—"
                        grille_data.append(ligne)

                    if grille_data:
                        df_grille = pd.DataFrame(grille_data)
                        headers_html = "".join([f"<th>{col}</th>" for col in df_grille.columns])
                        lignes_html = ""
                        for _, row in df_grille.iterrows():
                            ligne_tr = "<tr>"
                            for col in df_grille.columns:
                                val = row[col]
                                if col == "Heure / Créneau":
                                    ligne_tr += f"<td style='font-weight: 600; background-color: #1e293b; color: #60a5fa;'>{val}</td>"
                                else:
                                    ligne_tr += f"<td style='text-align: center; vertical-align: middle;'>{val}</td>"
                            ligne_tr += "</tr>"
                            lignes_html += ligne_tr

                        html_grille = f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>body {{ background-color: #0e1117; color: #f3f4f6; font-family: sans-serif; margin: 0; padding: 0; }} .grid-table {{ width: 100%; border-collapse: collapse; border-radius: 8px; overflow: hidden; border: 1px solid #334155; }} .grid-table th {{ background-color: #1e293b; color: #e2e8f0; text-align: center; padding: 12px 8px; font-size: 0.85rem; border-bottom: 2px solid #475569; }} .grid-table td {{ background-color: #0f172a; color: #cbd5e0; padding: 12px 8px; font-size: 0.80rem; border-bottom: 1px solid #1e293b; border-right: 1px solid #1e293b; height: 60px; }}</style></head><body><table class='grid-table'><thead><tr>{headers_html}</tr></thead><tbody>{lignes_html}</tbody></table></body></html>"
                        components.html(html_grille, height=350, scrolling=True)

                    st.markdown("---")
                    st.markdown("##### 📋 Liste Détaillée")
                    st.dataframe(df_brut, use_container_width=True)
                else:
                    st.info(f"ℹ️ Aucun emploi du temps n'a encore été enregistré pour la classe de **{classe_selectionnee}**. Utilisez l'onglet **Grille de Saisie Interactive** pour le remplir en un clin d'œil !")

            with tab_grille_cycle:
                _rendre_grille_matricielle_cycle(
                    db, ecole_active_id, cycle_cible, jours_ordre, creneaux_horaires
                )
        else:
            st.warning("⚠️ Veuillez sélectionner une classe valide.")

    except Exception as e:
        st.error(f"⚠️ Une erreur est survenue lors du chargement de l'emploi du temps : {e}")
    finally:
        db.close()


afficher_emploi_temps = afficher_emploi_du_temps
run = afficher_emploi_du_temps