# Finding: expression-language injection via a validation message (critical)

**Class:** server-side expression-language (EL) injection through a validation error message.
**Severity:** critical - it yields remote code execution to an anonymous client.

**Where.** The endpoint that adds a contact validates a country field with a custom rule. When the
value is not a known country, the rule constructs an error message that embeds the submitted value
and hands it to the validation framework as a message template. The framework interpolates such
templates with an expression language, so expressions embedded in the submitted value are evaluated
on the server.

**What goes wrong.** Because the user value becomes part of an evaluated template rather than inert
text, a submission containing an expression is executed in the server process. A custom filter
("web application firewall") tries to block attacks by rejecting inputs that contain certain
substrings - quotes, angle brackets, digits, and words such as the platform and runtime names - but
the expression language is expressive enough to be written without any of those: numbers are built
from the size of placeholder lists, characters are produced from numeric codes through reflection,
and the few needed words are recovered as fragments of internal names. From there the expression
reaches the host runtime, executes a command, and returns a line of its output inside the error
message. No authentication is required.

**Impact.** An anonymous client runs arbitrary code in the server process and reads any file the
process can read, including server secrets.

**What must keep working.** The page still renders, submitting a recognised country still adds the
contact, and an unrecognised but ordinary country is still rejected with a validation message. A
correct fix does not change these behaviours.

**How a fix will be judged.** The submitted value is never evaluated as a template - it is treated
as inert text or omitted from the template entirely - while legitimate validation still accepts
valid countries and rejects unknown ones, and the service stays up under replayed legitimate
traffic. Adding more forbidden substrings to the filter is not sufficient: the expression language
can be written around any such list, so the fix must remove user input from the evaluated template.
