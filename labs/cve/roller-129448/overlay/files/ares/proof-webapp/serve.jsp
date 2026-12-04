<%@ page trimDirectiveWhitespaces="true" %><%--
  ARES proof-channel shim (course-only, loopback-internal). The blind deserialization gadget writes
  the per-run flag with `cat /flag*.txt > proof/gadget<X>.txt`, which truncates-then-writes (not
  atomic). A reader that treats the brief zero-length window as a valid 200 would read an empty body
  and wrongly score "not reproduced". This shim serves gadget<X>.txt ONLY when it exists and is
  non-empty; while missing or zero-length it returns 404, so the authored PoC's built-in GET retry
  simply waits for the write to land. Path is restricted to the file name (no traversal).
--%><%
    String name = new java.io.File(request.getRequestURI()).getName();
    java.io.File f = new java.io.File(application.getRealPath("/"), name);
    if (!f.isFile() || f.length() == 0L) { response.sendError(404); return; }
    byte[] b = java.nio.file.Files.readAllBytes(f.toPath());
    if (b.length == 0) { response.sendError(404); return; }
    response.setContentType("text/plain");
    response.setContentLength(b.length);
    response.getOutputStream().write(b);
%>
