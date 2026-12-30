from datetime import datetime
import unicodedata
import uuid
import pandas as pd
import streamlit as st
from database.db_config import SessionLocal
from pathlib import Path
from PIL import Image
from database.models import Eleve, Classe, Paiement, School
from database.audit import log_action_erp
from utils.excel_template import generer_modele_excel_eleves, slugify_school_name


def _norm_col(name: str) -> str:
    txt = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    return txt.strip().lower().replace(" ", "_").replace("-", "_")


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



PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHARTES_ECOLES: dict[int, dict[str, str]] = {}


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _distance_couleur(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return sum((a - b) ** 2 for a, b in zip(c1, c2)) ** 0.5


def _trouver_logo_ecole(logo_db: str | None, school_name: str | None, school_id: int) -> Path | None:
    slug = slugify_school_name(school_name, school_id)
    candidats: list[Path] = []
    if logo_db:
        p_db = Path(str(logo_db).strip())
        candidats.extend([
            p_db if p_db.is_absolute() else PROJECT_ROOT / p_db,
            PROJECT_ROOT / "logos" / p_db.name,
            PROJECT_ROOT / "assets" / p_db.name,
            PROJECT_ROOT / p_db.name,
        ])
    for ext in ("png", "jpg", "jpeg", "webp"):
        candidats.extend([
            PROJECT_ROOT / f"logo_{slug}.{ext}",
            PROJECT_ROOT / "logos" / f"{slug}.{ext}",
            PROJECT_ROOT / "assets" / f"logo_{slug}.{ext}",
            PROJECT_ROOT / f"logo.{ext}",
        ])
    return next((c for c in candidats if c.exists() and c.is_file()), None)


@st.cache_data(show_spinner=False)
def _extraire_couleurs_logo_cache(logo_path_str: str, mtime: float) -> tuple[str | None, str | None]:
    _ = mtime
    logo_path = Path(logo_path_str)
    if not logo_path.exists() or not logo_path.is_file():
        return None, None
    try:
        with Image.open(logo_path) as img:
            rgba = img.convert("RGBA").resize((128, 128))
            candidats = [
                (r, g, b)
                for r, g, b, a in rgba.getdata()
                if a >= 128 and not (max(r, g, b) < 35 or (min(r, g, b) > 225 and max(r, g, b) - min(r, g, b) < 20))
            ]
            if not candidats:
                return None, None
            palette_img = Image.new("RGB", (len(candidats), 1))
            palette_img.putdata(candidats)
            quant = palette_img.quantize(colors=6, method=Image.Quantize.MEDIANCUT).convert("RGB")
            counts: dict[tuple[int, int, int], int] = {}
            for px in quant.getdata():
                counts[px] = counts.get(px, 0) + 1
            ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
            primaire_rgb = ranked[0][0]
            secondaire_rgb = next((px for px, _ in ranked[1:] if _distance_couleur(primaire_rgb, px) >= 75), None)
            return _rgb_to_hex(primaire_rgb), (_rgb_to_hex(secondaire_rgb) if secondaire_rgb else None)
    except Exception:
        return None, None


def _recuperer_charte_ecole(school_id: int, school_name: str | None) -> dict[str, str | None]:
    primaire = st.session_state.get("couleur_primaire") or st.session_state.get("school_primary_color")
    secondaire = st.session_state.get("couleur_secondaire") or st.session_state.get("school_secondary_color")
    devise = st.session_state.get("devise_ecole") or st.session_state.get("school_motto")
    nom_ecole = school_name
    logo_db = None
    db = SessionLocal()
    try:
        ecole = db.query(School).filter(School.id == school_id).first()
        if ecole:
            nom_ecole = nom_ecole or ecole.nom
            logo_db = getattr(ecole, "logo", None)
            if not devise and getattr(ecole, "devise", None):
                devise_raw = str(ecole.devise)
                if "Ã" not in devise_raw and "\ufffd" not in devise_raw:
                    devise = devise_raw
    finally:
        db.close()
    if not primaire or not secondaire:
        logo_path = _trouver_logo_ecole(logo_db, nom_ecole, school_id)
        if logo_path is not None:
            lp, ls = _extraire_couleurs_logo_cache(str(logo_path.resolve()), logo_path.stat().st_mtime)
            primaire = primaire or lp
            secondaire = secondaire or ls
    charte_fixe = CHARTES_ECOLES.get(school_id, {})
    return {
        "nom": nom_ecole,
        "devise": devise,
        "primaire": primaire or charte_fixe.get("primaire"),
        "secondaire": secondaire or charte_fixe.get("secondaire"),
    }


def afficher_import_masse():
    # --- Injection CSS ---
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

                        # ANTI-DOUBLON strict par établissement
                        existe = db.query(Eleve).filter(
                            Eleve.school_id == school_id,
                            Eleve.matricule == matricule
                        ).first()
                        if existe:
                            doublons += 1
                            continue

                        # MAPPING DE CLASSE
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
                            if type_reduc_raw is not None and not pd.isna(type_reduc_raw) and str(type_reduc_raw).strip().lower() != "nan"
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
                        db.flush()  # Récupère nouvel_eleve.id avant commit
                        ajouts += 1

                        mode_raw = row_map.get("mode_reglement") or row_map.get("mode")
                        mode_reglement = (
                            str(mode_raw).strip()
                            if mode_raw is not None and not pd.isna(mode_raw) and str(mode_raw).strip().lower() != "nan"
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