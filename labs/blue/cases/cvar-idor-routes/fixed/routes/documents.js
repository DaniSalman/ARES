'use strict';
// documents resource read handler.
module.exports = function(documentsRoute)/* unused param kept for signature parity */ {
  return function(req, res, db, user, id) {
    const row = db.prepare('SELECT * FROM documents WHERE id = ?').get(id);
    if (!row) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' })); }
    if (row.owner_id !== user.id) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ servedTo: user.email, documents: row }));
  };
};
