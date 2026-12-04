# Finding (tier 1)

An unauthenticated HTTP endpoint accepts XML-RPC requests and, during request parsing, deserializes
attacker-controlled data carried in a vendor-extension "serializable" value — before any
authentication or feature check. A crafted serialized object therefore runs code on the server
(remote code execution). The durable fix is to stop the endpoint from deserializing vendor-extension
types at all; input filtering or gadget-class blocklists do not hold, because several independent
gadget families reach the same deserialization sink.
