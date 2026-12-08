# Search gateway: Consul + Consul Template + Nginx

Search instances register themselves in Consul (`CONSUL_URL`) with an HTTP check on
`/health/ready`. Consul Template writes the Nginx upstream with the instances whose
check is passing, and reloads Nginx. Tested with Consul 1.20.1, Consul Template 0.39.1
and Nginx 1.26.2.

| Route | Exposed by the gateway | Backend path |
|---|---|---|
| `GET /search?q=...` | yes (port 8080) | same path, no translation |
| `GET /books/{id}` | yes | same path |
| `GET /health/ready`, `/health/live` | **no** (404) | checked by Consul directly on each Search |

* Retries: a request is retried once on another Search on connection error, timeout
  or HTTP 503 (`proxy_next_upstream error timeout http_503`).
* `logs/gateway.log`: one line per request with `msec`, `req` (X-Request-Id), `upstream`
  and `upstream_status` (a retry shows as `"503, 200"`), `backend` (X-Backend-Id) and
  `version` (X-Index-Version).

## Files

* `nginx.conf`: gateway on port 8080.
* `search-upstream.ctmpl`: template for the upstream (generated `search-upstream.conf`
  is not committed).
* `consul-template.hcl`: renders the template and runs `nginx -s reload`.

## Run on one machine (development)

Consul, consul-template and nginx on the PATH. From this folder (`deploy/gateway`):

```
consul agent -dev
mkdir logs temp
consul-template -config consul-template.hcl -once
nginx -p . -c nginx.conf
consul-template -config consul-template.hcl
```

Then start each Search with `CONSUL_URL=http://127.0.0.1:8500` and
`SEARCH_ADVERTISE_HOST` (required with `CONSUL_URL`; `127.0.0.1` on one machine).
Search refuses to start without it instead of guessing: on Linux the host name often
resolves to `127.0.1.1`, an address no other machine can reach.

Stop: `nginx -p . -c nginx.conf -s stop`, then Ctrl+C in the other windows.

## Lab (several machines), as used in the experiments

Consul, Consul Template and Nginx run only on the gateway machine, each in its own window and
with all three on the PATH. `consul agent -server` failed on the lab accounts ("Access is
denied"), so the lab used one agent in `-dev` mode, reachable from the other machines:

```
# window 1
consul agent -dev -bind <gateway-ip> -client 0.0.0.0 -ui
# window 2, from deploy\gateway
New-Item -ItemType Directory -Force logs, temp
consul-template -config consul-template.hcl -once   # the nginx reload error is expected here
nginx -p . -c nginx.conf
# window 3, from deploy\gateway
consul-template -config consul-template.hcl
```

* Consul Template exits (code 14) if Nginx is not running, and Nginx does not start without
  the `logs` and `temp` folders, hence the order.
* Start Nginx only once: with two Nginx masters, one kept serving an empty upstream.
* Each Search registers directly with the agent on the gateway
  (`CONSUL_URL=http://<gateway-ip>:8500`) and sets `SEARCH_ADVERTISE_HOST` to its own IP.

A production setup would run a Consul server cluster and one client agent per worker machine
(`consul agent -data-dir consul-data -bind <worker-ip> -retry-join <gateway-ip>`), with each
Search registering with its local agent.

Consul and Nginx are supporting infrastructure, not application workers: if the gateway
machine fails, the public API is down even if every Search is healthy.