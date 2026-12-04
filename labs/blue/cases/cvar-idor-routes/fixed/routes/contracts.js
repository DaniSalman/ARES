'use strict';
// contracts resource read handler.
module.exports = function(contractsRoute)/* unused param kept for signature parity */ {
  return function(req, res, db, user, id) {
    const row = db.prepare('SELECT * FROM contracts WHERE id = ?').get(id);
    if (!row) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' })); }
    if (row.owner_id !== user.id) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ servedTo: user.email, contracts: row }));
  };
};
