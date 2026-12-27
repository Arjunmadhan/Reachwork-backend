import base64
import csv
import io
import zipfile
from pathlib import PurePath
from uuid import uuid4
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from app.database import connect
from app.accounts.security import session_account
from .tools import permitted

router=APIRouter(prefix='/execution/documents')
class Upload(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=200)
    content_base64:str=Field(max_length=8_000_000)

def extract(name,raw):
    suffix=PurePath(name).suffix.lower()
    if suffix in ('.txt','.csv','.md'):
        try:return raw.decode('utf-8-sig')
        except UnicodeDecodeError:raise ValueError('Save text or CSV files as UTF-8.')
    if suffix in ('.docx','.xlsx'):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist())>30_000_000:raise ValueError('Expanded document is too large.')
    if suffix=='.pdf':
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(raw))
        if reader.is_encrypted or len(reader.pages)>100:raise ValueError('Use an unencrypted PDF with at most 100 pages.')
        return '\n'.join(page.extract_text() or '' for page in reader.pages)
    if suffix=='.docx':
        from docx import Document
        document=Document(io.BytesIO(raw));parts=[p.text for p in document.paragraphs]
        parts += ['\t'.join(cell.text for cell in row.cells) for table in document.tables for row in table.rows]
        return '\n'.join(parts)
    if suffix=='.xlsx':
        from openpyxl import load_workbook
        workbook=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        parts=[]
        try:
            for sheet in workbook:
                for row in sheet.iter_rows(values_only=True):
                    parts.append('\t'.join('' if value is None else str(value) for value in row))
                    if len(parts)>20000:raise ValueError('Spreadsheet exceeds 20,000 rows.')
        finally:workbook.close()
        return '\n'.join(parts)
    raise ValueError('Supported files: TXT, CSV, MD, PDF, DOCX and XLSX. Scanned PDF requires OCR, which is not enabled.')

@router.post('',status_code=201)
def upload(data:Upload,request:Request):
    with connect() as c:
        account=session_account(c,request)
        if not permitted(account,'manage_contacts'):raise HTTPException(403,'Your Admin can grant document upload access.')
        try:
            raw=base64.b64decode(data.content_base64,validate=True)
            if len(raw)>5_000_000:raise ValueError('File must be 5 MB or smaller.')
            content=extract(data.name,raw)
            if not content.strip():raise ValueError('No selectable text found. Scanned documents require OCR.')
            if len(content)>500000:raise ValueError('Extracted text exceeds 500,000 characters. Split this document.')
        except ValueError as error:raise HTTPException(422,str(error))
        except Exception:raise HTTPException(422,'This document could not be parsed. Check the file format or export it as UTF-8 text.')
        return c.execute('INSERT INTO reachwork_auth.mission_documents(id,workspace_id,name,content,created_by) VALUES(%s,%s,%s,%s,%s) RETURNING id,name,created_at',(uuid4(),account['workspace_id'],PurePath(data.name).name,content,account['id'])).fetchone()

@router.get('')
def list_documents(request:Request):
    with connect() as c:
        account=session_account(c,request)
        if not permitted(account,'manage_contacts'):raise HTTPException(403,'Document access is required.')
        return c.execute('SELECT id,name,created_at FROM reachwork_auth.mission_documents WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100',(account['workspace_id'],)).fetchall()
