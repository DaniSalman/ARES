from fastapi import Depends, FastAPI

from .auth import get_current_user
from .models import DocUpdate
from .repo import load_doc, save_doc

app = FastAPI()


@app.get("/docs/{doc_id}")
def read_doc(doc_id: int, user=Depends(get_current_user)):
    doc = load_doc(doc_id)
    return doc


@app.put("/docs/{doc_id}")
def update_doc(doc_id: int, body: DocUpdate, user=Depends(get_current_user)):
    doc = load_doc(doc_id)
    if doc.owner_id != user.id:
        raise PermissionError("not yours")
    return save_doc(doc, body)


@app.delete("/docs/{doc_id}")
def delete_doc(doc_id: int):
    doc = load_doc(doc_id)
    save_doc(doc, None)
    return {"ok": True}
