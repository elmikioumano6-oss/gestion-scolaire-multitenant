from datetime import datetime
from pathlib import Path
import base64
import hashlib
import io
import mimetypes
import os
import re
import unicodedata
import uuid

import pandas as pd
from PIL import Image
import streamlit as st

from database.audit import log_action_erp
from database.db_config import SessionLocal
from database.models import Classe, Eleve, Paiement, School
from utils.excel_template import generer_modele_excel_eleves, slugify_school_name

PROJECT_ROOT = Path(__file__).resolve().parent.parent

CANDIDATS_DIRECTS_LOGOS: dict[int, list[str]] = {
    1: ["Logo CSP-RAHMAT-FH.png"],
    2: ["Logo L'ETOILE DU SUCCES.png"],
    4: ["Logo CSP LE CHALLENGE.png"],
    15: ["logo_ACADEMIE-ROYALE.png"],
}

CHARTES_ECOLES: dict[int, dict[str, str]] = {
    2: {"primaire": "1B365D", "secondaire": "7A1C24"},
}


def _norm_col(name: str) -> str:
    txt = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    return txt.strip().lower().replace(" ", "_").replace("-", "_")


def _normaliser_texte(texte: str | None) -> str:
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())


def _couleur_hex_valide(valeur: str | None, defaut: str = "#800020") -> str:
    if not valeur:
        return defaut
    s = str(valeur).strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
        s = s.lstrip("#").upper()
        return f"#{s}"
    if re.fullmatch(r"#?[0-9a-fA-F]{3}", s):
        s = s.lstrip("#")
        return "#" + "".join(c * 2 for c in s).upper()
    return defaut


def _hex_sans_diese(hex_color: str | None, defaut: str = "1B365D") -> str:
    valide = _couleur_hex_valide(hex_color, f"#{defaut}")
    return valide.lstrip("#")


def _get_image_base64(path: str | Path) -> str:
    p = Path(path)
    if p.exists() and p.is_file():
        return base64.b64encode(p.read_bytes()).decode("ascii")
    return ""


def _resoudre_logo_ecole_b64(
    ecole: School | None,
    school_id: int | None,
    nom_ecole: str = "",
    code_ecole: str = "",
) -> tuple[str, str]:
    """Retourne (mime, base64) du logo propre à school_id sans fuite inter-écoles."""
    if ecole:
        for attr in ("logo_base64", "logo_data_uri"):
            val = getattr(ecole, attr, None)
            if val and str(val).strip():
                s = str(val).strip()
                if s.startswith("data:"):
                    entete, _, donnees = s.partition(",")
                    mime = entete.split(";")[0].replace("data:", "") or "image/png"
                    return mime, donnees
                return "image/png", s

        for attr in ("logo_url", "logo_path", "logo"):
            val = getattr(ecole, attr, None)
            if val and str(val).strip():
                s = str(val).strip()
                if s.startswith("data:"):
                    entete, _, donnees = s.partition(",")
                    mime = entete.split(";")[0].replace("data:", "") or "image/png"
                    return mime, donnees
                candidat_db = Path(s)
                if not candidat_db.is_absolute():
                    candidat_db = PROJECT_ROOT / candidat_db
                if candidat_db.exists() and candidat_db.name.lower() != "logo_actif_ecole.png":
                    mime = mimetypes.guess_type(str(candidat_db))[0] or "image/png"
                    b64 = _get_image_base64(candidat_db)
                    if b64:
                        return mime, b64

    candidats: list[Path] = []
    if school_id in CANDIDATS_DIRECTS_LOGOS:
        for nom in CANDIDATS_DIRECTS_LOGOS[school_id]:
            candidats.extend([
                PROJECT_ROOT / nom,
                PROJECT_ROOT / "logos" / nom,
                PROJECT_ROOT / "assets" / nom,
            ])

    slug = slugify_school_name(nom_ecole, school_id or 0)
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        if school_id is not None:
            candidats.extend([
                PROJECT_ROOT / f"logo_{school_id}{ext}",
                PROJECT_ROOT / "logos" / f"logo_{school_id}{ext}",
                PROJECT_ROOT / "assets" / f"logo_{school_id}{ext}",
            ])
        candidats.extend([
            PROJECT_ROOT / f"logo_{slug}{ext}",
            PROJECT_ROOT / "logos" / f"{slug}{ext}",
            PROJECT_ROOT / "assets" / f"logo_{slug}{ext}",
            PROJECT_ROOT / f"logo{ext}",
        ])

    tokens = [
        re.sub(r"[^a-z0-9]", "", _normaliser_texte(v))
        for v in (code_ecole, nom_ecole)
        if v
    ]
    tokens = [t for t in tokens if len(t) > 2]

    dossiers_scan = [PROJECT_ROOT, PROJECT_ROOT / "logos", PROJECT_ROOT / "assets"]
    for dossier in dossiers_scan:
        if not dossier.exists() or not dossier.is_dir():
            continue
        for fichier in sorted(dossier.iterdir()):
            if not fichier.is_file():
                continue
            bas = fichier.name.lower()
            if bas == "logo_actif_ecole.png":
                continue
            if not bas.endswith((".png", ".jpg", ".jpeg", ".webp")):
                continue
            norm_f = re.sub(r"[^a-z0-9]", "", _normaliser_texte(fichier.name))
            if school_id != 1 and "rahmat" in norm_f:
                continue
            if any(t in norm_f for t in tokens):
                candidats.append(fichier)

    for chemin in candidats:
        if chemin.exists() and chemin.is_file():
            mime = mimetypes.guess_type(str(chemin))[0] or "image/png"
            b64 = _get_image_base64(chemin)
            if b64:
                return mime, b64

    return "image/png", ""


def _extraire_palette_depuis_b64(
    logo_b64: str,
    defaut_primaire: str = "#800020",
    defaut_secondaire: str = "#000080",
) -> tuple[str, str]:
    """Extrait (primaire, secondaire) depuis un logo encodé en base64."""
    if not logo_b64:
        return defaut_primaire, defaut_secondaire

    try:
        raw = base64.b64decode(logo_b64, validate=False)
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        img.thumbnail((96, 96))

        compteur: dict[tuple[int, int, int], float] = {}
        for r, g, b, a in img.getdata():  # type: ignore[misc]
            if a < 128:
                continue
            if max(r, g, b) > 240 and min(r, g, b) > 220:
                continue
            if max(r, g, b) < 28:
                continue
            qr, qg, qb = (r // 24) * 24, (g // 24) * 24, (b // 24) * 24
            saturation = (max(r, g, b) - min(r, g, b)) / max(1, max(r, g, b))
            cle = (qr, qg, qb)
            compteur[cle] = compteur.get(cle, 0.0) + (1.0 + 2.5 * saturation)

        if not compteur:
            return defaut_primaire, defaut_secondaire

        palette = sorted(compteur.items(), key=lambda kv: kv[1], reverse=True)
        primaire = "#{:02X}{:02X}{:02X}".format(*palette[0][0])

        secondaire = defaut_secondaire
        for (r, g, b), _ in palette[1:]:
            dist = (
                abs(r - palette[0][0][0])
                + abs(g - palette[0][0][1])
                + abs(b - palette[0][0][2])
            )
            if dist >= 75:
                secondaire = f"#{r:02X}{g:02X}{b:02X}"
                break

        return (
            _couleur_hex_valide(primaire, defaut_primaire),
            _couleur_hex_valide(secondaire, defaut_secondaire),
        )
    except Exception:
        return defaut_primaire, defaut_secondaire


def _recuperer_charte_ecole(school_id: int, school_name: str | None) -> dict[str, str | None]:
    nom_ecole = school_name
    code_ecole = ""
    devise = st.session_state.get("devise_ecole") or st.session_state.get("school_motto")
    ecole = None

    db = SessionLocal()
    try:
        ecole = db.query(School).filter(School.id == school_id).first()
        if ecole:
            nom_ecole = nom_ecole or ecole.nom
            code_ecole = getattr(ecole, "code", "") or ""
            if not devise and getattr(ecole, "devise", None):
                devise_raw = str(ecole.devise)
                if "Ã" not in devise_raw and "\ufffd" not in devise_raw:
                    devise = devise_raw

        _, logo_b64 = _resoudre_logo_ecole_b64(ecole, school_id, nom_ecole or "", code_ecole)
    finally:
        db.close()

    charte_fixe = CHARTES_ECOLES.get(school_id, {})
    defaut_p = _couleur_hex_valide(charte_fixe.get("primaire"), "#1B365D")
    defaut_s = _couleur_hex_valide(charte_fixe.get("secondaire"), "#7A1C24")

    cache_palette = st.session_state.setdefault("_palette_logos_ecole", {})
    sig_logo = hashlib.md5(logo_b64.encode("utf-8")).hexdigest()[:12] if logo_b64 else "none"
    cache_key = f"{school_id}:{sig_logo}"
    if cache_key not in cache_palette:
        cache_palette[cache_key] = _extraire_palette_depuis_b64(logo_b64, defaut_p, defaut_s)
    auto_primaire, auto_secondaire = cache_palette[cache_key]

    primaire_session = (
        st.session_state.get("couleur_primaire")
        or st.session_state.get("school_primary_color")
        or (getattr(ecole, "couleur_primaire", None) if ecole else None)
        or (getattr(ecole, "primary_color", None) if ecole else None)
    )
    secondaire_session = (
        st.session_state.get("couleur_secondaire")
        or st.session_state.get("school_secondary_color")
        or (getattr(ecole, "couleur_secondaire", None) if ecole else None)
        or (getattr(ecole, "secondary_color", None) if ecole else None)
    )

    primaire = _hex_sans_diese(primaire_session or auto_primaire, defaut_p.lstrip("#"))
    secondaire = _hex_sans_diese(secondaire_session or auto_secondaire, defaut_s.lstrip("#"))

    return {
        "nom": nom_ecole,
        "devise": devise,
        "primaire": primaire,
        "secondaire": secondaire,
    }


def _parse_montant(val) -> float:
    if val is None or pd.isna(val):
        return 0.0
    txt = str(val).strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not txt or txt.lower() == "nan":
        return 0.0
    try:
        mt = float(txt)
        return mt if mt > 0 else 0.0
    except ValueError:
        return 0.0


def _lire_dataframe_import(fichier) -> pd.DataFrame:
    if fichier.name.lower().endswith(".csv"):
        return pd.read_csv(fichier)

    preview = pd.read_excel(fichier, sheet_name=0, header=None, nrows=6)
    header_row = 0
    for idx, r in preview.iterrows():
        vals = [_norm_col(v) for v in r.tolist() if v is not None and not pd.isna(v)]
        if "matricule" in vals and ("nom" in vals or "classe" in vals):
            header_row = idx
            break
    if hasattr(fichier, "seek"):
        fichier.seek(0)
    return pd.read_excel(fichier, sheet_name=0, header=header_row)


def _ajouter_paiement_initial(
    db,
    *,
    school_id: int,
    eleve: Eleve,
    montant: float,
    motif: str,
    mode_reglement: str,
    agent_caisse: str,
    prefix: str,
) -> bool:
    if montant <= 0:
        return False
    ref = f"{prefix}-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    paiement = Paiement(
        school_id=school_id,
        reference_recu=ref,
        eleve_id=eleve.id,
        montant=montant,
        mode_reglement=(mode_reglement or "Espèces").strip(),
        motif=motif,
        nom_payeur=eleve.tuteur or f"{eleve.nom} {eleve.prenom}".strip(),
        contact_payeur=eleve.tuteur or "",
        agent_caisse=agent_caisse or "Administration",
        date_paiement=datetime.now(),
    )
    db.add(paiement)
    return True


def afficher_import_masse():
    st.markdown("""
        <style>
        .import-card {
            background: linear-gradient(135deg, #10b981 0%, #047857 100%);
            border-radius: 12px;
            padding: 20px;
            color: white;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.15);
            margin-bottom: 25px;
            display: flex;
            align-items: center;
        }
        .import-card h2 { margin: 0; color: #ffffff; font-weight: 600; font-size: 1.8rem; padding-bottom: 5px; }
        .import-card p { margin: 0; opacity: 0.9; font-size: 1rem; color: #d1fae5; }
        </style>
    """, unsafe_allow_html=True)

    st.markdown("""
        <div class="import-card">
            <div style="font-size: 3.5rem; margin-right: 25px;">📥</div>
            <div>
                <h2>Import Massif des Élèves</h2>
                <p>Intégrez des centaines d'élèves et leurs versements initiaux en un clic depuis Excel ou CSV.</p>
            </div>
        </div>
    """, unsafe_allow_html=True)

    school_id = st.session_state.get("school_id")
    if not school_id:
        st.warning("⚠️ Veuillez d'abord vous connecter et sélectionner un établissement.")
        return

    school_name = (
        st.session_state.get("school_name")
        or st.session_state.get("nom_ecole")
        or st.session_state.get("etablissement_nom")
    )
    annee_scolaire = str(st.session_state.get("annee_scolaire", "2026-2027"))

    st.markdown("#### 1. Préparer votre fichier")
    st.info(
        "💡 **Règle d'or :** L'en-tête de votre fichier Excel/CSV doit contenir au minimum :\n"
        "`Matricule` | `Nom` | `Prénom` | `Sexe` | `Classe` | `Telephone`\n\n"
        "Colonnes financières **optionnelles** (évitent la double saisie) :\n"
        "`Montant_Inscription` | `Tranche_1` | `Mode_Reglement` | `Montant_Reduction` | `Type_Reduction`"
    )

    charte = _recuperer_charte_ecole(int(school_id), school_name)
    excel_bytes = generer_modele_excel_eleves(
        school_name=charte["nom"],
        school_id=school_id,
        annee_scolaire=annee_scolaire,
        couleur_primaire=charte["primaire"],
        couleur_secondaire=charte["secondaire"],
        devise=charte["devise"],
    )
    file_slug = slugify_school_name(charte["nom"], school_id)

    st.download_button(
        label="⬇️ Télécharger le modèle Excel structuré (.xlsx)",
        data=excel_bytes,
        file_name=f"modele_import_eleves_{file_slug}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.markdown("#### 2. Charger le fichier")
    fichier = st.file_uploader("Sélectionnez votre fichier (.xlsx ou .csv)", type=["xlsx", "csv"])

    if fichier:
        try:
            df = _lire_dataframe_import(fichier)
            st.success(f"✅ Fichier lu avec succès : **{len(df)} lignes** détectées.")

            with st.expander("👁️ Aperçu des premières lignes du fichier"):
                st.dataframe(df.head(), use_container_width=True)

            if st.button("🚀 Lancer l'importation sécurisée", type="primary"):
                db = SessionLocal()
                try:
                    ajouts = 0
                    doublons = 0
                    erreurs_classe = 0
                    paiements_crees = 0

                    classes_existantes = {
                        c.libelle.lower().strip(): c.id
                        for c in db.query(Classe).filter(Classe.school_id == school_id).all()
                    }

                    agent_caisse = str(st.session_state.get("username", "Administration"))
                    cycle_actif = st.session_state.get("cycle_actif", "Collège")

                    progress_bar = st.progress(0)
                    total_rows = max(len(df), 1)

                    for index, row in df.iterrows():
                        progress_bar.progress(min((index + 1) / total_rows, 1.0))
                        row_map = {_norm_col(k): v for k, v in row.items()}

                        matricule = str(row_map.get("matricule", "")).strip()
                        if not matricule or matricule.lower() == "nan":
                            continue

                        nom_classe = str(row_map.get("classe", "")).lower().strip()

                        existe = db.query(Eleve).filter(
                            Eleve.school_id == school_id,
                            Eleve.matricule == matricule,
                        ).first()
                        if existe:
                            doublons += 1
                            continue

                        classe_id = classes_existantes.get(nom_classe)
                        if not classe_id:
                            erreurs_classe += 1
                            continue

                        tel_raw = row_map.get("telephone") or row_map.get("tel") or row_map.get("contact")
                        tel_val = str(tel_raw).strip() if tel_raw is not None and not pd.isna(tel_raw) else ""
                        if not tel_val or tel_val.lower() == "nan":
                            tel_val = None

                        reduction_val = _parse_montant(
                            row_map.get("montant_reduction") or row_map.get("reduction")
                        )
                        type_reduc_raw = row_map.get("type_reduction")
                        type_reduc_val = (
                            str(type_reduc_raw).strip()
                            if type_reduc_raw is not None
                            and not pd.isna(type_reduc_raw)
                            and str(type_reduc_raw).strip().lower() != "nan"
                            else None
                        )

                        nouvel_eleve = Eleve(
                            school_id=school_id,
                            matricule=matricule,
                            nom=str(row_map.get("nom", "")).upper().strip(),
                            prenom=str(row_map.get("prenom", "")).strip(),
                            sexe=str(row_map.get("sexe", "Masculin")).strip().capitalize() or "Masculin",
                            tuteur=tel_val,
                            classe_id=classe_id,
                            cycle=cycle_actif,
                            montant_reduction=reduction_val,
                            type_reduction=type_reduc_val if reduction_val > 0 else None,
                        )
                        db.add(nouvel_eleve)
                        db.flush()
                        ajouts += 1

                        mode_raw = row_map.get("mode_reglement") or row_map.get("mode")
                        mode_reglement = (
                            str(mode_raw).strip()
                            if mode_raw is not None
                            and not pd.isna(mode_raw)
                            and str(mode_raw).strip().lower() != "nan"
                            else "Espèces"
                        )

                        montant_inscription = _parse_montant(
                            row_map.get("montant_inscription") or row_map.get("frais_inscription")
                        )
                        tranche_1 = _parse_montant(
                            row_map.get("tranche_1")
                            or row_map.get("acompte_scolarite")
                            or row_map.get("premiere_tranche")
                        )

                        if _ajouter_paiement_initial(
                            db,
                            school_id=school_id,
                            eleve=nouvel_eleve,
                            montant=montant_inscription,
                            motif="Inscription",
                            mode_reglement=mode_reglement,
                            agent_caisse=agent_caisse,
                            prefix="INS",
                        ):
                            paiements_crees += 1

                        if _ajouter_paiement_initial(
                            db,
                            school_id=school_id,
                            eleve=nouvel_eleve,
                            montant=tranche_1,
                            motif="Scolarité - 1ère tranche",
                            mode_reglement=mode_reglement,
                            agent_caisse=agent_caisse,
                            prefix="T1",
                        ):
                            paiements_crees += 1

                    db.commit()
                    log_action_erp(
                        module="Import Massif",
                        action=(
                            f"Importation de {ajouts} élèves et {paiements_crees} paiement(s) "
                            f"initiaux via Excel/CSV"
                        ),
                        statut="Succès",
                    )

                    st.markdown("---")
                    st.success("🎉 Importation terminée !")

                    col1, col2, col3, col4 = st.columns(4)
                    col1.metric("✅ Élèves ajoutés", ajouts)
                    col2.metric("⚠️ Doublons ignorés", doublons, help="Élèves ayant déjà le même matricule dans le système.")
                    col3.metric("❌ Erreurs de classe", erreurs_classe, help="Lignes ignorées car la classe n'existe pas dans l'ERP.")
                    col4.metric("💳 Paiements créés", paiements_crees, help="Reçus d'inscription et/ou 1ère tranche enregistrés automatiquement.")

                except Exception as e:
                    db.rollback()
                    st.error(f"❌ Erreur lors de l'insertion en base de données : {e}")
                finally:
                    db.close()

        except Exception as e:
            st.error(f"❌ Erreur lors de la lecture du fichier. Vérifiez son format : {e}")


run = afficher_import_masse