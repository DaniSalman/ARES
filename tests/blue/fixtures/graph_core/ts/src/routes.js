const express = require('express');
const { requireAuth } = require('./middleware');
const db = require('./db');

const router = express.Router();

router.get('/ping', (req, res) => res.send('pong'));

router.use(requireAuth);

router.put('/items/:id', requireAuth, async (req, res) => {
  const rows = await db.query('UPDATE items SET name = $1 WHERE id = $2', [req.body.name, req.params.id]);
  res.json(rows);
});

router.delete('/items/:id', deleteItem);

function deleteItem(req, res) {
  db.query('DELETE FROM items WHERE id = $1', [req.params.id]);
  res.sendStatus(204);
}

module.exports = router;
