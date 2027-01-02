import base64
from datetime import datetime
import hashlib
import io
import mimetypes
import os
import re
import unicodedata
import streamlit as st
import streamlit.components.v1 as components
from database.db_config import SessionLocal
from database.models import CahierTexte, Classe, Depense, Enseignant, Matiere, School, User
from database.audit import log_action_erp

MAPPING_MOIS = {
    "janvier": 1,
    "fevrier": 2,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
    "décembre": 12,
}

POSTES_ADMINISTRATIFS = [
    "proviseur",
    "directeur",
    "censeur",
    "surveillant",
    "comptable",
    "econome",
    "économe",
    "gardien",
    "secretaire",
    "secrétaire",
    "informaticien",
    "planton",
    "admin",
    "administrateur",
    "administration",
    "intendant",
    "bibliothecaire",
    "bibliothécaire",
]


def _get_image_base64(path):
    if path and os.path.exists(path):
        with open(path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode()
    return ""


def _couleur_hex_valide(valeur, defaut):
    if not valeur:
        return defaut
    s = str(valeur).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        return s.upper()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", s):
        return "#" + "".join(c * 2 for c in s[1:]).upper()
    return defaut


def _texte_contraste_sur_fond(hex_color, clair="#FFFFFF", sombre="#0F172A"):
    hex_clean = _couleur_hex_valide(hex_color, "#000080").lstrip("#")
    r, g, b = (int(hex_clean[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    return sombre if luminance > 0.36 else clair


def normaliser_texte(texte):
    if not texte:
        return ""
    s = str(texte).strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())


def _resoudre_logo_ecole_b64(ecole, school_id, nom_ecole="", code_ecole=""):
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
                if os.path.exists(s) and os.path.basename(s).lower() != "logo_actif_ecole.png":
                    mime = mimetypes.guess_type(s)[0] or "image/png"
                    b64 = _get_image_base64(s)
                    if b64:
                        return mime, b64

    candidats_directs = {
        1: ["Logo CSP-RAHMAT-FH.png"],
        2: ["Logo L'ETOILE DU SUCCES.png"],
        4: ["Logo CSP LE CHALLENGE.png"],
        15: ["logo_ACADEMIE-ROYALE.png"],
    }

    candidats = list(candidats_directs.get(school_id, []))
    if school_id is not None:
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidats.append(f"logo_{school_id}{ext}")

    tokens = [
        re.sub(r"[^a-z0-9]", "", normaliser_texte(v))
        for v in (code_ecole, nom_ecole)
        if v
    ]
    tokens = [t for t in tokens if len(t) > 2]

    try:
        fichiers = sorted(os.listdir("."))
    except OSError:
        fichiers = []

    for fichier in fichiers:
        bas = fichier.lower()
        if bas == "logo_actif_ecole.png" or not bas.endswith((".png", ".jpg", ".jpeg", ".webp")):
            continue
        norm_f = re.sub(r"[^a-z0-9]", "", normaliser_texte(fichier))
        if school_id != 1 and "rahmat" in norm_f:
            continue
        if any(t in norm_f for t in tokens):
            candidats.append(fichier)

    for chemin in candidats:
        if chemin and os.path.exists(chemin):
            mime = mimetypes.guess_type(chemin)[0] or "image/png"
            b64 = _get_image_base64(chemin)
            if b64:
                return mime, b64

    return "image/png", ""


def _extraire_palette_depuis_b64(logo_b64, defaut_primaire="#800020", defaut_secondaire="#000080"):
    if not logo_b64:
        return defaut_primaire, defaut_secondaire
    try:
        from PIL import Image
    except ImportError:
        return defaut_primaire, defaut_secondaire

    try:
        raw = base64.b64decode(logo_b64, validate=False)
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        img.thumbnail((96, 96))

        compteur = {}
        for r, g, b, a in img.getdata():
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
            cand = "#{:02X}{:02X}{:02X}".format(r, g, b)
            dist = (
                abs(r - palette[0][0][0])
                + abs(g - palette[0][0][1])
                + abs(b - palette[0][0][2])
            )
            if dist >= 75:
                secondaire = cand
                break

        return _couleur_hex_valide(primaire, defaut_primaire), _couleur_hex_valide(
            secondaire, defaut_secondaire
        )
    except Exception:
        return defaut_primaire, defaut_secondaire


def _devise_ecole(charte):
    ec=charte.get("ecole")
    for k in ("devise","motto","slogan"):
        v=getattr(ec,k,None) if ec is not None else None
        if isinstance(v,str) and v.strip(): return v.strip()
    return "EXCELLENCE-PERSEVERANCE-REUSSITE"

def _resoudre_charte_paie(db, school_id):
    ecole = (
        db.query(School).filter(School.id == school_id).first()
        if school_id
        else db.query(School).order_by(School.id).first()
    )
    resolved_id = ecole.id if ecole else (school_id or 1)
    nom_ecole = (getattr(ecole, "nom", None) or "COMPLEXE SCOLAIRE PRIVE RAHMAT-FH").upper()
    code_ecole = getattr(ecole, "code", "") or ""
    adresse_ecole = (
        getattr(ecole, "adresse", None) or "QUARTIER AEROPORT NIAMEY-NIGER"
    ).upper()

    logo_mime, logo_b64 = _resoudre_logo_ecole_b64(ecole, resolved_id, nom_ecole, code_ecole)
    sig_logo = hashlib.md5(logo_b64.encode("utf-8")).hexdigest()[:12] if logo_b64 else "none"
    maj_db = str(getattr(ecole, "updated_at", "") or "") if ecole else ""
    col_db_p = str(
        getattr(ecole, "couleur_primaire", None)
        or getattr(ecole, "primary_color", None)
        or ""
    )
    col_db_s = str(
        getattr(ecole, "couleur_secondaire", None)
        or getattr(ecole, "secondary_color", None)
        or ""
    )

    cache_palette = st.session_state.setdefault("_palette_logos_ecole", {})
    cache_key = f"{resolved_id}:{sig_logo}:{maj_db}:{col_db_p}:{col_db_s}"
    if cache_key not in cache_palette:
        cache_palette[cache_key] = _extraire_palette_depuis_b64(logo_b64)
    auto_primaire, auto_secondaire = cache_palette[cache_key]

    couleur_primaire = _couleur_hex_valide(col_db_p, auto_primaire)
    couleur_secondaire = _couleur_hex_valide(col_db_s, auto_secondaire)
    texte_primaire = _texte_contraste_sur_fond(couleur_primaire)
    texte_secondaire = _texte_contraste_sur_fond(couleur_secondaire)

    logo_img_tag = (
        f'<img src="data:{logo_mime};base64,{logo_b64}" style="max-height:44px;max-width:44px;object-fit:contain;" />'
        if logo_b64
        else ""
    )

    return {
        "ecole": ecole,
        "nom_ecole": nom_ecole,
        "adresse_ecole": adresse_ecole,
        "logo_img_tag": logo_img_tag,
        "primaire": couleur_primaire,
        "secondaire": couleur_secondaire,
        "texte_primaire": texte_primaire,
        "texte_secondaire": texte_secondaire,
    }


def est_role_administratif(role_ou_poste):
    norm = normaliser_texte(role_ou_poste)
    if not norm:
        return False
    if "enseignant" in norm or "professeur" in norm or "vacataire" in norm:
        return False
    return any(
        re.search(rf"(?<!\w){re.escape(normaliser_texte(p))}(?!\w)", norm)
        for p in POSTES_ADMINISTRATIFS
    )


def collecter_identites_administratives(db, school_id, tous_enseignants):
    """Retourne un ensemble de noms/identifiants normalisés correspondant au personnel administratif."""
    identites_admin = set()

    users_query = db.query(User)
    if school_id:
        users_query = users_query.filter(User.school_id == school_id)

    for u in users_query.all():
        role_val = getattr(u, "role", "") or ""
        poste_val = getattr(u, "poste", "") or getattr(u, "fonction", "") or ""
        if est_role_administratif(role_val) or est_role_administratif(poste_val):
            for champ in ("username", "nom_complet", "nom", "prenom", "email"):
                val = normaliser_texte(getattr(u, champ, "") or "")
                if val:
                    identites_admin.add(val)
            nom_u = normaliser_texte(getattr(u, "nom", "") or "")
            prenom_u = normaliser_texte(getattr(u, "prenom", "") or "")
            if nom_u and prenom_u:
                identites_admin.add(f"{nom_u} {prenom_u}")
                identites_admin.add(f"{prenom_u} {nom_u}")

    for ens in tous_enseignants:
        for attr in ("role", "poste", "fonction", "statut", "type_personnel"):
            val_attr = getattr(ens, attr, "") or ""
            if est_role_administratif(val_attr):
                nom_e = normaliser_texte(getattr(ens, "nom", "") or "")
                prenom_e = normaliser_texte(getattr(ens, "prenom", "") or "")
                if nom_e:
                    identites_admin.add(nom_e)
                if nom_e and prenom_e:
                    identites_admin.add(f"{nom_e} {prenom_e}")
                    identites_admin.add(f"{prenom_e} {nom_e}")
                break

    return identites_admin


def est_enseignant_administratif(ens, identites_admin):
    if not ens:
        return False
    for attr in ("role", "poste", "fonction", "statut", "type_personnel"):
        if est_role_administratif(getattr(ens, attr, "") or ""):
            return True

    nom_e = normaliser_texte(getattr(ens, "nom", "") or "")
    prenom_e = normaliser_texte(getattr(ens, "prenom", "") or "")
    candidats = set()
    if nom_e:
        candidats.add(nom_e)
    if nom_e and prenom_e:
        candidats.add(f"{nom_e} {prenom_e}")
        candidats.add(f"{prenom_e} {nom_e}")

    for cand in candidats:
        if cand and len(cand) > 2 and cand in identites_admin:
            return True
    return False


def format_fcfa(montant):
    return f"{int(round(montant)):,}".replace(",", " ")


def format_taux(montant):
    return str(int(round(montant)))


def parse_date_securisee(date_c):
    if not date_c:
        return None
    if isinstance(date_c, datetime):
        return date_c
    if hasattr(date_c, "year") and hasattr(date_c, "month"):
        try:
            return datetime(date_c.year, date_c.month, getattr(date_c, "day", 1))
        except Exception:
            pass
    if not isinstance(date_c, str):
        try:
            return datetime.combine(date_c, datetime.min.time())
        except Exception:
            return None
    date_str = str(date_c).strip()
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            pass
    return None


def extraire_periode_mois(mois_label):
    if not mois_label:
        now = datetime.now()
        return now.month, now.year
    parties = str(mois_label).strip().split()
    nom_mois = parties[0].lower() if len(parties) > 0 else "novembre"
    try:
        annee_mois = int(parties[1]) if len(parties) > 1 else datetime.now().year
    except ValueError:
        annee_mois = datetime.now().year
    num_mois = MAPPING_MOIS.get(nom_mois, datetime.now().month)
    return num_mois, annee_mois


def extraire_mois_libelle_depense(libelle_dep):
    if not libelle_dep:
        return None
    match = re.search(
        r"\(\s*mois\s*:\s*([a-zàâäéèêëîïôöùûüç]+)\s*\)",
        str(libelle_dep).lower(),
    )
    if match:
        mot_mois = match.group(1).strip()
        return MAPPING_MOIS.get(mot_mois)
    return None


def depense_correspond_periode(dep, num_mois, annee_mois):
    libelle_val = getattr(dep, "libelle", "") or ""
    motif_val = getattr(dep, "motif", "") or ""
    libelle_dep = str(libelle_val or motif_val)

    mois_explicite = extraire_mois_libelle_depense(libelle_dep)
    if mois_explicite is not None and mois_explicite != num_mois:
        return False

    for attr in ("date_depense", "date_paiement", "date_operation", "date", "created_at"):
        val_date = getattr(dep, attr, None)
        parsed = parse_date_securisee(val_date)
        if parsed is not None:
            if mois_explicite is not None:
                return mois_explicite == num_mois
            return parsed.month == num_mois and parsed.year == annee_mois

    if mois_explicite is not None:
        return mois_explicite == num_mois

    mois_attr = getattr(dep, "mois", None)
    if mois_attr is not None:
        try:
            if isinstance(mois_attr, int):
                return mois_attr == num_mois
            m_clean = str(mois_attr).strip().lower()
            if m_clean.isdigit():
                return int(m_clean) == num_mois
            for nom, num in MAPPING_MOIS.items():
                if nom in m_clean:
                    return num == num_mois
        except Exception:
            pass

    return False


def enseignant_correspond_depense(ens, libelle_dep, beneficiaire_dep):
    nom_raw = getattr(ens, "nom", "") or ""
    prenom_raw = getattr(ens, "prenom", "") or ""
    nom_p = " ".join(str(nom_raw).strip().lower().split())
    prenom_p = " ".join(str(prenom_raw).strip().lower().split())
    nom_complet_1 = f"{nom_p} {prenom_p}".strip()
    nom_complet_2 = f"{prenom_p} {nom_p}".strip()

    texte_cible = f"{libelle_dep} {beneficiaire_dep}".lower()

    for candidat in (nom_complet_1, nom_complet_2):
        if candidat and len(candidat) > 2 and re.search(
            rf"(?<!\w){re.escape(candidat)}(?!\w)", texte_cible
        ):
            return True

    if nom_p and prenom_p:
        has_nom = bool(re.search(rf"(?<!\w){re.escape(nom_p)}(?!\w)", texte_cible))
        has_prenom = bool(re.search(rf"(?<!\w){re.escape(prenom_p)}(?!\w)", texte_cible))
        if has_nom and has_prenom:
            return True
        return False

    if nom_p and len(nom_p) > 2:
        return bool(re.search(rf"(?<!\w){re.escape(nom_p)}(?!\w)", texte_cible))

    return False


def is_cours_lycee(classe_entry, mots_lycee_kw):
    if not classe_entry:
        return False
    c_cyc = getattr(classe_entry, "cycle", "") or ""
    c_lib = getattr(classe_entry, "libelle", "") or ""
    cycle_str = f"{c_cyc} {c_lib}".lower()
    cycle_db = str(c_cyc).lower()
    cond_kw = any(kw in cycle_str for kw in mots_lycee_kw)
    cond_tag = any(
        k in cycle_str
        for k in ["tle", "2de", "2nd", "seconde", "1ere", "1ère", "premiere", "terminale"]
    )
    cond_db = cycle_db in ["lycee", "lycée"]
    return cond_kw or cond_tag or cond_db


def afficher_etat_paie_administration(mois, date_paie):
    school_id = st.session_state.get("school_id")
    num_mois, annee_mois = extraire_periode_mois(mois)
    db = SessionLocal()
    try:
        charte = _resoudre_charte_paie(db, school_id)
        nom_ecole = charte["nom_ecole"]
        adresse_ecole = charte["adresse_ecole"]
        logo_img_tag = charte["logo_img_tag"]
        couleur_primaire = charte["primaire"]
        couleur_secondaire = charte["secondaire"]
        texte_primaire = charte["texte_primaire"]
        texte_secondaire = charte["texte_secondaire"]

        utilisateurs_query = db.query(User)
        if school_id:
            utilisateurs_query = utilisateurs_query.filter(User.school_id == school_id)
        tous_utilisateurs = utilisateurs_query.all()

        personnels = []
        for u in tous_utilisateurs:
            role_lower = str(getattr(u, "role", "") or "").lower()
            if (
                any(p in role_lower for p in [normaliser_texte(x) for x in POSTES_ADMINISTRATIFS])
                and "enseignant" not in role_lower
                and "professeur" not in role_lower
            ):
                personnels.append(u)

        depenses_query = (
            db.query(Depense).filter(Depense.school_id == school_id)
            if school_id
            else db.query(Depense)
        )
        depenses_periode = [
            dep
            for dep in depenses_query.all()
            if depense_correspond_periode(dep, num_mois, annee_mois)
        ]

        lignes_html = ""
        total_net_global = 0
        if not personnels:
            lignes_html = (
                '<tr><td colspan="8" style="text-align: center; color: gray;">'
                "Aucun personnel administratif enregistré.</td></tr>"
            )
        else:
            for i, p in enumerate(personnels, 1):
                salaire_base = float(getattr(p, "salaire_base", 0.0) or 0.0)
                primes = float(getattr(p, "primes_fixes", 0.0) or 0.0)
                nom_complet = str(getattr(p, "username", f"Agent {i}") or f"Agent {i}").strip()
                acompte_depenses = 0.0
                for dep in depenses_periode:
                    lib_raw = getattr(dep, "libelle", "") or ""
                    mot_raw = getattr(dep, "motif", "") or ""
                    libelle_dep = str(lib_raw or mot_raw).lower()
                    beneficiaire_dep = str(getattr(dep, "beneficiaire", "") or "").lower()
                    if any(k in libelle_dep for k in ["acompte", "avance", "paie"]):
                        if nom_complet.lower() and re.search(
                            rf"(?<!\w){re.escape(nom_complet.lower())}(?!\w)",
                            f"{libelle_dep} {beneficiaire_dep}",
                        ):
                            acompte_depenses += float(getattr(dep, "montant", 0.0) or 0.0)
                acompte = float(getattr(p, "acompte", 0.0) or 0.0) + acompte_depenses
                poste = getattr(p, "role", "Administratif")
                net_a_payer = max(0.0, salaire_base + primes - acompte)
                total_net_global += net_a_payer
                lignes_html += (
                    "<tr><td style='text-align: center;'>" + str(i) + "</td>"
                    + "<td><b>" + str(nom_complet) + "</b></td>"
                    + "<td>" + str(poste).capitalize() + "</td>"
                    + "<td style='text-align: right;'>" + format_fcfa(salaire_base) + "</td>"
                    + "<td style='text-align: right;'>" + format_fcfa(primes) + "</td>"
                    + "<td style='text-align: right;'>" + format_fcfa(acompte) + "</td>"
                    + "<td style='text-align: right; background-color: #f8fafc;'><b>" + format_fcfa(net_a_payer) + "</b></td>"
                    + "<td></td></tr>"
                )
        html_content = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            + "<style>@page { size: A4 landscape; margin: 10mm; } body { font-family: Arial, sans-serif; color: #0F172A; } "
            + "table { width: 100%; border-collapse: collapse; font-size: 0.75rem; margin-top: 10px; } "
            + f"th, td {{ border: 1px solid {couleur_secondaire}; padding: 6px 8px; }} "
            + f"th {{ background-color: {couleur_primaire}; color: {texte_primaire}; text-align: center; }}</style></head><body>"
            + "<div style='text-align:center; margin-bottom:15px;'>"
            + f"<button onclick='window.print()' style='background:{couleur_secondaire}; color:{texte_secondaire}; padding:10px 24px; font-weight:bold; border:none; border-radius:6px; cursor:pointer;'>Imprimer</button></div>"
            + f"<div style='width:100%;max-width:100%;box-sizing:border-box; margin:0 auto; background:#FFF; padding:12mm; border:1.5px solid {couleur_secondaire};'>"
            + "<table><tr><td style='border:none; display:flex; align-items:center; gap:10px; font-weight:bold;'>" + logo_img_tag + "<span>" + nom_ecole + "<br>" + adresse_ecole + "</span></td>"
            + "<td style='border:none; text-align:right;'><b>ETAT DE PAIE - ADMINISTRATIF</b><br>Mois : <b>" + str(mois) + "</b><br>Date : <b>" + date_paie.strftime("%d/%m/%Y") + "</b></td></tr></table>"
            + "<table><thead><tr><th>N°</th><th>Nom & Prénom</th><th>Poste</th><th>Salaire de Base</th><th>Primes</th><th>Acomptes</th><th>Net à Payer</th><th>Signature</th></tr></thead>"
            + "<tbody>" + lignes_html + "</tbody>"
            + f"<tfoot><tr style='background:{couleur_secondaire}; color:{texte_secondaire}; font-weight:bold;'><td colspan='6' style='text-align:right;'>TOTAL GENERAL :</td>"
            + "<td style='text-align:right;'>" + format_fcfa(total_net_global) + " FCFA</td><td></td></tr></tfoot></table></div></body></html>"
        )
        components.html(html_content, height=620, scrolling=False)
    except Exception as e:
        st.error(f"Erreur technique (Administration) : {e}")
    finally:
        db.close()


def _filtrer_matieres_cycle(items, cycle_nom):
    if not items:
        return []
    marqueurs_lycee = ('tle', 'terminale', '1ere', '1ère', 'premiere', 'première', '2nde', 'seconde')
    marqueurs_college = ('6eme', '6ème', '5eme', '5ème', '4eme', '4ème', '3eme', '3ème')
    raw = items if isinstance(items, (list, tuple, set)) else str(items).replace(',', '|').split('|')
    out = []
    for part in raw:
        txt = str(part).strip()
        if not txt:
            continue
        low = txt.lower()
        if cycle_nom == 'Collège' and any(m in low for m in marqueurs_lycee):
            continue
        if cycle_nom == 'Lycée' and any(m in low for m in marqueurs_college):
            continue
        out.append(txt)
    return out

def afficher_etat_paie_vacataires(mois, date_paie, cycle_filtre="Tous les cycles"):
    school_id = st.session_state.get("school_id")
    db = SessionLocal()
    try:
        charte = _resoudre_charte_paie(db, school_id)
        nom_ecole = charte["nom_ecole"]
        adresse_ecole = charte["adresse_ecole"]
        logo_img_tag = charte["logo_img_tag"]
        couleur_primaire = charte["primaire"]
        couleur_secondaire = charte["secondaire"]
        texte_primaire = charte["texte_primaire"]
        texte_secondaire = charte["texte_secondaire"]

        enseignants_query = db.query(Enseignant)
        if school_id:
            enseignants_query = enseignants_query.filter(Enseignant.school_id == school_id)
        tous_enseignants_bruts = enseignants_query.all()
        if not tous_enseignants_bruts:
            st.warning("Aucun enseignant enregistré.")
            return

        identites_admin = collecter_identites_administratives(db, school_id, tous_enseignants_bruts)
        tous_enseignants = [
            ens for ens in tous_enseignants_bruts if not est_enseignant_administratif(ens, identites_admin)
        ]
        if not tous_enseignants:
            st.info("Aucun enseignant vacataire (hors personnel administratif) enregistré.")
            return

        dict_enseignants = {e.id: e for e in tous_enseignants}
        classes_db = (
            db.query(Classe).filter(Classe.school_id == school_id).all()
            if school_id
            else db.query(Classe).all()
        )
        dict_classes_id = {c.id: c for c in classes_db}
        matieres_db = (
            db.query(Matiere).filter(Matiere.school_id == school_id).all()
            if school_id
            else db.query(Matiere).all()
        )
        dict_matieres_id = {m.id: m for m in matieres_db}

        num_mois, annee_mois = extraire_periode_mois(mois)

        cahier_query = db.query(CahierTexte)
        if school_id:
            cahier_query = cahier_query.filter(CahierTexte.school_id == school_id)
        cahier_entries = cahier_query.all()

        heures_par_cycle = {ens.id: {"Collège": 0.0, "Lycée": 0.0} for ens in tous_enseignants}
        matieres_par_cycle = {ens.id: {"Collège": set(), "Lycée": set()} for ens in tous_enseignants}
        cycles_detectes = {ens.id: set() for ens in tous_enseignants}

        mots_lycee_kw = [
            "lycée",
            "lycee",
            "2de",
            "2nd",
            "seconde",
            "1ere",
            "1ère",
            "premiere",
            "terminale",
            "tle",
        ]
        mots_college_kw = [
            "collège",
            "college",
            "6eme",
            "6ème",
            "5eme",
            "5ème",
            "4eme",
            "4ème",
            "3eme",
            "3ème",
            "6è",
            "5è",
            "4è",
            "3è",
        ]

        for entry in cahier_entries:
            try:
                date_c = parse_date_securisee(getattr(entry, "date_cours", None))
                if not date_c or date_c.month != num_mois or date_c.year != annee_mois:
                    continue
                classe_entry = dict_classes_id.get(getattr(entry, "classe_id", None))
                matched_ens_id = getattr(entry, "enseignant_id", None)
                nom_mat_entry = ""
                if getattr(entry, "matiere_id", None):
                    mat_obj = dict_matieres_id.get(entry.matiere_id)
                    if mat_obj:
                        nom_mat_entry = (
                            getattr(mat_obj, "libelle", "") or getattr(mat_obj, "nom", "") or ""
                        )
                if not matched_ens_id and classe_entry and getattr(entry, "matiere_id", None):
                    matiere_obj_db = dict_matieres_id.get(entry.matiere_id)
                    nom_mat_db = (
                        str(
                            getattr(matiere_obj_db, "libelle", "")
                            or getattr(matiere_obj_db, "nom", "")
                            or ""
                        ).lower()
                        if matiere_obj_db
                        else ""
                    )
                    for ens in tous_enseignants:
                        mat_attr = str(
                            getattr(ens, "matieres_attribuees", "")
                            or getattr(ens, "matieres", "")
                            or ""
                        ).lower()
                        cls_attr = str(
                            getattr(ens, "classes_attribuees", "")
                            or getattr(ens, "classes", "")
                            or ""
                        ).lower()
                        if (classe_entry.libelle.lower() in cls_attr) and (
                            nom_mat_db and nom_mat_db in mat_attr
                        ):
                            matched_ens_id = ens.id
                            break
                if not matched_ens_id:
                    aut_s = getattr(entry, "auteur_saisie", "") or ""
                    con_s = getattr(entry, "contenu", "") or ""
                    tit_s = getattr(entry, "titre", "") or ""
                    texte_entree = f"{aut_s} {con_s} {tit_s}".lower()
                    for ens in tous_enseignants:
                        nom = str(getattr(ens, "nom", "") or "").strip().lower()
                        prenom = str(getattr(ens, "prenom", "") or "").strip().lower()
                        if (nom and nom in texte_entree) or (prenom and prenom in texte_entree):
                            matched_ens_id = ens.id
                            break
                if not matched_ens_id or matched_ens_id not in dict_enseignants:
                    continue
                is_lycee_cours = is_cours_lycee(classe_entry, mots_lycee_kw)
                cycle_nom = "Lycée" if is_lycee_cours else "Collège"
                duree_str = str(getattr(entry, "duree_seance", "1") or "1")
                chiffres = "".join([c for c in duree_str if c.isdigit() or c == "."])
                try:
                    duree_val = float(chiffres) if chiffres else 1.0
                except ValueError:
                    duree_val = 1.0
                if matched_ens_id not in heures_par_cycle:
                    heures_par_cycle[matched_ens_id] = {"Collège": 0.0, "Lycée": 0.0}
                heures_par_cycle[matched_ens_id][cycle_nom] += duree_val
                cycles_detectes[matched_ens_id].add(cycle_nom)
                if nom_mat_entry:
                    matieres_par_cycle[matched_ens_id][cycle_nom].add(nom_mat_entry)
            except Exception:
                continue

        for ens in tous_enseignants:
            try:
                cls_a = getattr(ens, "classes_attribuees", "") or ""
                cls_b = getattr(ens, "classes", "") or ""
                mat_a = getattr(ens, "matieres_attribuees", "") or ""
                txt_prof = f"{cls_a} {cls_b} {mat_a}".lower()
                is_lycee = any(kw in txt_prof for kw in mots_lycee_kw) or any(
                    k in txt_prof
                    for k in [
                        "tle",
                        "2de",
                        "2nd",
                        "seconde",
                        "1ere",
                        "1ère",
                        "1re",
                        "premiere",
                        "terminale",
                    ]
                )
                is_college = any(kw in txt_prof for kw in mots_college_kw) or any(
                    k in txt_prof
                    for k in [
                        "6eme",
                        "6ème",
                        "6è",
                        "5eme",
                        "5ème",
                        "5è",
                        "4eme",
                        "4ème",
                        "4è",
                        "3eme",
                        "3ème",
                        "3è",
                    ]
                )
                mat_base = (
                    getattr(ens, "matieres_attribuees", "")
                    or getattr(ens, "matieres", "")
                    or ""
                )
                if is_lycee:
                    cycles_detectes[ens.id].add("Lycée")
                    if mat_base and not matieres_par_cycle[ens.id]["Lycée"]:
                        matieres_par_cycle[ens.id]["Lycée"].add(mat_base)
                if is_college:
                    cycles_detectes[ens.id].add("Collège")
                    if mat_base and not matieres_par_cycle[ens.id]["Collège"]:
                        matieres_par_cycle[ens.id]["Collège"].add(mat_base)
            except Exception:
                pass

        for ens_id, cycles_dict in heures_par_cycle.items():
            if cycles_dict["Lycée"] > 0:
                cycles_detectes[ens_id].add("Lycée")
            if cycles_dict["Collège"] > 0:
                cycles_detectes[ens_id].add("Collège")

        acomptes_depenses_dict = {}
        depenses_query = (
            db.query(Depense).filter(Depense.school_id == school_id)
            if school_id
            else db.query(Depense)
        )
        depenses_list = depenses_query.all() if depenses_query else []

        for dep in depenses_list:
            if not depense_correspond_periode(dep, num_mois, annee_mois):
                continue
            lib_d = getattr(dep, "libelle", "") or ""
            mot_d = getattr(dep, "motif", "") or ""
            libelle_dep = str(lib_d or mot_d).lower()
            beneficiaire_dep = str(getattr(dep, "beneficiaire", "") or "").lower()
            if any(k in libelle_dep for k in ["acompte", "avance", "paie"]):
                montant_dep = float(getattr(dep, "montant", 0.0) or 0.0)
                for ens in tous_enseignants:
                    if enseignant_correspond_depense(ens, libelle_dep, beneficiaire_dep):
                        acomptes_depenses_dict[ens.id] = (
                            acomptes_depenses_dict.get(ens.id, 0.0) + montant_dep
                        )

        lignes_paie_data = []
        enseignants_acompte_appliques = set()
        enseignants_retenue_appliques = set()

        for ens_id, cycles_dict in heures_par_cycle.items():
            ens = dict_enseignants.get(ens_id)
            if not ens:
                continue
            nom_ens = (
                f"{getattr(ens, 'nom', '')} {getattr(ens, 'prenom', '')}".strip() or "Enseignant"
            )
            retenue = float(getattr(ens, "retenue", 0.0) or 0.0)

            acompte_base_val = float(getattr(ens, "acompte", 0.0) or 0.0)
            date_ac_ens = parse_date_securisee(
                getattr(ens, "date_acompte", None) or getattr(ens, "updated_at", None)
            )
            if acompte_base_val > 0 and date_ac_ens is not None:
                if date_ac_ens.month != num_mois or date_ac_ens.year != annee_mois:
                    acompte_base_val = 0.0

            acompte_total = acompte_base_val + acomptes_depenses_dict.get(ens.id, 0.0)
            cycles_valides = cycles_detectes.get(ens_id, set())
            if not cycles_valides:
                cycles_valides = {"Collège"}

            for cycle_nom in ["Collège", "Lycée"]:
                heures = cycles_dict[cycle_nom]
                if cycle_nom not in cycles_valides and heures == 0:
                    continue
                mats_cycle = list(matieres_par_cycle.get(ens_id, {}).get(cycle_nom, set()))
                if not mats_cycle:
                    mat_attr = (
                        getattr(ens, "matieres_attribuees", None)
                        or getattr(ens, "matieres", None)
                        or ""
                    )
                    if mat_attr:
                        mats_cycle = [m.strip() for m in str(mat_attr).split(",")]
                mats_filtres = _filtrer_matieres_cycle(mats_cycle, cycle_nom)
            matiere_str = ", ".join(mats_filtres) if mats_filtres else f"Aucune matière ({cycle_nom})"
        taux_horaire = 2000.0 if cycle_nom == "Lycée" else 1500.0
        brut = heures * taux_horaire

        appliquer_acompte = False
        if acompte_total > 0 and ens_id not in enseignants_acompte_appliques:
            appliquer_acompte = True
            enseignants_acompte_appliques.add(ens_id)

        appliquer_retenue = False
        if retenue > 0 and ens_id not in enseignants_retenue_appliques:
            appliquer_retenue = True
            enseignants_retenue_appliques.add(ens_id)

        acompte_ligne = acompte_total if appliquer_acompte else 0.0
        retenue_ligne = retenue if appliquer_retenue else 0.0
        net_a_payer = max(0.0, brut - retenue_ligne - acompte_ligne)

        lignes_paie_data.append(
                    {
                        "cycle_ligne": cycle_nom,
                        "nom": f"{nom_ens} ({cycle_nom})",
                        "matiere": f"{matiere_str} - {cycle_nom}",
                        "heures": heures,
                        "taux": taux_horaire,
                        "brut": brut,
                        "retenue": retenue_ligne,
                        "acompte": acompte_ligne,
                        "net": net_a_payer,
                    }
                )

        lignes_filtrees = []
        for row in lignes_paie_data:
            if cycle_filtre == "Lycée Uniquement" and row["cycle_ligne"] != "Lycée":
                continue
            if cycle_filtre == "Collège Uniquement" and row["cycle_ligne"] != "Collège":
                continue
            lignes_filtrees.append(row)

        st.markdown(f"### Gestion des Heures & Paie - Vacataires ({cycle_filtre} - {mois})")
        if not lignes_filtrees:
            st.info(f"Aucun enseignant trouvé pour le filtre : **{cycle_filtre}**.")
            return

        lignes_html = ""
        total_heures_global = 0
        total_net_global = 0
        for i, row in enumerate(lignes_filtrees, 1):
            total_heures_global += row["heures"]
            total_net_global += row["net"]
            lignes_html += (
                "<tr><td style='text-align: center;'>" + str(i) + "</td>"
                + "<td><b>" + str(row["nom"]) + "</b></td>"
                + "<td>" + str(row["matiere"]) + "</td>"
                + "<td style='text-align: center;'>" + f"{row['heures']:g} h" + "</td>"
                + "<td style='text-align: right;'>" + format_taux(row["taux"]) + "</td>"
                + "<td style='text-align: right;'>" + format_fcfa(row["brut"]) + "</td>"
                + "<td style='text-align: right;'>" + format_fcfa(row["retenue"]) + "</td>"
                + "<td style='text-align: right;'>" + format_fcfa(row["acompte"]) + "</td>"
                + "<td style='text-align: right; background-color: #f8fafc;'><b>" + format_fcfa(row["net"]) + "</b></td>"
                + "<td></td></tr>"
            )

        cycle_upper_str = cycle_filtre.upper()
        titre_bouton_imprimer = f"Imprimer l'État Officiel de Paie - Vacataires ({cycle_filtre})"
        html_content = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            + "<style>@page { size: A4 landscape; margin: 10mm; } body { font-family: Arial, sans-serif; color: #0F172A; } "
            + "table { width: 100%; border-collapse: collapse; font-size: 0.75rem; margin-top: 10px; } "
            + f"th, td {{ border: 1px solid {couleur_secondaire}; padding: 6px 8px; }} "
            + f"th {{ background-color: {couleur_primaire}; color: {texte_primaire}; text-align: center; }}</style></head><body>"
            + "<div style='text-align:center; margin-bottom:15px;'>"
            + f"<button onclick='window.print()' style='background:{couleur_secondaire}; color:{texte_secondaire}; padding:10px 24px; font-weight:bold; border:none; border-radius:6px; cursor:pointer;'>" + titre_bouton_imprimer + "</button></div>"
            + f"<div style='width:100%;max-width:100%;box-sizing:border-box; margin:0 auto; background:#FFF; padding:12mm; border:1.5px solid {couleur_secondaire};'>"
            + "<table><tr><td style='border:none; display:flex; align-items:center; gap:10px; font-weight:bold;'>" + logo_img_tag + "<span>" + nom_ecole + "<br>" + adresse_ecole + "</span></td>"
            + "<td style='border:none; text-align:right;'><b>ÉTAT RÉCAPITULATIF DE PAIE - VACATAIRES (" + cycle_upper_str + ")</b><br>Période : <b>" + str(mois) + "</b><br>Date d'édition : <b>" + date_paie.strftime("%d/%m/%Y") + "</b></td></tr></table>"
            + "<table><thead><tr><th>N°</th><th>Nom & Prénom</th><th>Matières Enseignées</th><th>Volume Horaire</th><th>Taux Horaire</th><th>Montant Brut</th><th>Retenues</th><th>Acomptes</th><th>Net à Payer (FCFA)</th><th>Visa & Signature</th></tr></thead>"
            + "<tbody>" + lignes_html + "</tbody>"
            + f"<tfoot><tr style='background:{couleur_secondaire}; color:{texte_secondaire}; font-weight:bold;'><td colspan='3' style='text-align:right;'>TOTAUX GLOBAUX :</td>"
            + "<td style='text-align:center;'>" + f"{total_heures_global:g} h" + "</td><td colspan='4' style='text-align:right;'>TOTAL GÉNÉRAL NET :</td>"
            + "<td style='text-align:right;'>" + format_fcfa(total_net_global) + " FCFA</td><td></td></tr></tfoot></table></div></body></html>"
        )
        components.html(html_content, height=620, scrolling=False)
    except Exception as e:
        st.error(f"Erreur technique (Vacataires) : {e}")
    finally:
        db.close()


def afficher_paie():
    """Point d'entrée attendu par le routeur Streamlit pour la vue Fiches de Paie."""
    now = datetime.now()
    mois_options = [
        "Janvier",
        "Février",
        "Mars",
        "Avril",
        "Mai",
        "Juin",
        "Juillet",
        "Août",
        "Septembre",
        "Octobre",
        "Novembre",
        "Décembre",
    ]
    annees_options = [now.year - 1, now.year, now.year + 1]

    st.markdown("## Fiches de Paie")
    col_m, col_a, col_d, col_f = st.columns([1.4, 1.0, 1.2, 1.5])
    with col_m:
        mois_nom = st.selectbox(
            "Mois",
            mois_options,
            index=now.month - 1,
            key="paie_mois_select",
        )
    with col_a:
        annee_val = st.selectbox(
            "Année",
            annees_options,
            index=1,
            key="paie_annee_select",
        )
    with col_d:
        date_paie = st.date_input("Date d'édition", value=now.date(), key="paie_date")
    with col_f:
        cycle_filtre = st.selectbox(
            "Filtre vacataires",
            ["Tous les cycles", "Collège Uniquement", "Lycée Uniquement"],
            key="paie_cycle_filtre",
        )

    mois = f"{mois_nom} {annee_val}"

    onglet_admin, onglet_vac = st.tabs(["Administration", "Vacataires"])
    with onglet_admin:
        afficher_etat_paie_administration(mois, date_paie)
    with onglet_vac:
        afficher_etat_paie_vacataires(mois, date_paie, cycle_filtre=cycle_filtre)
