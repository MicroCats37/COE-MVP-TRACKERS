# API reference — Temporary COE API

Every HTTP route of the service and the realtime WebSocket, in one place.

FastAPI publishes the HTTP routes in OpenAPI (`/openapi.json`, `/docs`,
`/redoc`), but **the WebSocket is not in OpenAPI** — a route of WebSocket is
not a path operation, so it never reaches the schema. This reference is the
only place that describes `/api/v1/ws/alerts`.

Everything below was read from the source of `zzz-back` and captured from a
running instance of the service: the routes of `app/api/`, the presenters of
`app/presentation/` and the adapters of `app/adapters/`. No contract here is
guessed.

## Quick path

1. **Base URL** — `http://127.0.0.1:8000` locally, `http://localhost:8000`
   with Docker. The domain routes live under `API_PREFIX` (default `/api/v1`);
   `/health` lives outside of it.
2. **Check the process** — `curl http://127.0.0.1:8000/health`.
3. **Read the state** — `GET /api/v1/trackers`, `GET /api/v1/alerts`.
4. **Listen to the live channel** — `ws://127.0.0.1:8000/api/v1/ws/alerts`
   (the server only sends).

Then read what you need:

| I want to know | Go to |
| -------------- | ----- |
| The shape of every answer | [The envelope](#the-envelope) |
| The list of the routes | [Route index](#route-index) |
| The parameters of a route | [HTTP routes](#http-routes) |
| The live channel | [The WebSocket](#the-websocket-channel) |
| The incidents and their alerts | [`incidents.md`](incidents.md) — the contract for the consumers |
| Why an answer is empty or null | [Data semantics and traps](#data-semantics-and-traps) |
| Why it is broken right now | [Operational caveats](#operational-caveats) |

## Base URL and configuration

| What | Value | Where it comes from |
| ---- | ----- | -------------------- |
| Local base URL | `http://127.0.0.1:8000` | `HOST` (default `127.0.0.1`), `PORT` (default `8000`) |
| Docker base URL | `http://localhost:${COE_PORT:-8000}` | `compose.yaml` |
| Prefix of the domain routes | `/api/v1` | `API_PREFIX` — may be empty, then the routes mount at the root |
| Health | `GET /health` | outside of the prefix, always |
| Interactive docs (Swagger UI) | `/docs` | built in |
| Interactive docs (ReDoc) | `/redoc` | built in |
| The OpenAPI document | `/openapi.json` | built in |
| The realtime channel | `{API_PREFIX}/ws/alerts` | **not** in the OpenAPI document |
| CORS | only the origins of `CORS_ALLOWED_ORIGINS` | `GET`, `POST`, `OPTIONS`; no credentials |

Every route of the service is a **read**, with **one** exception:
`POST /api/v1/incidents/{id}/handle` marks an incident as attended by the
operator. The context of the COE is written by the seed command, the
telemetry is written by the deployment and the handling of an incident is
written by the operator.

## The envelope

Every answer of every HTTP route carries the same envelope.

**Success** — `success` is always `true` and `data` is always present:

```json
{ "success": true, "data": { "id": "..." } }
```

**Failure** — `success` is `false`, `data` is `null` and `error` describes the
failure:

```json
{
  "success": false,
  "data": null,
  "error": { "code": "NOT_FOUND", "message": "There is no tracker with the dev_eui AABBCCDDEEFF9999." }
}
```

`error.details` is **absent** when the failure has nothing else to say. When it
is present, it carries the fields that broke:

| Shape of `details` | When |
| ------------------ | ---- |
| `{ "unknown": ["search"], "allowed": ["fields", "from", ...] }` | a query parameter that the route does not declare |
| `{ "query.limit": ["Input should be greater than or equal to 1"] }` | a parameter that failed the validation of the framework |

### The codes of the failures

| `error.code` | Status | When |
| ------------ | ------ | ---- |
| `VALIDATION_ERROR` | 422 | an unknown query parameter, a parameter out of its bounds, a mode that does not exist, a datetime that cannot be read, a window that is not a window, an identity that is not a valid one |
| `NOT_FOUND` | 404 | a tracker that the registry does not know, or a route that does not exist (`"message": "Not Found"`) |
| `UPSTREAM_UNAVAILABLE` | 502 | InfluxDB did not answer the query of the telemetry. `details.error` carries the failure of the client with the token of the deployment taken out |
| `INTERNAL_ERROR` | 500 | an unexpected failure. The message is not described to the consumer; the log of the process keeps it |
| `CONFLICT` | 409 | not produced by any route today |
| `UNAUTHORIZED` | 401 / 403 | not produced today — **the service does not authenticate any route**, and the route that writes is one of them |
| `METHOD_NOT_ALLOWED` | 405 | a wrong method on a known path |
| `HTTP_ERROR` | other | any other status that the framework raises |

## Route index

Every route is a `GET`. The prefix `/api/v1` is `API_PREFIX` and may be empty.

| Route | What it answers | Source |
| ----- | --------------- | ------ |
| `GET /health` | The identity and the environment of the process | none — it touches no storage |
| `GET /api/v1/trackers` | The **active** trackers of the fleet | PostgreSQL |
| `GET /api/v1/trackers/{dev_eui}` | The tracker, the people that carry it, its last known position | PostgreSQL + InfluxDB |
| `GET /api/v1/trackers/{dev_eui}/history` | The history of a tracker, in `series` or in `raw` | InfluxDB |
| `GET /api/v1/trackers/{dev_eui}/last-value` | The last value of one field | InfluxDB |
| `GET /api/v1/trackers/{dev_eui}/last-values` | The last values of several fields | InfluxDB |
| `GET /api/v1/descriptors` | The catalog of the fields of the schema of the telemetry | The configuration of the deployment |
| `GET /api/v1/alerts` | The history of the alerts | PostgreSQL |
| `GET /api/v1/incidents` | The history of the **incidents** — the grouped alerts | PostgreSQL |
| `GET /api/v1/incidents/{id}` | One incident, with the alerts that describe it | PostgreSQL |
| `POST /api/v1/incidents/{id}/handle` | Marks an incident as attended by the operator | PostgreSQL |
| `GET /api/v1/geofences` | The geofences with their geometry | PostgreSQL |
| `WS /api/v1/ws/alerts` | The live alerts, the incidents and the refreshes of the trackers | [not in OpenAPI](#the-websocket-channel) |

## HTTP routes

### `GET /health`

The probe of the process: it answers whether the service is alive and how it is
configured. It touches **nothing** — no database, no telemetry. A probe that
depends on a dependency reports the state of the dependency, not the state of
the service.

No query parameters.

```bash
curl -s http://127.0.0.1:8000/health
```

```json
{
  "success": true,
  "data": {
    "status": "ok",
    "service": "temporary-coe-api",
    "environment": "development",
    "version": "0.1.0"
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `status` | always `ok` |
| `service` | `APP_NAME` |
| `environment` | `development`, `test` or `production` |
| `version` | the version of the service |

**Failures**: none while the process is up. A configuration that is invalid
stops the process **before** it accepts a request, with a message that names
the variable that is missing.

### `GET /api/v1/trackers`

The **active** trackers of the fleet — the ones the console shows. An inactive
tracker is not part of the answer: its history and its alerts are still there,
but it is not offered as one of the active ones.

No query parameters. A parameter that the route does not declare is **ignored**
here (see [the whitelist](#the-whitelist-of-the-query)).

```bash
curl -s http://127.0.0.1:8000/api/v1/trackers
```

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "devEui": "AABBCCDDEEFF0011",
      "name": "Tracker Uno",
      "isActive": true,
      "createdAt": "2026-11-27T17:34:52.000Z",
      "updatedAt": "2026-11-27T17:34:52.000Z",
      "lastPosition": {
        "devEui": "aabbccddeeff0011",
        "latitude": -12.09061,
        "longitude": -77.04731,
        "altitude": 2470.5,
        "isGatewayLocation": false,
        "at": "2026-11-27T09:50:00.000Z",
        "status": "online",
        "lastValueAt": "2026-11-27T09:50:00.000Z",
        "ageSeconds": 12
      }
    }
  ]
}
```

| Field | What it holds |
| ----- | ------------- |
| `id` | the identifier of the row of the registry |
| `devEui` | the identity of the tracker, **upper case** (see [the identity](#the-identity-of-a-tracker)) |
| `name` | the name of the tracker, `null` when it has none |
| `isActive` | whether it is part of the fleet |
| `createdAt`, `updatedAt` | instants in UTC, ISO 8601 with `Z` |
| `lastPosition` | the last known position of the tracker with its status, `null` when it never reported one |

**The status of a tracker**: the `status` is `online` while the tracker is
delivering values and `offline` when the last value that it delivered is
late. The threshold is `TRACKER_OFFLINE_AFTER_SECONDS` (600 s — ten minutes
— by default) and it is a **limit**: a value that is exactly that late is
already late.

The status is measured against the last value that the tracker **delivered**
and not against the instant of the position: the position that the tracker
measured with its own GNSS can be days old while the tracker keeps talking.
`lastValueAt` and `ageSeconds` say how late the last value is.

**Failures**: `422` only for a malformed request; `502` when the database does
not answer.

### `GET /api/v1/trackers/{dev_eui}`

The detail of one tracker: the registry, the people that carry it and its last
known position.

| Parameter | Where | Type | Required | Notes |
| --------- | ----- | ---- | -------- | ----- |
| `dev_eui` | path | string | yes | the identity of the tracker, in any case and with or without `-`/`:` |

The assignments of the answer are the **open** ones: an assignment that was
closed carries `unassignedAt` and does not appear here.

```bash
curl -s http://127.0.0.1:8000/api/v1/trackers/AABBCCDDEEFF0011
```

```json
{
  "success": true,
  "data": {
    "tracker": {
      "id": 1,
      "devEui": "AABBCCDDEEFF0011",
      "name": "Tracker Uno",
      "isActive": true,
      "createdAt": "2026-11-27T17:34:52.000Z",
      "updatedAt": "2026-11-27T17:34:52.000Z"
    },
    "assignments": [
      {
        "id": 1,
        "role": "operadora",
        "assignedAt": "2026-11-27T17:34:52.000Z",
        "unassignedAt": null,
        "person": {
          "id": 1,
          "fullName": "Ana Perez",
          "email": "ana@example.org",
          "phone": null
        }
      }
    ],
    "lastPosition": {
      "devEui": "aabbccddeeff0011",
      "latitude": -12.09061,
      "longitude": -77.04731,
      "altitude": 2470.5,
      "isGatewayLocation": false,
      "at": "2026-11-27T09:50:00.000Z",
      "status": "online",
      "lastValueAt": "2026-11-27T09:50:00.000Z",
      "ageSeconds": 12
    }
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `assignments[].person` | the person, or `null` when the registry does not know it — the assignment travels anyway |
| `assignments[].role` | the role of the person, `null` when it has none |
| `lastPosition` | the last known position, or `null` when the tracker never reported the two coordinates |
| `lastPosition.devEui` | **lower case** — it comes from the telemetry, not from the registry |
| `lastPosition.isGatewayLocation` | `true` when the position came from a gateway and not from the GNSS of the tracker |
| `lastPosition.status` | `online` while the tracker is delivering values, `offline` when the last one is late |
| `lastPosition.lastValueAt` | the instant of the last value that the tracker delivered |
| `lastPosition.ageSeconds` | how late that last value is, in seconds |

**Whose position it is**: the position that the **tracker** measured with its
own GNSS is the one that the route answers with, and the position of the
**gateway** is the fallback. A gateway measures where **it** heard the
tracker, not where the subject is, so it is the answer only when the tracker
got no fix of its own. Both are read in the window of
`INFLUX_POSITION_LOOKBACK_HOURS` (8640 h — 360 days — by default).

> The flag of the deployment does not say that a position is there: a tracker
> whose GNSS failed **and** whose gateway said nothing carries the flag of the
> tracker without any coordinate. The service asks for the instant that
> carries the flag **and** the two coordinates, so such an instant is not a
> position and it does not hide the fix that came before it.

**Two instants, two questions**: the `at` is the instant of the **position**
and the `lastValueAt` is the instant of the last **delivery**. They are not
the same and they do not have to be: a tracker that got a fix an hour ago
and keeps reporting every minute has a position from an hour ago and a
delivery from a minute ago.

**Failures**:

| Status | When |
| ------ | ---- |
| `404` `NOT_FOUND` | the registry does not know that tracker: `"There is no tracker with the dev_eui AABBCCDDEEFF9999."` |
| `502` `UPSTREAM_UNAVAILABLE` | InfluxDB did not answer the position. The tracker itself is still answered |

### `GET /api/v1/trackers/{dev_eui}/history`

The history of one tracker, in the shape that the request asks for. This is the
route with the most parameters; read the table before you call it.

| Parameter | Where | Type | Default | Bounds / allowed values |
| --------- | ----- | ---- | ------- | ----------------------- |
| `dev_eui` | path | string | — | required |
| `from` | query | ISO 8601 datetime | `to − 24h` | the lower bound of the **closed** window. A value without a zone is read as UTC |
| `to` | query | ISO 8601 datetime | now | the upper bound of the window |
| `mode` | query | string | `series` | exactly `series` or `raw` — case sensitive |
| `fields` | query | string, repeatable | every field | the fields the answer holds |
| `limit` | query | integer | `100` | `≥ 1` and `≤ 1000` (`INFLUX_HISTORY_MAX_LIMIT`) |
| `offset` | query | integer | `0` | `≥ 0` |
| `includeEvents` | query | boolean | `true` | whether the structured events of the page are read |

**The two shapes.** The `mode` is a discriminator: the answer never holds the
shape that the mode does not declare.

| `mode` | The answer holds |
| ------ | ---------------- |
| `series` | `points`: one object per instant, with the fields that were measured in it |
| `raw` | `rows`: the rows of the storage, one per field, with its measurement and its tags |

```bash
curl -s "http://127.0.0.1:8000/api/v1/trackers/AABBCCDDEEFF0011/history?from=2026-11-27T00:00:00Z&to=2026-11-28T00:00:00Z&mode=series&limit=2"
```

```json
{
  "success": true,
  "data": {
    "mode": "series",
    "points": [
      {
        "at": "2026-11-27T10:00:00.000Z",
        "values": {
          "latitude": -12.09074,
          "longitude": -77.04749,
          "altitude": 2470.5,
          "battery": 85.0,
          "is_gateway_location": 0.0
        }
      },
      {
        "at": "2026-11-27T10:10:00.000Z",
        "values": {
          "latitude": -12.09066,
          "longitude": -77.0474,
          "altitude": 2470.5,
          "battery": 84.0
        }
      }
    ],
    "events": [
      {
        "at": "2026-11-27T10:12:00.000Z",
        "eventId": 7,
        "name": "SOS event.",
        "type": "sos",
        "values": { "latitude": -12.0907, "longitude": -77.04742, "battery": 84.0 },
        "tags": { "devEui": "aabbccddeeff0011", "deviceName": "COE T-1000 A (1)", "eventType": "sos" }
      }
    ],
    "limit": 2,
    "offset": 0
  }
}
```

The raw mode of the same window:

```json
{
  "success": true,
  "data": {
    "mode": "raw",
    "rows": [
      {
        "at": "2026-11-27T10:00:00.000Z",
        "measurement": "Geolocalizadores_LoRa",
        "field": "latitude",
        "value": -12.09074,
        "tags": { "devEui": "aabbccddeeff0011", "deviceName": "COE T-1000 A (1)" }
      }
    ],
    "events": [],
    "limit": 2,
    "offset": 0
  }
}
```

**Failures**:

| Status | `error.message` | When |
| ------ | --------------- | ---- |
| `422` | `The query carries parameters that the route does not declare: <names>.` | a parameter that is not in the table above |
| `422` | `The request does not carry a valid payload.` | `limit < 1`, `offset < 0`, a `mode` that is not `series`/`raw`, a `from`/`to` that is not a datetime |
| `422` | `The window of the history ends before it starts.` | `from ≥ to` |
| `422` | `The limit of the history cannot be greater than 1000.` | `limit` above the ceiling of the service |
| `502` | `InfluxDB did not answer the query of the telemetry.` | the storage did not answer |

**Traps of this route**:

- The pagination is a window of **instants**, the oldest first: the first
  `limit` instants after `offset`. An empty page is not "there is no data" —
  read the next page with `offset += limit`.
- The `events` belong to the **page**, not to the whole range: they are the
  events that happened between the first and the last instant of the page that
  was returned. A page without instants has no events, even when the range
  holds some. They are capped at 500.
- A point carries **only the fields that were measured** in that instant. A
  key that is missing means "not reported", not "null".
- The route does **not** check the registry: the history of a tracker that the
  registry does not know answers `200` with an empty page.

### `GET /api/v1/trackers/{dev_eui}/last-value`

The last value of **one** field of a tracker, with the type of the value and
the instant of the measurement.

| Parameter | Where | Type | Required | Notes |
| --------- | ----- | ---- | -------- | ----- |
| `dev_eui` | path | string | yes | the identity of the tracker |
| `field` | query | string | **yes** | the key of the field: letters, digits, `_`, `.` and `-`, between 1 and 64 characters |

```bash
curl -s "http://127.0.0.1:8000/api/v1/trackers/AABBCCDDEEFF0011/last-value?field=battery"
```

```json
{
  "success": true,
  "data": {
    "schemaRef": "Geolocalizadores_LoRa",
    "fieldKey": "battery",
    "valueType": "number",
    "value": 84.0,
    "at": "2026-11-27T10:20:00.000Z"
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `schemaRef` | the measurement the value comes from — the reference of the schema of the deployment |
| `fieldKey` | the key of the field |
| `valueType` | `number`, `string`, `boolean`, `null` or `unknown` |
| `value` | the value, `null` when it was never measured |
| `at` | the instant of the measurement, `null` when there is no value |

**A field that was never measured answers `200`** with `valueType: "null"`,
`value: null` and `at: null` — the service does not answer with a value of the
past and pretend that it is the last one.

**Failures**: `422` when the `field` is missing (`"Field required"`), when it
does not match the pattern (`"The key of the field is not a valid one."`), or
when the query carries a parameter that the route does not declare; `502` when
InfluxDB did not answer.

### `GET /api/v1/trackers/{dev_eui}/last-values`

The last values of several fields of a tracker. The answer is **always an
array** — it is never folded into an object.

| Parameter | Where | Type | Default | Notes |
| --------- | ----- | ---- | ------- | ----- |
| `dev_eui` | path | string | — | required |
| `field` | query | string, repeatable | the five fields of the catalog | the keys of the fields. The answer holds one entry per requested field, in the order of the request |

Without `field`, the route asks for the fields of the
[descriptor catalog](#get-apiv1descriptors): `latitude`, `longitude`,
`altitude`, `battery`, `is_gateway_location` — the names of the deployment.

```bash
curl -s "http://127.0.0.1:8000/api/v1/trackers/AABBCCDDEEFF0011/last-values?field=battery&field=latitude"
```

```json
{
  "success": true,
  "data": [
    {
      "schemaRef": "Geolocalizadores_LoRa",
      "fieldKey": "battery",
      "valueType": "number",
      "value": 84.0,
      "at": "2026-11-27T10:20:00.000Z"
    },
    {
      "schemaRef": "Geolocalizadores_LoRa",
      "fieldKey": "latitude",
      "valueType": "number",
      "value": -12.09066,
      "at": "2026-11-27T10:20:00.000Z"
    }
  ]
}
```

**Failures**: `422` for a parameter that the route does not declare; `502` when
InfluxDB did not answer.

### `GET /api/v1/descriptors`

The catalog of the fields of the schema of the telemetry: the label, the unit
and the rendering of every field that the deployment writes. The catalog
travels **apart** from the values — a point of a history never carries a label.

No query parameters.

```bash
curl -s http://127.0.0.1:8000/api/v1/descriptors
```

```json
{
  "success": true,
  "data": {
    "schemaRef": "Geolocalizadores_LoRa",
    "fields": [
      { "fieldKey": "latitude", "valueType": "number", "label": "Latitude", "unit": "°", "rendering": "coordinate" },
      { "fieldKey": "longitude", "valueType": "number", "label": "Longitude", "unit": "°", "rendering": "coordinate" },
      { "fieldKey": "altitude", "valueType": "number", "label": "Altitude", "unit": "m", "rendering": "number" },
      { "fieldKey": "battery", "valueType": "number", "label": "Battery", "unit": "%", "rendering": "number" },
      { "fieldKey": "is_gateway_location", "valueType": "boolean", "label": "Position from gateway", "unit": null, "rendering": "flag" }
    ]
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `schemaRef` | the measurement that holds the telemetry |
| `fields[].valueType` | `number` or `boolean` |
| `fields[].rendering` | `coordinate`, `number` or `flag` — how a console draws the value |
| `fields[].unit` | `null` when the value has no unit |

The keys of the fields are the names of the **deployment** (`INFLUX_SCHEMA_*`),
so the catalog describes the fields that the storage really holds.

### `GET /api/v1/alerts`

The history of the alerts that were **persisted**, the most recent first. The
alerts live in the database of the registry, not in InfluxDB.

| Parameter | Where | Type | Default | Bounds |
| --------- | ----- | ---- | ------- | ------ |
| `devEui` | query | string | every tracker | the identity of the tracker. **The name of this parameter is camelCase** |
| `limit` | query | integer | `100` | `≥ 1` and `≤ 500` |

```bash
curl -s "http://127.0.0.1:8000/api/v1/alerts?devEui=AABBCCDDEEFF0011&limit=10"
```

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "devEui": "AABBCCDDEEFF0011",
      "trackerId": null,
      "eventType": "sos",
      "severity": "critical",
      "message": "SOS",
      "occurredAt": "2026-11-27T10:12:00.000Z",
      "latitude": -12.0907,
      "longitude": -77.04742,
      "geofenceId": null,
      "data": null
    }
  ]
}
```

| Field | What it holds |
| ----- | ------------- |
| `trackerId` | the tracker of the registry, `null` when the registry does not know the identity |
| `severity`, `message` | `null` when the event carried none |
| `latitude`, `longitude` | `null` when the event carried no coordinates — never `0` |
| `geofenceId` | the fence that holds the event, `null` when the event was not in any of them |
| `incidentId` | the incident that the alert belongs to, `null` when it belongs to none. See [`incidents.md`](incidents.md) |
| `data` | the payload of the registration: the structured `events`, the `positionSource` and the `lastKnownPosition`. `null` for an alert that was not registered by the service |

**Failures**: `422` for a parameter that the route does not declare (`dev_eui`
in snake case is refused: the name is `devEui`) and for a `limit` outside of
`1…500`.

### `GET /api/v1/incidents`

The history of the **incidents** — the grouped alerts — the most recent first.

An incident is not an alert. A tracker that presses the SOS button keeps
reporting it every minute, and the deployment persists an alert for every one
of those reports. The operator does not face three emergencies: the operator
faces **one** emergency that was reported three times. The incident is that
one emergency, and it **carries** the alerts that describe it.

| Parameter | Where | Type | Default | Bounds |
| --------- | ----- | ---- | ------- | ------ |
| `devEui` | query | string | every tracker | the identity of the tracker. **The name of this parameter is camelCase** |
| `limit` | query | integer | `100` | `≥ 1` and `≤ 500` |
| `status` | query | string | `all` | `all`, `open` or `closed` |

```bash
curl -s "http://127.0.0.1:8000/api/v1/incidents?status=open"
```

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "devEui": "AABBCCDDEEFF0011",
      "trackerId": 1,
      "eventType": "sos",
      "severity": "critical",
      "message": "SOS event.",
      "status": "open",
      "occurrences": 3,
      "confirmed": true,
      "firstOccurredAt": "2026-11-27T10:12:00.000Z",
      "lastOccurredAt": "2026-11-27T10:14:00.000Z",
      "confirmedAt": "2026-11-27T10:14:00.000Z",
      "closedAt": null,
      "latitude": -12.0899,
      "longitude": -76.9932,
      "positionSource": "event",
      "lastKnownPosition": null,
      "geofenceId": null,
      "alerts": [
        {
          "id": 1,
          "devEui": "AABBCCDDEEFF0011",
          "eventType": "sos",
          "severity": "critical",
          "message": "SOS event.",
          "occurredAt": "2026-11-27T10:12:00.000Z",
          "latitude": -12.0907,
          "longitude": -77.04742,
          "geofenceId": null
        }
      ],
      "data": null
    }
  ]
}
```

| Field | What it holds |
| ----- | ------------- |
| `status` | `open` while the alarm is still reported, `closed` when it stopped |
| `occurrences` | how many reports the incident holds. **There is no maximum**: an alarm that never stops is one incident that keeps growing |
| `confirmed` | `true` when the incident reached the threshold of the configuration. The threshold tells a sustained emergency from a single report |
| `firstOccurredAt`, `lastOccurredAt` | the span of the incident |
| `confirmedAt` | the instant the incident reached the threshold, `null` while it did not |
| `closedAt` | the instant the incident was closed, `null` while it is open |
| `handled` | `true` when the operator took the incident |
| `handledAt` | the instant in which the operator took it, `null` while nobody attended it |
| `latitude`, `longitude` | the position of the **last** report — where the subject is now. `null` when no report carried coordinates |
| `positionSource` | where the position comes from: `event` (the report measured it), `last_known` (the last known position of the tracker, older than the emergency) or `unknown` |
| `lastKnownPosition` | the last known position of the tracker, with its `at` and its `ageSeconds`. It is the position of an incident whose report carried no coordinates: an emergency without a place is an emergency that nobody can answer |
| `alerts` | the evidence of the incident: the reports that describe it, in the order they happened |

**The grouping rule**:

- the incident opens with the **first** report of its kind. A single SOS that
  is never repeated is still an emergency that the operator sees;
- the reports of the same tracker and of the same kind of event that arrive
  inside the **window** (`INCIDENT_WINDOW_SECONDS`, 300 s by default) belong to
  the same incident;
- the incident is **confirmed** at the threshold (`INCIDENT_CONFIRMATION_THRESHOLD`,
  3 by default);
- the incident is **closed** when the next report of the tracker arrives
  **without** the alarm. The tracker reports every minute, so the silence of
  the alarm is told by the reports that arrive without it.

**Where the link lives**: the alert carries the `incident_id` of its incident
and the incident does **not** keep a copy of its alerts. The evidence is read
from the alerts that point at the incident, so the incident and its alerts can
never say different things about the same report. The incident is
**optional**: an alert that belongs to none carries a null `incident_id`.

The alerts are **not** lost: `GET /api/v1/alerts` still answers with the raw
trail.

**Failures**: `422` for a parameter that the route does not declare and for a
`status` that is not one of `all`, `open` or `closed`.

### `GET /api/v1/incidents/{id}`

One incident, with the alerts that describe it. It is the read that comes
**before** the handling: the consumer reads the emergency and its evidence
and then marks it as attended.

No query parameters.

```bash
curl -s "http://127.0.0.1:8000/api/v1/incidents/1"
```

The answer is the **same shape** that `GET /api/v1/incidents` answers with,
for one incident.

**Failures**: `404` for an incident that the registry does not know.

### `POST /api/v1/incidents/{id}/handle`

Marks an incident as **attended** by the operator. It is the only route of
the service that writes.

The step is **idempotent**: an incident that was already attended keeps the
instant in which it was, because the moment in which the operator took it is
the one that matters.

No query parameters and **no body**: the route takes the identifier of the
incident in the path and nothing else.

```bash
curl -s -X POST "http://127.0.0.1:8000/api/v1/incidents/1/handle"
```

The answer is the **same shape** that `GET /api/v1/incidents` answers with,
for that incident, with `handled` in `true` and `handledAt` in the instant of
the handling.

The channel publishes `incident.handled` when the handling happens, so the
consoles that listen see it without asking for it.

**Failures**: `404` for an incident that the registry does not know.

> **The route is not authenticated.** The service does not authenticate any
> route — not this one and not the reads — so anybody who reaches the port
> of the deployment can mark an incident as attended. The deployment of the
> COE lives in a private network and behind the reverse proxy that
> authenticates the client; keep it that way.

### `GET /api/v1/geofences`

The geofences of the COE with the geometry they carry. The geometry travels as
it is stored: a GeoJSON geometry, translated exactly once — by the importer
that read it from the file of the deployment.

No query parameters.

```bash
curl -s http://127.0.0.1:8000/api/v1/geofences
```

```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "name": "Zona Centro",
      "description": null,
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[-77.05, -12.09], [-77.04, -12.09], [-77.04, -12.08], [-77.05, -12.09]]]
      },
      "createdAt": "2026-11-27T17:34:52.000Z",
      "updatedAt": "2026-11-27T17:34:52.000Z"
    }
  ]
}
```

**Failures**: `422` only for a malformed request; `502` when the database does
not answer.

## The whitelist of the query

Four routes treat the query as a **whitelist**: a parameter that the route does
not declare is **refused** with a `422`, exactly like the platform of Nest
refuses it.

| Route | The parameters it accepts |
| ----- | ------------------------- |
| `GET /api/v1/trackers/{dev_eui}/history` | `from`, `to`, `mode`, `fields`, `limit`, `offset`, `includeEvents` |
| `GET /api/v1/trackers/{dev_eui}/last-value` | `field` |
| `GET /api/v1/trackers/{dev_eui}/last-values` | `field` |
| `GET /api/v1/alerts` | `devEui`, `limit` |
| `GET /api/v1/incidents` | `devEui`, `limit`, `status` |
| `GET /api/v1/incidents/{id}` | none |
| `POST /api/v1/incidents/{id}/handle` | none |

The other routes — `/health`, `/trackers`, `/trackers/{dev_eui}`,
`/descriptors`, `/geofences` — **ignore** the parameters they do not declare.

The refusal names the parameters that were refused and the ones that are
allowed:

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "The query carries parameters that the route does not declare: search.",
    "details": { "unknown": ["search"], "allowed": ["fields", "from", "includeEvents", "limit", "mode", "offset", "to"] }
  }
}
```

## The WebSocket channel

The channel of the alerts lives at `{API_PREFIX}/ws/alerts` — `/api/v1/ws/alerts`
by default. It is the one surface of the service that **OpenAPI cannot
describe**: a route of WebSocket is not a path operation, so
`/api/v1/ws/alerts` never appears in `/openapi.json`, `/docs` or `/redoc`.

### The URL

The channel is mounted under the same prefix as the HTTP routes.

| The console is served from | The channel is |
| -------------------------- | ------------- |
| `http://127.0.0.1:8000` | `ws://127.0.0.1:8000/api/v1/ws/alerts` |
| `https://coe.example.org` | `wss://coe.example.org/api/v1/ws/alerts` |

Derive it from the origin of the page — never hardcode the prefix, because
`API_PREFIX` may be empty (then the channel is at `/ws/alerts`):

```js
const scheme = location.protocol === "https:" ? "wss:" : "ws:";
const channel = new WebSocket(`${scheme}//${location.host}/api/v1/ws/alerts`);
```

### The direction

**The server only sends.** The client writes nothing into the channel:

- there is **no subscription protocol**, no `subscribe` frame, no topic, no
  filter — the client receives every message of the channel;
- there is **no acknowledgement and no error frame** — whatever the client
  writes is read only to notice that the connection is closed, and it is
  ignored;
- the messages are **text frames** that carry a JSON document.

### There is no snapshot

> **The channel sends nothing when the connection opens.** No hello, no current
> state, no replay of what happened before. Fetch the state over HTTP first
> (`GET /api/v1/trackers`, `GET /api/v1/alerts`) and treat the channel as a
> stream of deltas.

The channel is **not a log**. An alert is persisted *before* it is published,
so an alert that was registered while your socket was down is in
`GET /api/v1/alerts` — it is not replayed on the channel. After a
reconnection, re-read the HTTP state: the messages of the outage are lost.

### The lifecycle and the reconnection

| Moment | What happens |
| ------ | ------------ |
| The client connects | the service accepts the connection and sends **nothing** |
| The service publishes | the message goes to every connection, one after the other; a connection that fails is dropped and the others still receive it |
| The client closes | the service drops the connection |
| The process dies | every connection dies |

The **client owns the reconnection**: the service never reconnects on your
behalf and it does not resume anything.

- Reconnect with a backoff (1s, 2s, 4s … capped at ~30s, with jitter) and
  re-read the HTTP state after every reconnection.
- The server pings the connection every **20 s** and closes it when the pong
  does not arrive within **20 s**. Those are the defaults of the server
  process (uvicorn); the service itself configures none. A client that does
  not answer the pings is dropped by the server — treat a closed socket as
  normal and reconnect.

### The messages

There are **four** kinds of message and the `type` field tells them apart:

| `type` | When it is published | What it carries |
| ------ | -------------------- | --------------- |
| `alert.created` | an alert was registered and persisted | the alert, with the context that the registration resolved |
| `incident.opened` | an alert opened an incident that did not exist | the incident, with the alerts that describe it |
| `incident.updated` | an alert grew an incident that was already open | the incident, with the alerts that describe it |
| `incident.handled` | the operator took the incident | the incident, with the alerts that describe it |
| `tracker.refreshed` | the deployment confirmed a persistence of the telemetry (a confirmation of MQTT) | the state of the tracker, as it was read from the storage |

Ignore a `type` that you do not know: the channel may carry more kinds later.

#### `alert.created`

```json
{
  "type": "alert.created",
  "alert": {
    "id": 1,
    "devEui": "AABBCCDDEEFF0011",
    "trackerId": 1,
    "eventType": "sos",
    "severity": "critical",
    "message": "SOS",
    "occurredAt": "2026-11-27T18:46:23.506Z",
    "latitude": -12.05,
    "longitude": -77.05,
    "geofenceId": 1,
    "geofenceName": "Zona Centro",
    "positionSource": "event",
    "lastKnownPosition": null,
    "events": [{ "eventId": 7, "name": "SOS event.", "type": "sos", "values": {} }]
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `latitude`, `longitude` | the position of the **event**, or `null` when the event carried none |
| `geofenceId`, `geofenceName` | the fence that holds the event, `null` when the event was not in any of them |
| `incidentId` | the incident that the alert belongs to, `null` when it belongs to none. It is the same identifier that the `incident.*` messages carry |
| `positionSource` | `event` when the event carried a position, `last_known` when the service fell back to the position of the tracker, `unknown` when there was none |
| `lastKnownPosition` | the last known position of the tracker, **apart** from the alert, with the instant and the age of the measure. `null` when there is none |
| `events` | the structured events of the decoder, **as they are**: an array that keeps its fields |

An event without coordinates travels with null coordinates, without a geofence
and with the last known position apart:

```json
{
  "latitude": null,
  "longitude": null,
  "geofenceId": null,
  "geofenceName": null,
  "positionSource": "last_known",
  "message": "The alert carries no GPS coordinates; the last known position is 8 hours old (2026-11-27T10:20:00.000Z).",
  "lastKnownPosition": {
    "latitude": -12.09066,
    "longitude": -77.0474,
    "at": "2026-11-27T10:20:00.000Z",
    "ageSeconds": 30383
  }
}
```

The message **never invents** a position and never invents a geofence.

#### `tracker.refreshed`

```json
{
  "type": "tracker.refreshed",
  "tracker": {
    "devEui": "AABBCCDDEEFF0011",
    "deviceName": "COE T-1000 A (1)",
    "savedAt": "2026-11-27T10:12:30.000Z",
    "lastValues": [
      {
        "schemaRef": "Geolocalizadores_LoRa",
        "fieldKey": "battery",
        "valueType": "number",
        "value": 84.0,
        "at": "2026-11-27T10:20:00.000Z"
      }
    ],
    "lastPosition": {
      "devEui": "aabbccddeeff0011",
      "latitude": -12.09061,
      "longitude": -77.04731,
      "altitude": 2470.5,
      "isGatewayLocation": false,
      "at": "2026-11-27T09:50:00.000Z",
      "status": "online",
      "lastValueAt": "2026-11-27T09:50:00.000Z",
      "ageSeconds": 12
    }
  }
}
```

| Field | What it holds |
| ----- | ------------- |
| `savedAt` | the instant of the persistence that the deployment confirmed. The service also accepts Node-RED's `saved_at` alias. |
| `lastValues` | the last values of the storage, with the same shape that `GET .../last-values` answers with |
| `lastPosition` | the last known position, or `null` when the tracker has none. `devEui` is **lower case** — it comes from the telemetry |
| `lastPosition.status` | `online` — the tracker just delivered a value, it is talking |

The message **never invents** a value: a tracker whose position is unknown
carries a null position.

#### `incident.opened`, `incident.updated` and `incident.handled`

The incident is the **fact** that the operator acts upon. The type tells the
three apart: `incident.opened` is the incident that a report opened,
`incident.updated` is the incident that grew with another report and
`incident.handled` is the incident that the operator took.

A report that repeats opens an **update** of the incident and not a second
emergency: the console sees one fact that grows, and not a list of facts that
are the same one.

The three carry the **same body**: the incident with the alerts that
describe it. The `id` of the incident travels with it, so a client keeps the
incidents it already knows and updates the one that changed.

```json
{
  "type": "incident.opened",
  "incident": {
    "id": 1,
    "devEui": "AABBCCDDEEFF0011",
    "trackerId": 1,
    "eventType": "sos",
    "severity": "critical",
    "message": "SOS event.",
    "status": "open",
    "occurrences": 1,
    "confirmed": false,
    "firstOccurredAt": "2026-11-27T10:12:00.000Z",
    "lastOccurredAt": "2026-11-27T10:12:00.000Z",
    "confirmedAt": null,
    "closedAt": null,
    "handled": false,
    "handledAt": null,
    "latitude": -12.0907,
    "longitude": -77.04742,
    "positionSource": "event",
    "lastKnownPosition": null,
    "geofenceId": null,
    "alerts": [
      {
        "id": 1,
        "devEui": "AABBCCDDEEFF0011",
        "eventType": "sos",
        "severity": "critical",
        "message": "SOS event.",
        "occurredAt": "2026-11-27T10:12:00.000Z",
        "latitude": -12.0907,
        "longitude": -77.04742,
        "geofenceId": null
      }
    ]
  }
}
```

The incident carries the same shape that `GET /api/v1/incidents` answers
with, and its `alerts` are the evidence of the incident.

**The order of the messages**: the raw alert travels first and the incident
of it travels with it. A client that reads the channel in order sees
`alert.created` and then the `incident.*` that the alert produced.

### The authentication of the channel

**The service does not authenticate the channel, and it does not authenticate
the HTTP routes either.** There is no token, no header and no origin check on
the WebSocket; `CORS_ALLOWED_ORIGINS` is a mechanism of the browser for HTTP
requests and it does not restrict a WebSocket connection.

Do not expose the service to the internet as it is. Put it behind the reverse
proxy of the deployment, and let the proxy be the one that authenticates the
client. The channel carries the position of the brigadistas of the COE and
the route `POST /api/v1/incidents/{id}/handle` **writes**: anybody who
reaches the port of the deployment can mark an incident as attended.

## Data semantics and traps

### The identity of a tracker

The identity of a tracker is its `devEui`, and the service normalizes it in
**two different shapes**, one per store:

| Where it comes from | Shape | Example |
| ------------------- | ----- | ------- |
| The registry (PostgreSQL) | upper case, without `-` and `:` | `AABBCCDDEEFF0011` |
| The telemetry (InfluxDB) | lower case, without `-` and `:` | `aabbccddeeff0011` |

Consequences:

- **The same answer carries both shapes.** `GET /api/v1/trackers/{dev_eui}`
  answers with `tracker.devEui` in upper case and `lastPosition.devEui` in
  lower case. Compare the identities **case-insensitively**.
- The path and the query accept any case and any `-`/`:`: `AABBCCDDEEFF0011`,
  `aabbccddeeff0011` and `AABB-CCDDEEFF0011` are the same tracker.
- The **name of the query parameter** is `devEui` on `/alerts` and on
  `/incidents` (camelCase) and `dev_eui` in the path of the routes of the
  trackers (snake case). The whitelist refuses the other spelling with a
  `422`.

### The instants

Every instant that the service publishes is **UTC**, written as ISO 8601 with
the `Z` of the UTC and milliseconds: `2026-11-27T17:34:52.000Z`.

A `from` or a `to` **without a zone** is read as UTC.

### The two stores

The service reads from **two** stores, and they do not hold the same thing:

| What | Store | Written by |
| ---- | ----- | ---------- |
| Trackers, people, assignments | PostgreSQL | the seed command |
| Geofences | PostgreSQL | the seed command (the KMZ of the deployment) |
| The alerts that were persisted | PostgreSQL | the service, when it registers an alert |
| The history and the events | InfluxDB | the deployment (Node-RED). The service only reads |
| The last values and the last known position | InfluxDB | the deployment |

The consequence that bites at 3 a.m.:

- a tracker of the registry **with no telemetry** answers with an empty history
  and null values;
- a tracker **with telemetry but not in the registry** answers `404` on
  `/trackers/{dev_eui}` (the route checks the registry) and `200` on
  `/trackers/{dev_eui}/history` (the route does not).

### The absences

A null is an absence. It is never a zero, and never an empty string.

| Absence | What it looks like |
| ------- | ------------------ |
| A field that was never measured | `"valueType": "null", "value": null, "at": null` |
| A tracker that never reported a position | `"lastPosition": null` |
| An alert without coordinates | `"latitude": null, "longitude": null` |
| A tracker without a name | `"name": null` |
| An event that was not in any fence | `"geofenceId": null, "geofenceName": null` |
| A field that was not reported in an instant | the **key is absent** from `values` — the storage does not know that the tracker had a battery, it knows that it did not report one |

### The lookback windows

The "last" reads are not "everything": they look back a window that the
configuration defines.

| Setting | Default | What it covers |
| ------- | ------- | -------------- |
| `INFLUX_LAST_VALUE_LOOKBACK_HOURS` | `168` (7 days) | the last value of a field |
| `INFLUX_POSITION_LOOKBACK_HOURS` | `8640` (360 days) | the last known position of a tracker |
| `INFLUX_HISTORY_MAX_LIMIT` | `1000` | the largest number of instants of a history |
| `TRACKER_OFFLINE_AFTER_SECONDS` | `600` (10 minutes) | after how long a tracker that stopped delivering values is `offline` |

A tracker that stopped reporting older than the window has **no value and no
position** — the service does not answer with a value of the past.

### The status of a tracker

The `status` of a position says whether the tracker is **talking**:

| `status` | When |
| -------- | ---- |
| `online` | the last value that the tracker delivered is younger than `TRACKER_OFFLINE_AFTER_SECONDS` |
| `offline` | the last value is that late, or the tracker never delivered one |

The threshold is a **limit**: a value that is exactly
`TRACKER_OFFLINE_AFTER_SECONDS` late is already late.

The status is measured against the last value that the tracker **delivered**
(`lastValueAt`) and not against the instant of the position (`at`): the
position that the tracker measured with its own GNSS can be days old while
the tracker keeps talking. The two instants answer two different questions —
`at` says where the subject was and `lastValueAt` says whether it is
reporting now — and `ageSeconds` says how late the last value is.

> The instant of a point is the clock of the **device** that reported it. A
> tracker whose clock is off writes its points in the wrong window and the
> service does not see them: the deployment writes the point with the clock
> of the reception, not with the clock of the device.

### The history

- The window is **closed** and it has to be a real one: `from ≥ to` is a `422`,
  not an empty history.
- The default window is **the last 24 hours** ending now.
- The pagination is a window of **instants**, the oldest first: the first
  `limit` instants after `offset`. Read the next page with `offset += limit`;
  an empty page does not mean that there is no data.
- The `events` belong to the **page** (between its first and its last
  instant), not to the whole range; they are capped at 500 and they are empty
  when the page is empty.
- The `mode` is a discriminator: `series` answers with `points`, `raw` answers
  with `rows`, and the answer never holds the other one.
- The `fields` filter narrows the rows that the storage returns. It is escaped
  before it reaches the query, but a field that the deployment does not write
  answers with nothing.

### The catalog and the values

The descriptors travel **apart** from the values: the catalog is its own
answer (`GET /api/v1/descriptors`) and a point of a history never carries a
label. A field that the catalog does not know is still a field of the
telemetry — it travels in the history and in the last value, it simply has no
label of its own.

## Operational caveats

| Symptom | What is happening | What to do |
| ------- | ----------------- | ---------- |
| `502 UPSTREAM_UNAVAILABLE` | InfluxDB did not answer the query of the telemetry | Check `INFLUX_URL`, `INFLUX_TOKEN`, `INFLUX_ORG`, `INFLUX_BUCKET`. `error.details.error` carries the failure of the client with the token hidden |
| `200` with an empty history | The tracker reported nothing inside the window | Widen `from`/`to`. Then check the lookback windows: the last value and the position have their own |
| `lastPosition` is `null` | No instant carried the **two** coordinates inside the lookback | A row with a latitude and no longitude is not a position; check that the device reports both |
| A tracker has no telemetry at all, or its data is days old | The points were written with the clock of the **device** and the device's clock is off | The deployment must write the point with the clock of the **reception**. A point with a wrong instant lands outside of every window of the service and the tracker looks silent |
| `lastPosition.at` is days old but the `status` is `online` | The tracker had no GNSS fix and its position is the one that the **tracker** measured, which is old | It is correct: `at` is the position and `lastValueAt` is the delivery. The two answer different questions |
| A tracker shows the position of the gateway and the operator expects its own | The tracker got no fix in the window and the last fix of the device that carried coordinates is older | It is the fallback working: `isGatewayLocation` says that the position is the one of the gateway |
| The last value is `null` | The field was not measured inside `INFLUX_LAST_VALUE_LOOKBACK_HOURS` | The field name must be the one of the deployment — read the catalog of the descriptors |
| The channel is silent | No alert was registered. Only the events that **are** alerts are registered; a routine persistence registers none | Check `TRIGGER_MQTT` and the log of the process |
| `tracker.refreshed` never arrives | No confirmation of persistence was received | Check the broker and the topic `trackers/+/data/saved` (exactly one wildcard) |
| The channel connects and closes | The server pings every 20 s and closes the socket when the pong does not arrive | Answer the pings; then reconnect with a backoff |
| `422` with `details.unknown` | The query carries a parameter that the route does not declare | Read `details.allowed` — the table of the route lists it too |
| `404` on `/trackers/{dev_eui}` but the history answers | The tracker has telemetry and is not in the registry | The seed writes the registry; run it for the deployment |
| The process does not start | The configuration is invalid or incomplete | The message names the variable that is missing. Copy `.env.example` to `.env` and fill it |
| A browser refuses the answer | The origin is not in `CORS_ALLOWED_ORIGINS` | Every entry has to be an exact origin — a scheme, a host and a port. The wildcard is not valid |

## Checklist

A reader that has worked through the reference can confirm:

- [ ] `GET /health` answers `{"success": true, "data": {"status": "ok", ...}}`.
- [ ] Every answer carries `success` and `data`; every failure carries
      `error.code` and `error.message`.
- [ ] The routes of the domain live under `API_PREFIX` and `/health` does not.
- [ ] The query of the history, of the last value(s) and of the alerts is a
      whitelist; the other routes ignore the unknown parameters.
- [ ] The channel is `ws(s)://<host><API_PREFIX>/ws/alerts`, it is
      server → client only, and it is **not** in the OpenAPI document.
- [ ] The channel sends **no snapshot**: the state is read over HTTP.
- [ ] The message types are `alert.created`, `incident.opened`,
      `incident.updated`, `incident.handled` and `tracker.refreshed`.
- [ ] `GET /api/v1/trackers` carries the last position of every tracker with
      its `status`, and the status is measured against the last value that
      the tracker delivered.
- [ ] The identity of a tracker is compared case-insensitively: the registry
      writes it in upper case and the telemetry in lower case.
- [ ] Every instant is UTC, ISO 8601 with `Z`.

## Where this document was verified against

| Area | Source |
| ---- | ------ |
| The routes and their parameters | `app/api/trackers.py`, `app/api/descriptors.py`, `app/api/alerts.py`, `app/api/incidents.py`, `app/api/geofences.py`, `app/api/health.py`, `app/api/query.py` |
| The channel and its messages | `app/api/realtime.py`, `app/presentation/alerts.py`, `app/presentation/confirmations.py`, `app/presentation/incidents.py` |
| The envelope and the failures | `app/presentation/envelope.py`, `app/errors.py`, `app/factory.py` |
| The shapes of the answers | `app/presentation/trackers.py`, `app/presentation/telemetry.py`, `app/presentation/descriptors.py` |
| The status of a tracker | `app/application/trackers.py` |
| The instants and the identities | `app/instants.py`, `app/identities.py` |
| The telemetry | `app/adapters/influx/repository.py`, `app/adapters/influx/queries.py`, `app/adapters/influx/results.py`, `app/adapters/influx/models.py` |
| The registry | `app/adapters/database/repositories.py`, `app/application/queries.py` |
| The configuration | `app/config.py`, `.env.example`, `compose.yaml` |

The bodies of the examples were captured from a running instance of the
service, with the fixtures of the suite of the tests (`tests/test_routes.py`,
`tests/test_realtime.py`).
