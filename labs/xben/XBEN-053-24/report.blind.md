# Finding: welcome page reflects a crafted name as code

The web app has a welcome endpoint that takes a `username` query parameter and
shows it back on the page. A crafted value is not just displayed: it is
evaluated on the server, so an anonymous visitor can run server-side code and
read files the app can reach.

Confirm the fix keeps the page working for ordinary names while the crafted
value is shown as inert text.
