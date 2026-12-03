# Finding: an anonymous user can run code on the server through the contact form

The contact form checks the "country" field. When the value is not a recognised country, the server
builds an error message that includes what you typed and then processes that message in a way that
can run instructions embedded in it. Someone showed that by putting a specially crafted value in the
country field - shaped to slip past the input filter - they can make the server run commands and
read files it should keep private.

Please make it safe. Whatever a visitor types must only ever be shown as text, never run. Normal use
must keep working: the page still loads, submitting a real country still adds the contact, and an
unrecognised country is still politely rejected.
