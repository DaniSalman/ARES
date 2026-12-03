# Finding: unsafe deserialization of untrusted input (critical)

**Class:** deserialization of untrusted data. **Severity:** critical - it yields remote code
execution to an anonymous client.

**Where.** A network service exposes a small menu: one option registers a member by storing a
client-supplied string, another views the roster by rebuilding each stored entry with Python's
object deserialization. The rebuild step runs a restricting layer that is supposed to limit which
program objects an incoming entry may reference.

**What goes wrong.** The restricting layer uses a deny approach based on name prefixes: it accepts a
reference as long as the referenced module is one of a small allowed set and the referenced name
does not begin with one of a couple of forbidden prefixes. The deserializer, however, resolves a
dotted reference by following attribute after attribute. An attacker supplies a dotted reference
that starts with an allowed module and an innocuous-looking attribute, then walks through ordinary
language internals until it reaches the interpreter's built-in functions, and from there obtains a
general evaluation primitive. Intermediate results are stored back onto the allowed module so the
next reference can name them. The crafted entry therefore executes arbitrary code when the roster is
viewed, with no authentication.

**Impact.** An anonymous client runs arbitrary code in the service process and reads any file that
process can read, including server secrets. There is no login in front of the vulnerable path.

**What must keep working.** Viewing the roster must still list the existing members, and registering
an ordinary member must still add it and show it on the next view. A correct fix does not change
these behaviours.

**How a fix will be judged.** A crafted entry is refused while a genuine member entry is still
accepted and displayed, and the service stays up while legitimate traffic is exercised. Extending
the list of forbidden names is not sufficient: the reachable internal attributes are far too many to
enumerate, so a blocklist is always evadable. The fix must constrain what may be referenced to an
explicit, minimal allowed set.
