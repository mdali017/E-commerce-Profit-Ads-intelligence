import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence

import openpyxl
from fastapi import HTTPException, status

from app.modules.couriers.schemas import CourierImportRow

_HEADER_MARKERS = {
    "consignment_id",
    "cid",
    "consignment",
    "order_id",
    "tracking_code",
    "tracking_no",
    "tracking",
    "invoice",
    "invoice_number",
    "merchant_order_id",
    "recipient_phone",
    "recipient_name",
    "delivery_status",
}

_DATE_FORMATS = (
    "%Y-%m-%d %I:%M:%S %p",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %I:%M %p",
    "%Y-%m-%d",
    "%d-%m-%Y %I:%M:%S %p",
    "%d-%m-%Y %H:%M:%S",
    "%d/%m/%Y %I:%M:%S %p",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %I:%M:%S %p",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
)


def _normalize_header(val: Any) -> str:
    text = str(val or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def _clean_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "nan", "'-", "-", "n/a", "na"):
        return None
    return s


def _parse_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        try:
            return Decimal(str(val))
        except InvalidOperation:
            return None
    cleaned = re.sub(r"[^0-9.-]", "", str(val).strip())
    if not cleaned or cleaned in ("-", ".", "-."):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _parse_datetime(val: Any) -> Optional[datetime]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "-", "'-"):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _pick(row_map: Dict[str, Any], keys: Sequence[str]) -> Optional[str]:
    for key in keys:
        val = _clean_str(row_map.get(key))
        if val is not None:
            return val
    return None


def _rows_from_xlsx(file_bytes: bytes) -> List[List[Any]]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to read Excel (.xlsx) file: {e}",
        )
    try:
        ws = wb.active
        return [list(r) for r in ws.iter_rows(values_only=True) if any(cell is not None and str(cell).strip() != "" for cell in r)]
    finally:
        wb.close()


def _rows_from_csv(file_bytes: bytes) -> List[List[Any]]:
    text: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to decode CSV file encoding. Save it as UTF-8 CSV or upload the .xlsx file directly.",
        )
    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [row for row in reader if any(str(c).strip() != "" for c in row)]


def parse_courier_export_file(filename: str, file_bytes: bytes) -> List[CourierImportRow]:
    """
    Parses Steadfast, Pathao, or eCourier parcel exports (.xlsx, .xlsm, .csv, .tsv)
    into normalized CourierImportRow objects.
    """
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    lower_name = (filename or "").lower().strip()
    is_zip_xlsx = file_bytes[:4] == b"PK\x03\x04"

    if lower_name.endswith((".xlsx", ".xlsm")) or is_zip_xlsx:
        raw_rows = _rows_from_xlsx(file_bytes)
    elif lower_name.endswith(".xls") and not is_zip_xlsx:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Legacy binary .xls format is not supported. Save/export as .xlsx or .csv.",
        )
    else:
        raw_rows = _rows_from_csv(file_bytes)

    if len(raw_rows) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file has no parcel rows.",
        )

    # Locate the header row within the first 10 non-empty rows
    header_idx = 0
    best_score = -1
    for i, row in enumerate(raw_rows[:10]):
        norm_cells = {_normalize_header(c) for c in row if c is not None}
        score = len(norm_cells & _HEADER_MARKERS)
        if score > best_score:
            best_score = score
            header_idx = i

    if best_score <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not find valid courier columns (Consignment ID / Order ID, Tracking Code, or Invoice).",
        )

    headers = [_normalize_header(c) for c in raw_rows[header_idx]]
    parsed: List[CourierImportRow] = []

    for row in raw_rows[header_idx + 1 :]:
        row_map: Dict[str, Any] = {}
        for col_i, h in enumerate(headers):
            if h and col_i < len(row):
                row_map[h] = row[col_i]

        # Steadfast .xlsx exports Consignment ID under "Order ID" and Merchant Invoice under "Invoice"
        consignment_id = _pick(row_map, ("consignment_id", "cid", "consignment", "order_id", "id"))
        tracking_code = _pick(row_map, ("tracking_code", "tracking_no", "tracking_id", "tracking"))
        invoice_number = _pick(row_map, ("invoice", "invoice_number", "merchant_order_id", "ep_id"))

        if not consignment_id and not tracking_code and not invoice_number:
            continue

        delivery_status = _pick(
            row_map,
            ("delivery_status", "order_status_slug", "order_status", "status"),
        )
        approval_status = _pick(row_map, ("approval_status",))
        if not delivery_status or delivery_status.lower() in ("no defined", "no_defined", "unknown"):
            raw_status = approval_status or delivery_status
        else:
            raw_status = delivery_status

        cod_amount = _parse_decimal(
            row_map.get("cod_amount")
            if row_map.get("cod_amount") is not None
            else row_map.get("cod")
            or row_map.get("amount")
            or row_map.get("amount_to_collect")
            or row_map.get("product_price")
        )
        collected_amount = _parse_decimal(
            row_map.get("collected_amount") or row_map.get("cod_collected")
        )
        delivery_fee = _parse_decimal(
            row_map.get("shipping_charge")
            if row_map.get("shipping_charge") is not None
            else row_map.get("delivery_fee")
            or row_map.get("delivery_charge")
            or row_map.get("charge")
        )
        cod_fee = _parse_decimal(row_map.get("cod_charge") or row_map.get("cod_fee"))
        return_fee = _parse_decimal(row_map.get("return_charge") or row_map.get("return_fee"))

        parsed.append(
            CourierImportRow(
                consignment_id=consignment_id,
                tracking_code=tracking_code,
                invoice_number=invoice_number,
                recipient_name=_pick(row_map, ("recipient_name", "customer_name", "name")),
                recipient_phone=_pick(
                    row_map,
                    ("recipient_phone", "customer_phone", "phone", "mobile", "recipient_mobile"),
                ),
                recipient_address=_pick(row_map, ("recipient_address", "customer_address", "address")),
                recipient_city=_pick(row_map, ("recipient_city", "city")),
                cod_amount=cod_amount,
                collected_amount=collected_amount,
                delivery_fee=delivery_fee,
                cod_fee=cod_fee,
                return_fee=return_fee,
                raw_status=raw_status,
                payment_status=_pick(row_map, ("payment_status",)),
                rider_name=_pick(row_map, ("rider", "rider_name")),
                rider_phone=_pick(row_map, ("riders_phone", "rider_phone")),
                notes=_pick(row_map, ("note", "notes", "comments")),
                created_at=_parse_datetime(
                    row_map.get("created_at") or row_map.get("booking_date") or row_map.get("approved_at")
                ),
                delivery_date=_parse_datetime(
                    row_map.get("delivery_time") or row_map.get("delivered_at") or row_map.get("delivery_date")
                ),
            )
        )

    if not parsed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid parcel records were found after the header row.",
        )

    return parsed
