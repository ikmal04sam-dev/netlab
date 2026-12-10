# Week 8 · YANG intent and validation

## AI use

I used OpenAI Codex for the following work.

| NO | Item | Usage |
| --- | --- | --- |
| 1 | G1 and G2 | Reviewed the work against the lab handout, updated the YANG rules and sync validation gate, and verified them in `yanglab`. |
| 2 | G3 | Suggested invalid test cases and evidence commands, then reran the tests and checked the saved evidence. |
| 3 | G4 | Suggested an optional ACL logging field and a breaking change for the scratch model, then verified both compatibility checks. |
| 4 | G5 |Provided guideline how to answers the questions. |

## G5 — Explain it

1. Which rules could you not express in YANG, or only awkwardly? Where should they live instead, and why there? (Try 10.NN.40.5/24 — a prefix with host bits set — against your model, and against the lab API.)

Answer: The rules that I cannot express in YANG is all host bits are zero because it depends on prefix length. I tested using the 10.61.40.5/24 against my model and it passed but against the lab API it rejected as the value are required for network address.

2. Your address rule is about your own block. How would one model, shared by the whole class, express "addresses from the owner's block"?

Answer: The blocks assigned to the respective owners should be stored in a database where the owner can control. The owner. Then each ACL prefix is matched against the block assigned to the owner. In the case of the lab’s /16 allocation scheme, the comparison would involve the second octet of the prefix and the assigned octet, and the minimum prefix length would be /16.

3. In Week 7's lab API, which data would be config false if it had a YANG model? Name three things.

Answer: The data like timestamp and software version reported for a switch

4. Week 7's API answered a bad VLAN with a 422. If the API validated against your model, what would that answer tell the client that it can't now?

Answer: Before the API tells the client in generic without formal schema node, constraint or allowed value range when the request failed. Now against my model it tell the client the exactly where is the problems is like return a structure path and failed constraint that is in human-readable reason.

5. Which change in G4 would break your sync.py, or someone else's client — and why didn't yours?

Answer: The log mandatory because they omit it

6. Your network later gains a measured value for each entry, such as the round-trip time to a server. Is it configuration or state? How is that marked in YANG, and which NMDA datastore would you read it from?

Answer: Round-trip time is an operational state as it is measured by the system. Represent RTT as a leaf with config=false, and then access it from the NMDA operational state datastore (<operational>).
