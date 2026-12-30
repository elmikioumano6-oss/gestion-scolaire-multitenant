from io import BytesIO
import re
import unicodedata
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

HEADERS = [
    "Matricule",
    "Nom",
    "Prénom",
    "Sexe",
    "Classe",
    "Telephone",
    "Montant_Inscription",
    "Tranche_1",
    "Mode_Reglement",
    "Montant_Reduction",
    "Type_Reduction",
]

SAMPLE_ROWS = [
    ["MAT-26-001", "MOUSSA", "Aïchatou", "Féminin", "6eme", "22790123456", 5000, 25000, "MyNITA", 0, ""],
    ["MAT-26-002", "SOULEY", "Ibrahim", "Masculin", "3è-A", "22796112233", 5000, 30000, "Espèces", 5000, "Fratrie"],
    ["MAT-26-003", "HAROUNA", "Zeinabou", "Féminin", "Tle-D", "22798765432", 5000, 0, "Espèces", 0, ""],
]


def slugify_school_name(school_name: str | None, school_id: int | str | None = None) -> str:
    raw = str(school_name or "").strip()
    norm = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    if slug:
        return slug[:40]
    return f"ecole_{school_id}" if school_id is not None else "etablissement"


def _normaliser_hex(couleur: str | None, fallback: str) -> str:
    if not couleur:
        return fallback
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", str(couleur).strip())
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    return cleaned.upper() if len(cleaned) == 6 else fallback


def _teinte_claire_hex(hex_color: str, fallback: str = "F5F7FA", ratio: float = 0.88) -> str:
    base = _normaliser_hex(hex_color, "")
    if not base:
        return fallback
    r = int(base[0:2], 16)
    g = int(base[2:4], 16)
    b = int(base[4:6], 16)
    r_soft = int(r + (255 - r) * ratio)
    g_soft = int(g + (255 - g) * ratio)
    b_soft = int(b + (255 - b) * ratio)
    return f"{r_soft:02X}{g_soft:02X}{b_soft:02X}"


def _configurer_impression_a4_paysage(
    ws,
    *,
    fit_height: int = 1,
    print_title_rows: str | None = None,
    footer_text: str = "",
) -> None:
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = fit_height

    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.3
    ws.page_margins.bottom = 0.3
    ws.page_margins.header = 0.15
    ws.page_margins.footer = 0.15

    if print_title_rows:
        ws.print_title_rows = print_title_rows

    if footer_text:
        ws.oddFooter.center.text = footer_text
        ws.oddFooter.center.size = 8
        ws.oddFooter.right.text = "Page &P / &N"
        ws.oddFooter.right.size = 8


def generer_modele_excel_eleves(
    school_name: str | None = None,
    school_id: int | str | None = None,
    annee_scolaire: str = "2026-2027",
    fit_single_page: bool = True,
    couleur_primaire: str | None = None,
    couleur_secondaire: str | None = None,
    devise: str | None = None,
) -> bytes:
    ecole_label = (str(school_name or "").strip()) or (
        f"Établissement #{school_id}" if school_id is not None else "Établissement partenaire"
    )
    primaire_hex = _normaliser_hex(couleur_primaire, "1B365D")
    secondaire_hex = _normaliser_hex(couleur_secondaire, "7A1C24")
    zebra_hex = _teinte_claire_hex(primaire_hex, "F5F7FA", ratio=0.90)
    soft_secondaire_hex = _teinte_claire_hex(secondaire_hex, "F9ECEE", ratio=0.88)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Eleves_Import"
    ws.views.sheetView[0].showGridLines = True

    primary_fill = PatternFill("solid", fgColor=primaire_hex)
    secondary_fill = PatternFill("solid", fgColor=secondaire_hex)
    zebra_fill = PatternFill("solid", fgColor=zebra_hex)
    soft_secondary_fill = PatternFill("solid", fgColor=soft_secondaire_hex)
    thin_side = Side(style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    ws.merge_cells("A1:K1")
    ws["A1"] = f"{ecole_label} — Modèle d'Import Massif des Élèves ({annee_scolaire})"
    ws["A1"].font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = primary_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:K2")
    ws["A2"] = (
        "Supprimez les lignes d'exemple (lignes 4 à 6) avant l'import réel. "
        "Colonnes G à K optionnelles : évitent la double saisie des frais d'inscription et de la 1ère tranche."
    )
    ws["A2"].font = Font(name="Calibri", size=9, italic=True, color=secondaire_hex)
    ws["A2"].fill = soft_secondary_fill
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20

    header_row = 3
    ws.row_dimensions[header_row].height = 26
    for col_idx, title in enumerate(HEADERS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=title)
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = secondary_fill if col_idx >= 7 else primary_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for offset in range(52):
        row_num = header_row + 1 + offset
        ws.row_dimensions[row_num].height = 20
        sample = SAMPLE_ROWS[offset] if offset < len(SAMPLE_ROWS) else [None] * len(HEADERS)
        fill = zebra_fill if offset % 2 == 1 else PatternFill(fill_type=None)
        for col_idx, val in enumerate(sample, start=1):
            cell = ws.cell(row=row_num, column=col_idx, value=val if val != "" else None)
            cell.font = Font(name="Calibri", size=10, color="0F172A")
            if fill.fill_type:
                cell.fill = fill
            cell.border = border
            if col_idx in (7, 8, 10):
                cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif col_idx in (1, 4, 5, 9):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:K{header_row + 52}"

    dv_sexe = DataValidation(type="list", formula1='"Masculin,Féminin"', allow_blank=True)
    dv_mode = DataValidation(type="list", formula1='"Espèces,MyNITA,Airtel Money,Virement,Chèque"', allow_blank=True)
    dv_reduc = DataValidation(type="list", formula1='"Fratrie,Bourse,Personnel,Autre"', allow_blank=True)
    ws.add_data_validation(dv_sexe)
    ws.add_data_validation(dv_mode)
    ws.add_data_validation(dv_reduc)
    dv_sexe.add(f"D4:D{header_row + 52}")
    dv_mode.add(f"I4:I{header_row + 52}")
    dv_reduc.add(f"K4:K{header_row + 52}")

    widths = {1: 16, 2: 18, 3: 18, 4: 13, 5: 14, 6: 18, 7: 20, 8: 15, 9: 18, 10: 20, 11: 18}
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    footer_motto = (str(devise or "").strip()) or "EXCELLENCE-PERSEVERANCE-REUSSITE"
    _configurer_impression_a4_paysage(
        ws,
        fit_height=1 if fit_single_page else 0,
        print_title_rows="1:3",
        footer_text=f"{ecole_label} — {footer_motto}",
    )

    ws_info = wb.create_sheet(title="Instructions")
    ws_info.views.sheetView[0].showGridLines = True
    notes = [
        ("Champ", "Règle de saisie"),
        ("Établissement", f"Fichier généré pour {ecole_label} ; l'import est isolé par school_id."),
        ("Matricule", "Identifiant unique au sein de l'établissement (les doublons sont ignorés)."),
        ("Classe", "Doit correspondre exactement au libellé configuré dans Classes & Tarifs."),
        ("Telephone", "Format recommandé avec indicatif pays (ex. 22790123456)."),
        ("Montant_Inscription", "Optionnel. Si > 0, crée un reçu INS-... dans Paiement."),
        ("Tranche_1", "Optionnel. Si > 0, crée un reçu T1-... dans Paiement."),
        ("Mode_Reglement", "Optionnel. Défaut : Espèces."),
        ("Montant_Reduction", "Optionnel. Renseigné sur la fiche élève (type dans Type_Reduction)."),
    ]
    for r_idx, (k, v) in enumerate(notes, start=1):
        c1 = ws_info.cell(row=r_idx, column=1, value=k)
        c2 = ws_info.cell(row=r_idx, column=2, value=v)
        c1.font = Font(bold=True, color="FFFFFF" if r_idx == 1 else primaire_hex)
        c2.font = Font(bold=True, color="FFFFFF" if r_idx == 1 else "0F172A")
        if r_idx == 1:
            c1.fill = primary_fill
            c2.fill = primary_fill
        c1.border = border
        c2.border = border
    ws_info.column_dimensions["A"].width = 24
    ws_info.column_dimensions["B"].width = 76

    _configurer_impression_a4_paysage(
        ws_info,
        fit_height=1,
        footer_text=f"{ecole_label} — {footer_motto}",
    )

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()