from datetime import datetime
from database.db_config import Base
from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship, synonym


class School(Base):
    __tablename__ = "schools"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String(150), nullable=False)
    code = Column(String(50), unique=True, nullable=False)
    subdomain = Column(String(100), unique=True, index=True, nullable=True)
    devise = Column(String(255), default="Excellence - Persévérance - Réussite")
    adresse = Column(String(255), default="Quartier, Niamey - Niger")
    contacts = Column(String(255), default="N/D")
    logo = Column(String(255), nullable=True)
    actif = Column(Boolean, default=True)
    deleted_at = Column(DateTime, nullable=True)
    date_expiration = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    is_trial = Column(Boolean, default=False)
    trial_expires_at = Column(DateTime, nullable=True)

    annees = relationship("AnneeScolaire", back_populates="school", cascade="all, delete-orphan")
    classes = relationship("Classe", back_populates="school", cascade="all, delete-orphan")
    eleves = relationship("Eleve", back_populates="school", cascade="all, delete-orphan")
    users = relationship("User", back_populates="school", cascade="all, delete-orphan")
    matieres = relationship("Matiere", back_populates="school", cascade="all, delete-orphan")
    enseignants = relationship("Enseignant", back_populates="school", cascade="all, delete-orphan")
    programmes = relationship("Programme", back_populates="school", cascade="all, delete-orphan")
    parents = relationship("Parent", back_populates="school", cascade="all, delete-orphan")
    affectations = relationship("Affectation", back_populates="school", cascade="all, delete-orphan")
    emplois_du_temps = relationship("EmploiDuTemps", back_populates="school", cascade="all, delete-orphan")


class AnneeScolaire(Base):
    __tablename__ = "annees_scolaires"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    libelle = Column(String, index=True)
    active = Column(Boolean, default=False)
    date_debut = Column(Date, nullable=True)
    date_fin = Column(Date, nullable=True)

    school = relationship("School", back_populates="annees")


class Classe(Base):
    __tablename__ = "classes"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    libelle = Column(String, index=True)
    niveau = Column(String, nullable=True)
    cycle = Column(String, default="Collège")
    capacite = Column(Integer, default=30)

    frais_scolarite = Column(Float, default=0.0)
    frais_inscription = Column(Float, default=0.0)
    frais_transport = Column(Float, default=0.0)
    frais_cantine = Column(Float, default=0.0)
    frais_coges = Column(Float, default=0.0)

    deleted_at = Column(DateTime, nullable=True)

    school = relationship("School", back_populates="classes")
    eleves = relationship("Eleve", back_populates="classe", cascade="all, delete-orphan")
    cahiers_texte = relationship("CahierTexte", back_populates="classe", cascade="all, delete-orphan")
    matieres = relationship("Matiere", back_populates="classe", cascade="all, delete-orphan")
    emplois_du_temps = relationship("EmploiDuTemps", back_populates="classe_rel", cascade="all, delete-orphan")

    @property
    def nom(self):
        return self.libelle

    @nom.setter
    def nom(self, value):
        self.libelle = value


class Parent(Base):
    __tablename__ = 'parents'
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey('schools.id'), nullable=False, index=True)
    nom = Column(String, index=True)
    prenom = Column(String, index=True)
    telephone = Column(String, nullable=True)
    email = Column(String, nullable=True)
    profession = Column(String, nullable=True)
    adresse = Column(String, nullable=True)
    deleted_at = Column(DateTime, nullable=True)

    school = relationship("School", back_populates="parents")


class Eleve(Base):
    __tablename__ = "eleves"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    nom = Column(String, index=True)
    prenom = Column(String, index=True)
    matricule = Column(String, unique=True, index=True)
    sexe = Column(String, nullable=True)
    cycle = Column(String, default="Collège")
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=True, index=True)
    tuteur = Column(String, nullable=True)
    photo = Column(Text, nullable=True)

    type_reduction = Column(String, default="Aucune")
    montant_reduction = Column(Float, default=0.0)
    document_justificatif = Column(String, nullable=True)
    parent_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    deleted_at = Column(DateTime, nullable=True)

    school = relationship("School", back_populates="eleves")
    classe = relationship("Classe", back_populates="eleves")
    notes = relationship("Note", back_populates="eleve", cascade="all, delete-orphan")
    presences = relationship("Presence", back_populates="eleve", cascade="all, delete-orphan")
    paiements = relationship("Paiement", back_populates="eleve", cascade="all, delete-orphan")


class User(Base):
    is_admin_ecole = Column(Boolean, nullable=False, default=False)
    __tablename__ = "users"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=True, index=True)
    username = Column(String, unique=True, index=True)
    password = Column(String)
    role = Column(String)

    salaire_base = Column(Float, default=0.0)
    primes_fixes = Column(Float, default=0.0)
    acompte = Column(Float, default=0.0)

    derniere_activite = Column(DateTime, nullable=True)
    changer_mdp_requis = Column(Boolean, default=True)
    deleted_at = Column(DateTime, nullable=True)

    enseignant_id = Column(Integer, ForeignKey("enseignants.id"), nullable=True, index=True)
    eleve_id = Column(Integer, ForeignKey("eleves.id"), nullable=True, index=True)

    school = relationship("School", back_populates="users")
    enseignant = relationship("Enseignant", foreign_keys=[enseignant_id], back_populates="user_compte")
    eleve = relationship("Eleve", foreign_keys=[eleve_id])
    cahiers_texte = relationship("CahierTexte", back_populates="enseignant_user", cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    expediteur_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    destinataire_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    sujet = Column(String(255), nullable=True)
    contenu = Column(Text, nullable=False)
    lu = Column(Boolean, default=False)
    date_envoi = Column(DateTime, default=datetime.now)

    school = relationship("School")
    expediteur = relationship("User", foreign_keys=[expediteur_id])
    destinataire = relationship("User", foreign_keys=[destinataire_id])


class Matiere(Base):
    __tablename__ = "matieres"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=True, index=True)
    libelle = Column(String, index=True, nullable=True)
    code = Column(String, nullable=True)
    coefficient = Column(Float, default=1.0)
    volume_horaire = Column(Float, default=0.0)
    cycle = Column(String, default="Collège", nullable=False)
    deleted_at = Column(DateTime, nullable=True)

    school = relationship("School", back_populates="matieres")
    classe = relationship("Classe", back_populates="matieres")
    cahiers_texte = relationship("CahierTexte", back_populates="matiere", cascade="all, delete-orphan")

    @property
    def nom(self):
        return self.libelle

    @nom.setter
    def nom(self, value):
        self.libelle = value


class Programme(Base):
    __tablename__ = "programmes"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    code_matiere = Column(String, index=True, nullable=True)
    nom_matiere = Column(String, nullable=True)
    coefficient = Column(Float, default=1.0)
    volume_horaire = Column(Float, default=0.0)
    semestre = Column(String, nullable=True)
    description = Column(String, nullable=True)

    school = relationship("School", back_populates="programmes")


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    eleve_id = Column(Integer, ForeignKey("eleves.id"), index=True)
    matiere_id = Column(Integer, ForeignKey("matieres.id"), nullable=True, index=True)
    valeur = Column(Float)
    sur = Column(Float, default=20.0)
    semestre = Column("trimestre", String, default="Trimestre 1")
    type_evaluation = Column(String)

    eleve = relationship("Eleve", back_populates="notes")
    matiere = relationship("Matiere")


class Enseignant(Base):
    __tablename__ = "enseignants"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    nom = Column(String, index=True)
    prenom = Column(String, index=True)
    specialite = Column(String, nullable=True)
    qualite = Column(String, nullable=True)
    telephone = Column(String, nullable=True)
    email = Column(String, nullable=True)
    
    statut = Column(String, default="Permanent")
    salaire_base = Column(Float, default=0.0)
    taux_horaire = Column(Float, default=0.0)
    retenue = Column(Float, default=0.0)
    acompte = Column(Float, default=0.0)
    heures_defaut = Column(Float, default=0.0)
    
    volume_horaire = Column(Float, default=18.0)
    classes_attribuees = Column(String, nullable=True)
    matieres_attribuees = Column(String, nullable=True)

    school = relationship("School", back_populates="enseignants")
    user_compte = relationship("User", back_populates="enseignant", cascade="all, delete-orphan")
    heures_mois = relationship("HeureVacataireMois", back_populates="enseignant", cascade="all, delete-orphan")
    cahiers_texte = relationship("CahierTexte", back_populates="enseignant", cascade="all, delete-orphan")


class HeureVacataireMois(Base):
    __tablename__ = "heures_vacataires_mois"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    enseignant_id = Column(Integer, ForeignKey("enseignants.id"), nullable=False, index=True)
    mois = Column(String(50), nullable=False, index=True)
    heures = Column(Float, default=0.0)

    enseignant = relationship("Enseignant", back_populates="heures_mois")


class Affectation(Base):
    __tablename__ = "affectations"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    enseignant_id = Column(Integer, ForeignKey("enseignants.id"), nullable=True, index=True)
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=True, index=True)
    matiere_id = Column(Integer, ForeignKey("matieres.id"), nullable=True, index=True)

    school = relationship("School", back_populates="affectations")
    enseignant = relationship("Enseignant")
    classe = relationship("Classe")
    matiere = relationship("Matiere")


class Presence(Base):
    __tablename__ = "presences"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    eleve_id = Column(Integer, ForeignKey("eleves.id"), nullable=True, index=True)
    date = Column(Date, nullable=True)
    statut = Column(String, nullable=True)
    motif = Column(String, nullable=True)

    eleve = relationship("Eleve", back_populates="presences")


class EmploiDuTemps(Base):
    __tablename__ = "emplois_du_temps"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=True, index=True)
    classe = Column(String, nullable=True)
    jour = Column(String)
    heure = Column(String)
    matiere = Column(String)
    enseignant = Column(String)
    contact = Column(String, nullable=True)

    school = relationship("School", back_populates="emplois_du_temps")
    classe_rel = relationship("Classe", back_populates="emplois_du_temps")


class CahierTexte(Base):
    __tablename__ = "cahiers_texte"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    cycle = Column(String(50), nullable=False, default="Collège")
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=True, index=True)
    matiere_id = Column(Integer, ForeignKey("matieres.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    enseignant_id = Column(Integer, ForeignKey("enseignants.id"), nullable=True, index=True)
    
    date_cours = Column(DateTime, nullable=True)
    date = synonym("date_cours")
    
    duree_seance = Column(String(20), default="1 heure")
    titre = Column(String(255), nullable=True)
    contenu = Column(Text, nullable=True)
    difficultees = Column(Text, nullable=True)
    mesures_correctives = Column(Text, nullable=True)
    
    langue = Column(String(10), default="fr", nullable=True)
    
    est_substitue = Column(Integer, default=0)
    auteur_saisie = Column(String(100), nullable=True)
    statut_validation = Column(String(50), default="Validé")
    
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    classe = relationship("Classe", back_populates="cahiers_texte")
    matiere = relationship("Matiere", back_populates="cahiers_texte")
    enseignant_user = relationship("User", back_populates="cahiers_texte")
    enseignant = relationship("Enseignant", back_populates="cahiers_texte")


class EcheancePaiement(Base):
    __tablename__ = "echeances_paiements"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    libelle = Column(String)
    montant_attendu = Column(Float)
    date_limite = Column(Date, nullable=True)


class Evaluation(Base):
    __tablename__ = "planification_evaluations"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    cycle = Column(String(50), nullable=False, default="Collège")
    classe_id = Column(Integer, ForeignKey("classes.id"), nullable=False, index=True)
    matiere_id = Column(Integer, ForeignKey("matieres.id"), nullable=False, index=True)
    semestre = Column(String(50), default="Semestre 1", nullable=True)
    type_evaluation = Column(String, nullable=False)
    intitule = Column(String(255), nullable=False)
    date_evaluation = Column(Date, nullable=False)
    heure_debut = Column(String(10), nullable=False)
    heure_fin = Column(String(10), nullable=False)
    salle = Column(String(100), nullable=True)
    surveillant = Column(String(255), nullable=True)
    statut = Column(String(50), default="Brouillon", nullable=False)
    cree_par = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    classe = relationship("Classe")
    matiere = relationship("Matiere")


PlanificationEvaluation = Evaluation


class ActivityLog(Base):
    __tablename__ = "journal_activites"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=True, index=True)
    timestamp = Column(DateTime, default=datetime.now)
    username = Column(String, nullable=True)
    action = Column(String, nullable=True)
    module = Column(String, nullable=True)
    statut = Column(String, default="Succès")

    ip_address = Column(String(50), default="127.0.0.1")
    session_id = Column(String(100), default="SES-PROD-01")
    valeur_avant = Column(Text, nullable=True)
    valeur_apres = Column(Text, nullable=True)


JournalActivite = ActivityLog


class SystemLog(Base):
    __tablename__ = "system_logs"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=datetime.now)
    level = Column(String(50), default="ERROR")
    source = Column(String(100), nullable=True)
    message = Column(Text, nullable=False)
    stacktrace = Column(Text, nullable=True)


class Paiement(Base):
    __tablename__ = "paiements"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, index=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    reference_recu = Column(String, unique=True, index=True)
    eleve_id = Column(Integer, ForeignKey("eleves.id"), index=True)
    montant = Column(Float, nullable=False)
    mode_reglement = Column(String)
    motif = Column(String)
    nom_payeur = Column(String)
    contact_payeur = Column(String)
    agent_caisse = Column(String)
    date_paiement = Column(DateTime)

    eleve = relationship("Eleve", back_populates="paiements")


class Depense(Base):
    __tablename__ = "depenses"
    __table_args__ = {'extend_existing': True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    school_id = Column(Integer, ForeignKey("schools.id"), nullable=False, index=True)
    cycle = Column(String(50), nullable=False)
    libelle = Column(String(200), nullable=False)
    montant = Column(Float, nullable=False)
    categorie = Column(String(100), nullable=False)
    date_depense = Column(DateTime, default=datetime.now)
    auteur = Column(String(100), nullable=True)
    reference_piece = Column(String(100), nullable=True)

class SchoolRolePermission(Base):
    __tablename__ = "school_role_permissions"
    id = Column(BigInteger, primary_key=True, index=True)
    school_id = Column(BigInteger, ForeignKey("schools.id", ondelete="CASCADE"), nullable=False, index=True)
    role_name = Column(String(64), nullable=False)
    has_admin_privileges = Column(Boolean, nullable=False, default=False)
    can_manage_users = Column(Boolean, nullable=False, default=False)
    can_manage_finances = Column(Boolean, nullable=False, default=False)
    updated_by_user_id = Column(BigInteger, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("school_id", "role_name", name="uq_school_role"),)
