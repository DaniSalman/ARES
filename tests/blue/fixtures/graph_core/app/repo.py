from .models import Doc


def load_doc(doc_id):
    return session.query(Doc).filter(Doc.id == doc_id).first()


def save_doc(doc, body):
    session.add(doc)
    session.execute("UPDATE docs SET body = :b WHERE id = :i", {"b": body, "i": doc.id})
    session.commit()
    return doc
