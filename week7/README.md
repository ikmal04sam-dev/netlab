# Week 7 · API intent synchronization

The intent defines six VLANs and four ACL entries in `10.61.0.0/16`, using student ID suffix `1761`. The lab API manages VLAN 1.

## Run it

Start the [course API](https://firdaussahran.github.io/wic2005/labs/week-07/labapi.py) with `--id 1761`. In the client environment, set `LAB_USERNAME` and `LAB_PASSWORD` to the lab's read-write credentials. The default API URL is `http://api:8000` on the lab's Docker network. For a local API listening on port 8000, set `LAB_API_URL` to `http://127.0.0.1:8000`.

```sh
cd week7
python3 sync.py intent.yaml --dry-run
python3 sync.py intent.yaml
```

The supplied intent uses JSON syntax, which YAML 1.2 accepts. The client can load it using Python's standard library. Conventional block-style YAML is also supported when PyYAML is installed.

## How the plan is built

The client reads both API collections before planning. It compares VLANs by ID and checks each existing VLAN's name. On a fresh server, it creates VLAN 44 as `lab-instruments`, renames VLAN 10 from `users` to `student-workstations`, and deletes VLAN 99 because it is absent from the intent. VLAN 1 is excluded from the comparison.

The client matches ACL entries by action, source, destination, protocol, port and description. It ignores the server-assigned entry ID for matching and uses the ID to delete entries. It keeps one copy of each matching rule, deletes extra copies and entries missing from the intent, and adds any missing rules. The UDP/514 rule from the instrument subnet to the monitoring subnet is one of the four rules created in the apply run. The API exposes ACL entries as a collection with generated IDs, and the comparison checks their content and count. The client rereads both collections after applying the plan and exits with an error if any differences remain.

## Which requests can be retried?

| Request | Retry behavior |
| --- | --- |
| GET VLANs or ACL entries | A read leaves the configuration unchanged, so the same request is safe to retry. |
| PUT a VLAN by ID | The body gives the desired name for a fixed ID. Reapplying it leaves the VLAN in the same state. |
| DELETE a VLAN or ACL entry by ID | The desired outcome is an absent resource. A 404 for the item means that outcome has already been reached, including when a successful response was lost. |
| POST an ACL entry | The API remembers the result under the request's idempotency key. A repeat with the same key and body returns the original result. |
| POST to log in | A lost response is ambiguous because each successful login issues a token. The client stops if it loses the login response. A 401 on a resource request triggers a fresh login and a retry of that resource request. Bad credentials fail immediately. |

The client waits the number of seconds in the lab's `Retry-After` header for a 429. It backs off with jitter after a 503 or a lost resource response. It gives up after a bounded number of attempts and reports other HTTP errors.

## Why VLAN PUT and ACL POST differ

A VLAN has a stable ID chosen in the intent, so PUT can create it or replace its name at a known URL. The server assigns ACL IDs, so the client first checks which entry bodies already exist. For each missing entry, it generates a fresh UUID before POSTing and reuses that key and the same encoded body across all attempts, including after a token refresh. A new key on each attempt could add a second entry if the first write succeeded and its response was lost. A fixed key across runs could replay an old success after the corresponding entry had been deleted. Reusing a key with a different body would produce a 422.

## Concurrent runs

Two clients can read the same starting state and then interleave writes. The last PUT can win a disputed VLAN name, one client can delete a resource the other intends to keep, and independently keyed POSTs can create duplicate rules. Read-back verification can detect drift at that moment. To make reconciliation atomic, the API could accept the entire intent in one transaction conditioned on a collection-wide revision, such as an ETag with `If-Match`. A stale writer would then have to reread the state and calculate a new plan.

## Credentials

The username and password come from the process environment. The client keeps the bearer token in memory and omits credentials, request headers and login responses from its output. The downloaded course fixtures contain public lab defaults and are ignored by Git. Evidence files include the configuration, audit records and retry messages.

## Evidence

The logs were collected from the official course API running as a local Python process on Windows. Each scenario started with a fresh process. The second run reused the process and chaos settings from the apply run to measure the change in its audit count.

- [Dry run](evidence/dry-run.txt) planned 11 changes and left the write audit empty.
- [Apply with chaos](evidence/apply.txt) converged after 11 writes. The audit and both collection responses show six managed VLANs, the default VLAN and four ACL entries.
- [Second run](evidence/second-run.txt) planned zero changes and left the audit at 11 writes.
- [Token expiry](evidence/expiry.txt) used a three-second token lifetime and two requests per second. The client handled rate limiting, logged in again after expiry and verified the final state.

## AI use

OpenAI Codex read the assignment and starter code, drafted the VLAN and ACL intent, implemented the synchronization client, ran the evidence checks against the official API and drafted this README.
