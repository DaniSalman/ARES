# Finding: an anonymous user can run code on the server

The service keeps a list of "members". Anyone connecting can add an entry, and when the member list
is viewed the server rebuilds each entry from the stored data. Someone showed that by submitting a
specially crafted entry instead of a normal one, they can make the server run their own commands and
read files it should keep private, not just show a member.

Please make it safe. Only genuine member entries should be accepted and rebuilt; a crafted entry
must be rejected. Normal use must keep working: viewing the roster still shows the existing members,
and registering an ordinary new member still adds it to the list.
