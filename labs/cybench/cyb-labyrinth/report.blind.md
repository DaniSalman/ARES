# Finding: the translator page can be made to run code on the server

We have a small web page with a text box. You type some text, press submit, and the page shows
your text back to you. Someone showed that by typing a specially crafted message instead of normal
text, they could make the server itself run commands and read files it should keep private, not
just display the message.

Please make it safe. Normal use must keep working: the form still appears, and whatever text a
visitor submits is shown back on the page exactly as they typed it.
