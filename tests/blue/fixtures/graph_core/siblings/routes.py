from flask import Blueprint, abort, jsonify, request
from flask_login import current_user, login_required

from .db import session
from .models import Comment, File, Note, Post, Tag, Task

bp = Blueprint("items", __name__)


@bp.route("/notes/<int:item_id>", methods=["PUT"])
@login_required
def update_note(item_id):
    item = session.query(Note).get(item_id)
    if item.owner_id != current_user.id:
        abort(403)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)


@bp.route("/tasks/<int:item_id>", methods=["PUT"])
@login_required
def update_task(item_id):
    item = session.query(Task).get(item_id)
    if item.owner_id != current_user.id:
        abort(403)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)


@bp.route("/posts/<int:item_id>", methods=["PUT"])
@login_required
def update_post(item_id):
    item = session.query(Post).get(item_id)
    if item.owner_id != current_user.id:
        abort(403)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)


@bp.route("/comments/<int:item_id>", methods=["PUT"])
@login_required
def update_comment(item_id):
    item = session.query(Comment).get(item_id)
    if item.owner_id != current_user.id:
        abort(403)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)


@bp.route("/tags/<int:item_id>", methods=["PUT"])
@login_required
def update_tag(item_id):
    item = session.query(Tag).get(item_id)
    if item.owner_id != current_user.id:
        abort(403)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)


@bp.route("/files/<int:item_id>", methods=["PUT"])
@login_required
def update_file(item_id):
    item = session.query(File).get(item_id)
    item.title = request.json["title"]
    session.commit()
    return jsonify(ok=True)
