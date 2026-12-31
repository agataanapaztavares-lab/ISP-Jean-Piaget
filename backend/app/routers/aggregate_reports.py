"""Relatórios agregados com filtros, permissões e exportação JSON/CSV/XLSX/PDF."""
from __future__ import annotations

import csv
import io
import json
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi.responses import Response
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..audit import record_audit
from ..database import get_db
from ..deps import (
    client_info, has_bank_access, has_sensitive_access, require_perm, serialize, utcnow,
)
from ..export_utils import csv_safe
from ..models import Contract
from ..personnel import scoped_workers

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/aggregate")
def aggregate_report(
    request: Request,
    format: str = Query(default="json", pattern="^(json|csv|xlsx|pdf)$"),
    department_id: str | None = None,
    category_id: str | None = None,
    employment_status: str | None = None,
    modality: str | None = None,
    ctx: tuple = Depends(require_perm("reports", "read")),
    db: Session = Depends(get_db),
):
    user = ctx[0]
    workers = scoped_workers(db, user)
    if department_id:
        workers = [w for w in workers if w.department_id == department_id]
    if category_id:
        workers = [w for w in workers if w.category_id == category_id]
    if employment_status:
        workers = [w for w in workers if w.employment_status == employment_status]
    if modality:
        ids = {c.worker_id for c in db.execute(
            select(Contract).where(Contract.modality == modality, Contract.deleted_at.is_(None))
        ).scalars()}
        workers = [w for w in workers if w.id in ids]

    rows = [serialize(db, user, "workers", w) for w in workers]
    summary = {
        "total": len(rows),
        "active": sum(1 for r in rows if r["employment_status"] == "active"),
        "suspended": sum(1 for r in rows if r["employment_status"] == "suspended"),
        "ceased": sum(1 for r in rows if r["employment_status"] == "ceased"),
        "sex_m": sum(1 for r in rows if r["sex"] == "M"),
        "sex_f": sum(1 for r in rows if r["sex"] == "F"),
        "sensitive_included": has_sensitive_access(db, user, "workers"),
        "bank_included": has_bank_access(db, user),
    }
    dev, ip = client_info(request)
    record_audit(db, actor=user, action="reports.aggregate", module="reports",
                 after={"format": format, "rows": len(rows), "filters": {
                     "department_id": department_id, "category_id": category_id,
                     "employment_status": employment_status, "modality": modality},
                     "sensitive": summary["sensitive_included"], "bank": summary["bank_included"]},
                 device_id=dev, ip_address=ip)
    db.commit()

    columns = ["employee_no", "full_name", "sex", "department_id", "category_id",
               "job_function", "employment_status", "admission_date",
               "phone", "institutional_email", "id_number", "bank_iban"]
    if format == "json":
        return Response(content=json.dumps({"generated_at": utcnow().isoformat(), "timezone": "Africa/Luanda",
                                            "filters": {"department_id": department_id, "category_id": category_id,
                                                        "employment_status": employment_status, "modality": modality},
                                            "summary": summary, "items": rows}, ensure_ascii=False, default=str),
                        media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="relatorio-agregado.json"'})
    if format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: csv_safe(r.get(c)) for c in columns})
        return Response(content=("\ufeff" + buf.getvalue()).encode("utf-8"),
                        media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="relatorio-agregado.csv"'})
    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Trabalhadores"
        ws.append(columns)
        for r in rows:
            ws.append([csv_safe("" if r.get(c) is None else str(r.get(c))) for c in columns])
        ws2 = wb.create_sheet("Resumo")
        ws2.append(["Indicador", "Valor"])
        for k, v in summary.items():
            ws2.append([k, str(v)])
        out = io.BytesIO()
        wb.save(out)
        return Response(content=out.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="relatorio-agregado.xlsx"'})
    # PDF
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Relatório Agregado de Pessoal",
                            leftMargin=36, rightMargin=36, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    body = styles["BodyText"]; body.fontSize = 7.5
    story = [Paragraph("ISP Jean Piaget de Benguela — Relatório Agregado de Pessoal", styles["Title"]),
             Paragraph(f"Gerado em {utcnow().isoformat()} · Africa/Luanda · "
                       f"Total={summary['total']}, Activos={summary['active']}, Suspensos={summary['suspended']}, "
                       f"Cessados={summary['ceased']} · Dados sensíveis: {'sim' if summary['sensitive_included'] else 'não'}", body),
             Spacer(1, 8)]
    headers = ["N.º", "Nome", "Sexo", "Departamento", "Categoria", "Situação"]
    data = [headers] + [[xml_escape(str(r.get(c) or "—"))[:42] for c in
                         ["employee_no", "full_name", "sex", "department_id", "category_id", "employment_status"]]
                        for r in rows]
    tbl = Table(data, colWidths=[62, 175, 32, 90, 90, 75], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c9d6e4")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf3f8")),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(tbl)
    doc.build(story)
    return Response(content=buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="relatorio-agregado.pdf"'})
