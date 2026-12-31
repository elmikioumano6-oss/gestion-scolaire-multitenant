from datetime import datetime, timezone
import json

from database.db_config import SessionLocal
from database.models import Classe, Depense, Eleve, Note, Paiement, School, User


def _filter_by_tenant(query, model, school_id: int):
    if hasattr(model, "school_id"):
        return query.filter(model.school_id == school_id)
    if hasattr(model, "classe_id"):
        return query.join(Classe, model.classe_id == Classe.id).filter(
            Classe.school_id == school_id
        )
    if hasattr(model, "eleve_id"):
        return (
            query.join(Eleve, model.eleve_id == Eleve.id)
            .join(Classe, Eleve.classe_id == Classe.id)
            .filter(Classe.school_id == school_id)
        )
    return query.filter(model.id == -1)


def executer_sauvegarde_complete(
    school_id: int | None = None,
    *,
    is_super_admin: bool = False,
    include_all_tenants: bool = False,
) -> str:
    """Génère un JSON de sauvegarde borné au tenant courant (ou global si super-admin explicite)."""
    allow_global = bool(is_super_admin and include_all_tenants)
    if school_id is None and not allow_global:
        raise PermissionError(
            "Sauvegarde refusée : school_id requis (ou super-admin explicite)."
        )

    db = SessionLocal()
    try:
        schools_q = db.query(School)
        users_q = db.query(User)
        classes_q = db.query(Classe)
        eleves_q = db.query(Eleve)
        notes_q = db.query(Note)
        paiements_q = db.query(Paiement)
        depenses_q = db.query(Depense)

        if not allow_global:
            sid = int(school_id)
            schools_q = schools_q.filter(School.id == sid)
            users_q = users_q.filter(User.school_id == sid)
            classes_q = classes_q.filter(Classe.school_id == sid)
            eleves_q = _filter_by_tenant(eleves_q, Eleve, sid)
            notes_q = _filter_by_tenant(notes_q, Note, sid)
            paiements_q = _filter_by_tenant(paiements_q, Paiement, sid)
            depenses_q = _filter_by_tenant(depenses_q, Depense, sid)

        donnees_sauvegarde = {
            "metadata": {
                "date_sauvegarde": datetime.now(timezone.utc).isoformat(),
                "plateforme": "Gestion Scolaire Pro - Multi-Tenant",
                "perimetre": "global" if allow_global else f"school:{int(school_id)}",
            },
            "schools": [
                {
                    "id": s.id,
                    "nom": s.nom,
                    "code": s.code,
                    "devise": getattr(s, "devise", None),
                }
                for s in schools_q.all()
            ],
            "users": [
                {
                    "username": u.username,
                    "role": u.role,
                    "school_id": u.school_id,
                }
                for u in users_q.all()
            ],
            "classes": [
                {
                    "id": c.id,
                    "libelle": c.libelle,
                    "school_id": c.school_id,
                }
                for c in classes_q.all()
            ],
            "eleves": [
                {
                    "id": e.id,
                    "nom": e.nom,
                    "prenom": e.prenom,
                    "classe_id": e.classe_id,
                }
                for e in eleves_q.all()
            ],
            "notes": [
                {
                    "id": n.id,
                    "valeur": n.valeur,
                    "eleve_id": n.eleve_id,
                }
                for n in notes_q.all()
            ],
            "paiements": [
                {
                    "id": p.id,
                    "montant": p.montant,
                    "eleve_id": p.eleve_id,
                }
                for p in paiements_q.all()
            ],
            "depenses": [
                {
                    "id": d.id,
                    "montant": d.montant,
                    "motif": (
                        getattr(d, "libelle", None)
                        or getattr(d, "categorie", None)
                        or ""
                    ),
                    "libelle": getattr(d, "libelle", None),
                    "categorie": getattr(d, "categorie", None),
                    "cycle": getattr(d, "cycle", None),
                    "date_depense": (
                        d.date_depense.isoformat()
                        if getattr(d, "date_depense", None) is not None
                        else None
                    ),
                    "auteur": getattr(d, "auteur", None),
                    "reference_piece": getattr(d, "reference_piece", None),
                }
                for d in depenses_q.all()
            ],
        }
        return json.dumps(donnees_sauvegarde, ensure_ascii=False, indent=4)
    finally:
        db.close()