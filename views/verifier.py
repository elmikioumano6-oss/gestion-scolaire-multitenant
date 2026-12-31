import hashlib
import hmac
import os
import unicodedata
from database.db_config import SessionLocal
from database.models import Classe, Eleve, Matiere, Note, School
import streamlit as st


def _parse_positive_int(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _normaliser_texte(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texte))
    sans_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sans_accent.lower().replace("-", " ").replace("_", " ").split())


def _get_label(obj):
    for attr in ("libelle", "nom", "name", "titre"):
        if hasattr(obj, attr) and getattr(obj, attr):
            return str(getattr(obj, attr)).strip()
    return f"ID {obj.id}"


def _get_secret():
    secret = os.environ.get("BULLETIN_HMAC_SECRET", "")
    if not secret and hasattr(st, "secrets"):
        secret = st.secrets.get("BULLETIN_HMAC_SECRET", "")
    return str(secret or "").strip()


def _calculer_notes_hash_depuis_db(db, school_id, classe_id, eleve_id, semestre):
    sid = _parse_positive_int(school_id)
    cid = _parse_positive_int(classe_id)
    eid = _parse_positive_int(eleve_id)
    if not (sid and cid and eid):
        return "", 0.0, 0.0, 0.0

    matieres_q = db.query(Matiere).filter(
        Matiere.classe_id == cid,
        Matiere.school_id == sid,
    )
    if hasattr(Matiere, "deleted_at"):
        matieres_q = matieres_q.filter(Matiere.deleted_at.is_(None))
    matieres = matieres_q.all()

    vues = set()
    matieres_filt = []
    for m in matieres:
        nom_norm = _normaliser_texte(_get_label(m))
        if nom_norm and nom_norm not in vues:
            vues.add(nom_norm)
            matieres_filt.append(m)
    matieres = sorted(matieres_filt, key=lambda m: _normaliser_texte(_get_label(m)))

    ids_m = {m.id for m in matieres}
    if not ids_m:
        return "", 0.0, 0.0, 0.0

    notes_q = db.query(Note).filter(
        Note.eleve_id == eid,
        Note.matiere_id.in_(ids_m),
        Note.valeur.isnot(None),
    )
    if hasattr(Note, "school_id"):
        notes_q = notes_q.filter(Note.school_id == sid)

    notes = [
        n for n in notes_q.all()
        if str(getattr(n, "semestre", "")) == str(semestre)
    ]

    matrice = {m.id: {"devoirs": [], "interrogations": []} for m in matieres}
    for n in notes:
        m_id = getattr(n, "matiere_id", None)
        if m_id not in matrice:
            continue
        val = float(getattr(n, "valeur", 0.0))
        type_eval = _normaliser_texte(getattr(n, "type_evaluation", "devoir"))
        if "interro" in type_eval:
            matrice[m_id]["interrogations"].append(val)
        else:
            matrice[m_id]["devoirs"].append(val)

    lignes_canon = []
    total_coef = 0.0
    total_pts_pond = 0.0

    for m in matieres:
        coef_num = float(getattr(m, "coefficient", 2) or 2)
        devs = matrice[m.id]["devoirs"]
        inters = matrice[m.id]["interrogations"]
        if devs or inters:
            val_dev = (sum(devs) / len(devs)) if devs else None
            val_inter = (sum(inters) / len(inters)) if inters else None
            if val_dev is not None and val_inter is not None:
                note_classe = (val_dev + val_inter) / 2.0
            elif val_dev is not None:
                note_classe = val_dev
            else:
                note_classe = val_inter
            lignes_canon.append(
                f"{_normaliser_texte(_get_label(m))}:{coef_num:g}:{note_classe:.2f}"
            )
            total_coef += coef_num
            total_pts_pond += note_classe * coef_num
        else:
            lignes_canon.append(f"{_normaliser_texte(_get_label(m))}:{coef_num:g}:")

    notes_hash = hashlib.sha256("|".join(lignes_canon).encode("utf-8")).hexdigest()[:16]
    moy_eleve = round(total_pts_pond / total_coef, 2) if total_coef > 0 else 0.0
    return notes_hash, moy_eleve, total_coef, total_pts_pond


def afficher_verification_bulletin():
    st.subheader("🛡️ Vérification de l'authenticité d'un bulletin")

    params = st.query_params
    sid = params.get("sid", "")
    ay = params.get("ay", "2026-2027")
    sem = params.get("sem", "S1")
    mat = str(params.get("mat", "") or "").strip()
    nh_recu = str(params.get("nh", "") or "").strip()
    sig_recu = str(params.get("sig", "") or "").strip()

    if not (sid and mat and nh_recu and sig_recu):
        st.info("Scannez le QR code présent sur un bulletin officiel pour vérifier son authenticité.")
        return

    secret = _get_secret()
    if not secret:
        st.error("Configuration incomplète : la clé secrète de vérification est absente.")
        return

    school_id = _parse_positive_int(sid)
    if not school_id:
        st.error("❌ Bulletin invalide : identifiant d'établissement incorrect.")
        return

    semestre_label = "Semestre 2" if str(sem).upper() == "S2" else "Semestre 1"

    db = SessionLocal()
    try:
        ecole = db.query(School).filter(School.id == school_id).first()
        eleve = (
            db.query(Eleve)
            .filter(Eleve.school_id == school_id, Eleve.matricule == mat)
            .first()
        )
        if not eleve:
            st.error("❌ Bulletin inconnu : élève introuvable dans la base.")
            return

        classe_q = db.query(Classe).filter(Classe.id == eleve.classe_id)
        if hasattr(Classe, "school_id"):
            classe_q = classe_q.filter(Classe.school_id == school_id)
        classe = classe_q.first()

        classe_nom = _get_label(classe) if classe else ""
        classe_norm = _normaliser_texte(classe_nom)

        nh_db, moy_db, total_coef, total_moyen_coef = _calculer_notes_hash_depuis_db(
            db, school_id, eleve.classe_id, eleve.id, semestre_label
        )

        if not nh_db or not hmac.compare_digest(nh_db, nh_recu):
            st.error("❌ Bulletin modifié ou non concordant : les notes en base ont changé depuis l'édition.")
            return

        rangs_candidats = ["1er", "1ere", "1ère"] + [f"{i} eme" for i in range(2, 120)]
        sig_valide = False
        for r_norm in rangs_candidats:
            payload = (
                f"{school_id}|{ay}|{sem}|{mat}|"
                f"{classe_norm}|{moy_db:.2f}|"
                f"{r_norm}|{total_coef:g}|{total_moyen_coef:.2f}|{nh_db}"
            )
            sig_attendu = hmac.new(
                secret.encode("utf-8"),
                payload.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()[:20]
            if hmac.compare_digest(sig_attendu, sig_recu):
                sig_valide = True
                break

        if not sig_valide:
            st.error("❌ Signature invalide : ce bulletin pourrait être falsifié.")
            return

        nom_ecole = (getattr(ecole, "nom", "") or "Établissement").upper()
        st.success("✅ Bulletin authentique : signature et empreinte des notes conformes.")
        st.write(f"**Établissement :** {nom_ecole}")
        st.write(f"**Élève :** {eleve.nom} {eleve.prenom} ({mat})")
        st.write(f"**Classe :** {classe_nom} — **Période :** {semestre_label} ({ay})")
        st.write(f"**Moyenne calculée en base :** {moy_db:.2f} / 20")
    finally:
        db.close()


run = afficher_verification_bulletin
main = afficher_verification_bulletin