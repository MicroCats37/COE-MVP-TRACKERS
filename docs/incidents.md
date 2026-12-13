# The incidents of the COE — contract for the consumers

The **incident** is the fact that the operator acts upon. A tracker that
presses the SOS button keeps reporting it every minute, and the deployment
persists an **alert** for every one of those reports. The operator does not
face three emergencies: the operator faces **one** emergency that was
reported three times.

This document is the contract of the incidents and of the alerts that
describe them. It is written for the consumers of the API and of the
realtime channel.

- The **route index** and the full contract of every route live in
  [`api-reference.md`](api-reference.md).
- The **schemas** below are the ones that the service publishes in its
  OpenAPI document (`/openapi.json`), read from the code that serves them.

---

## The endpoints

| What | Where | What it answers |
| ---- | ----- | --------------- |
| The history of the incidents | `GET /api/v1/incidents` | the incidents, with the alerts that describe them |
| One incident | `GET /api/v1/incidents/{id}` | the emergency and its evidence, before it is handled |
| The handling of an incident | `POST /api/v1/incidents/{id}/handle` | marks the incident as attended by the operator |
| The history of the alerts | `GET /api/v1/alerts` | the raw reports, one row per report |
| The fleet | `GET /api/v1/trackers` | every tracker with its last position and its **status** (`online` / `offline`) |
| The live channel | `ws://<host>/api/v1/ws/alerts` | `incident.opened`, `incident.updated`, `incident.handled`, `alert.created`, `tracker.refreshed` |

There is **no** endpoint or WebSocket of its own for the incidents: the
incidents travel in the same channel as the alerts, and the `type` of the
message tells them apart.

---

## `GET /api/v1/incidents`

| Parameter | Where | Type | Default | Bounds |
| --------- | ----- | ---- | ------- | ------ |
| `devEui` | query | string \| null | every tracker | the identity of the tracker. **The name of this parameter is camelCase** |
| `limit` | query | integer | `100` | `≥ 1` and `≤ 500` |
| `status` | query | string | `all` | `all`, `open` or `closed` |

**Responses**: `200`, and `422` for a parameter that the route does not
declare or for a `status` that is not one of the three that exist.

```bash
curl -s "http://172.16.93.173:8013/api/v1/incidents?status=open"
```

### The schema of an incident — `IncidentResponse`

```jsonc
{
  "id": 1,                          // integer, el identificador del incidente
  "devEui": "2CF7F1C08250026A",     // string, la identidad del tracker
  "trackerId": 8,                   // integer | null, el tracker del registro
  "eventType": "sos",               // string, el tipo del evento
  "severity": "critical",           // string | null
  "message": "SOS event.",          // string | null
  "status": "open",                 // string, "open" | "closed"
  "occurrences": 3,                 // integer, cuántos reportes tiene
  "confirmed": true,                // boolean, llegó al umbral
  "firstOccurredAt": "2026-11-30T21:58:57.000Z",  // string, ISO 8601 UTC
  "lastOccurredAt": "2026-11-30T22:00:43.000Z",   // string, ISO 8601 UTC
  "confirmedAt": "2026-11-30T22:00:43.000Z",       // string | null
  "closedAt": null,                 // string | null
  "handled": false,                 // boolean, el operador lo tomó
  "handledAt": null,                // string | null, cuándo lo tomó
  "latitude": -12.08971,            // number | null, van juntos
  "longitude": -76.99321,           // number | null, van juntos
  "positionSource": "event",        // string, "event" | "last_known" | "unknown"
  "lastKnownPosition": null,        // object | null
  "geofenceId": null,               // integer | null
  "alerts": [ /* IncidentAlertResponse */ ],
  "data": null                      // object | null
}
```

**Required**: `id`, `devEui`, `eventType`, `status`, `occurrences`,
`confirmed`, `firstOccurredAt`, `lastOccurredAt`, `handled`,
`positionSource`. Everything else may be `null`.

| Field | What it holds |
| ----- | ------------- |
| `id` | the identifier of the incident. **It travels in the WebSocket too** |
| `status` | `open` while the alarm is still reported, `closed` when it stopped |
| `occurrences` | how many reports the incident holds. **There is no maximum**: an alarm that never stops is one incident that keeps growing |
| `confirmed` | `true` when the incident reached the threshold of the configuration. The threshold tells a sustained emergency from a single report |
| `firstOccurredAt`, `lastOccurredAt` | the span of the incident |
| `handled` | `true` when the operator took the incident |
| `handledAt` | the instant in which the operator took it, `null` while nobody attended it |
| `latitude`, `longitude` | the position of the **last** report that carried coordinates — where the subject is now |
| `positionSource` | where the position comes from: `event` (the report measured it), `last_known` (the last known position of the tracker, older than the emergency) or `unknown` |
| `lastKnownPosition` | the last known position of the tracker, with its `at` and its `ageSeconds`. It is the position of an incident whose report carried no coordinates: an emergency without a place is an emergency that nobody can answer |
| `alerts` | the evidence of the incident: the reports that describe it, in the order they happened |

### The schema of an evidence — `IncidentAlertResponse`

```jsonc
{
  "id": 6,                          // integer, el identificador de la alerta
  "devEui": "2CF7F1C08250026A",     // string
  "eventType": "sos",               // string
  "severity": "critical",           // string | null
  "message": "SOS event.",          // string | null
  "occurredAt": "2026-11-30T22:00:43.000Z",  // string, ISO 8601 UTC
  "latitude": -12.08971,            // number | null, van juntos
  "longitude": -76.99321,           // number | null, van juntos
  "geofenceId": null                // integer | null
}
```

**Required**: `id`, `devEui`, `eventType`, `occurredAt`.

> The evidence of an incident carries **less** than the alert of the route
> `/alerts`: it does not repeat the `data` of the report, because the `data`
> is the raw payload of the decoder and it belongs to the alert. Read
> `/alerts` when the raw values of a report are needed.

---

## `GET /api/v1/incidents/{id}`

One incident, with the alerts that describe it. It is the read that comes
**before** the handling: the consumer reads the emergency and its evidence
and then marks it as attended.

No query parameters.

```bash
curl -s "http://172.16.93.173:8013/api/v1/incidents/1"
```

The answer is the **same shape** that `GET /api/v1/incidents` answers with,
for one incident.

**Failures**: `404` for an incident that the registry does not know.

---

## `POST /api/v1/incidents/{id}/handle`

Marks an incident as **attended** by the operator. It is the only route of
the service that writes.

The step is **idempotent**: an incident that was already attended keeps the
instant in which it was, because the moment in which the operator took it is
the one that matters.

No query parameters and **no body**: the route takes the identifier of the
incident in the path and nothing else.

```bash
curl -s -X POST "http://172.16.93.173:8013/api/v1/incidents/1/handle"
```

The answer is the **same shape** that `GET /api/v1/incidents` answers with,
for that incident, with `handled` in `true` and `handledAt` in the instant of
the handling.

The channel publishes `incident.handled` when the handling happens, so the
consoles that listen see it without asking for it.

**Failures**: `404` for an incident that the registry does not know.

> **The route is not authenticated.** The service does not authenticate any
> route — not this one and not the reads — so anybody who reaches the port of
> the deployment can mark an incident as attended. The deployment of the COE
> lives in a private network and behind the reverse proxy that authenticates
> the client; keep it that way.

---

## The realtime channel

```
ws://172.16.93.173:8013/api/v1/ws/alerts
```

The channel only **delivers**. The `type` of the message tells the kinds
apart:

| `type` | When it is published | What it carries |
| ------ | -------------------- | --------------- |
| `incident.opened` | an alert opened an incident that did not exist | the incident, with the alerts that describe it |
| `incident.updated` | an alert grew an incident that was already open | the incident, with the alerts that describe it |
| `incident.handled` | the operator took the incident | the incident, with the alerts that describe it |
| `alert.created` | an alert was registered and persisted | the alert, with the context that the registration resolved |
| `tracker.refreshed` | the deployment confirmed a persistence of the telemetry | the state of the tracker, as it was read from the storage |

Ignore a `type` that you do not know: the channel may carry more kinds later.

### `incident.opened`, `incident.updated` and `incident.handled`

The three carry the **same** body: the `IncidentResponse` of the route above.
The `id` of the incident travels with it, so a client can keep the incidents
it already knows and update the one that changed.

```json
{
  "type": "incident.opened",
  "incident": {
    "id": 1,
    "devEui": "2CF7F1C08250026A",
    "trackerId": 8,
    "eventType": "sos",
    "severity": "critical",
    "message": "SOS event.",
    "status": "open",
    "occurrences": 1,
    "confirmed": false,
    "firstOccurredAt": "2026-11-30T22:00:43.000Z",
    "lastOccurredAt": "2026-11-30T22:00:43.000Z",
    "confirmedAt": null,
    "closedAt": null,
    "handled": false,
    "handledAt": null,
    "latitude": -12.08971,
    "longitude": -76.99321,
    "positionSource": "event",
    "lastKnownPosition": null,
    "geofenceId": null,
    "alerts": [
      {
        "id": 6,
        "devEui": "2CF7F1C08250026A",
        "eventType": "sos",
        "severity": "critical",
        "message": "SOS event.",
        "occurredAt": "2026-11-30T22:00:43.000Z",
        "latitude": -12.08971,
        "longitude": -76.99321,
        "geofenceId": null
      }
    ]
  }
}
```

The **order** of the messages: the raw alert travels first and the incident
of it travels with it. A client that reads the channel in order sees
`alert.created` and then the `incident.*` that the alert produced.

---

## `GET /api/v1/alerts`

The raw trail: one row per report, the most recent first. The alerts that
belong to an incident are **not** hidden here — the grouping is a second
reading of the same facts and never a replacement of them.

| Parameter | Where | Type | Default | Bounds |
| --------- | ----- | ---- | ------- | ------ |
| `devEui` | query | string \| null | every tracker | the identity of the tracker. **The name of this parameter is camelCase** |
| `limit` | query | integer | `100` | `≥ 1` and `≤ 500` |

### The schema of an alert — `AlertResponse`

```jsonc
{
  "id": 6,                          // integer, el identificador de la alerta
  "devEui": "2CF7F1C08250026A",     // string, la identidad del tracker
  "trackerId": 8,                   // integer | null, el tracker del registro
  "eventType": "sos",               // string, el tipo del evento
  "severity": "critical",           // string | null
  "message": "SOS event.",          // string | null
  "occurredAt": "2026-11-30T22:00:43.000Z",  // string, ISO 8601 UTC
  "latitude": -12.08971,            // number | null, van juntos
  "longitude": -76.99321,           // number | null, van juntos
  "geofenceId": null,               // integer | null
  "incidentId": 1,                  // integer | null, el incidente de la alerta
  "data": {                         // object | null, el payload del registro
    "events": [
      {
        "eventId": 7,
        "name": "SOS event.",
        "type": "sos",
        "values": {
          "altitude": -76.99320983886719,
          "battery": 77.0,
          "data_status": "realtime",
          "delay_seconds": 14.0,
          "is_cached": false,
          "is_gateway_location": 1.0,
          "latitude": -12.08971,
          "longitude": -76.99321,
          "received_time": "2026-11-30T22:00:56.876Z",
          "rssi": 2.0,
          "snr": 7.8
        }
      }
    ],
    "positionSource": "event",
    "lastKnownPosition": null
  }
}
```

**Required**: `id`, `devEui`, `eventType`, `occurredAt`.

**`incidentId`** is the identifier of the incident that the alert belongs
to, and it is the **same identifier** that the `incident.opened` and
`incident.updated` messages carry. A consumer reads the grouping from the
alert and matches it with the incident without asking for anything else.

It is **optional**: an alert that belongs to no incident carries `null`.
An alert that was persisted before the incidents existed carries `null`
too, and so does one whose kind of event does not group.

### What is inside `data`

| Field | What it holds |
| ----- | ------------- |
| `events` | the **structured events of the decoder**, as they were written: their `eventId`, their `name`, their `type` and the `values` they carried (battery, rssi, snr, the coordinates, the status of the GNSS). They keep their structure and they are never folded into the fields of the alert |
| `positionSource` | where the position of the alert comes from: `event` (the event carried it), `last_known` (the last known position of the tracker) or `unknown` |
| `lastKnownPosition` | the last known position of the tracker, with its `at` and its `ageSeconds`. It is `null` when the event carried the coordinates |

### The alert of the realtime channel — `alert.created`

The message of the realtime alert carries **more** than the alert of the
route: the geofence that holds the event and the structured events of the
decoder travel apart.

```jsonc
{
  "type": "alert.created",
  "alert": {
    "id": 6,
    "devEui": "2CF7F1C08250026A",
    "trackerId": 8,
    "eventType": "sos",
    "severity": "critical",
    "message": "SOS event.",
    "occurredAt": "2026-11-30T22:00:43.000Z",
    "latitude": -12.08971,
    "longitude": -76.99321,
    "geofenceId": null,
    "geofenceName": null,          // string | null
    "incidentId": 1,               // integer | null, el incidente de la alerta
    "positionSource": "event",
    "lastKnownPosition": null,     // {latitude, longitude, at, ageSeconds} | null
    "events": [                    // los eventos estructurados, aparte
      { "eventId": 7, "name": "SOS event.", "type": "sos", "values": { } }
    ]
  }
}
```

The `lastKnownPosition`, when it is there, is:

```jsonc
{
  "latitude": -12.09066,
  "longitude": -77.0474,
  "at": "2026-11-27T10:20:00.000Z",
  "ageSeconds": 30383
}
```

---

## The rules of the grouping

- the incident **opens with the first report** of its kind. A single SOS
  that is never repeated is still an emergency that the operator sees;
- the reports of the **same tracker** and of the **same kind of event** that
  arrive inside the window (`INCIDENT_WINDOW_SECONDS`, 300 s by default)
  belong to the same incident;
- the incident is **confirmed** at the threshold
  (`INCIDENT_CONFIRMATION_THRESHOLD`, 3 by default);
- the incident is **closed** when the next report of the tracker arrives
  **without** the alarm. The tracker reports every minute, so the silence of
  the alarm is told by the reports that arrive without it.

**Where the link lives**: the alert carries the `incident_id` of its incident
and the incident does not keep a copy of its alerts. The evidence is read
from the alerts that point at the incident, so the incident and its alerts
can never say different things about the same report. The incident is
**optional**: an alert that belongs to none carries a null `incident_id`.

---

## The position and the status of the tracker

The incident carries the position of the **event** that opened it. The
tracker carries two more facts, and they are in
`GET /api/v1/trackers`:

```jsonc
"lastPosition": {
  "devEui": "aabbccddeeff0011",
  "latitude": -12.09061,
  "longitude": -77.04731,
  "altitude": 2470.5,
  "isGatewayLocation": false,   // false = la midió el tracker, true = el gateway
  "at": "2026-11-26T22:41:46.000Z",       // cuándo se midió la posición
  "status": "online",                       // si el tracker está hablando
  "lastValueAt": "2026-12-04T23:30:45.000Z", // cuándo entregó su último valor
  "ageSeconds": 28
}
```

**`at` and `lastValueAt` are two different facts.** The `at` says where the
subject was the last time that it was measured, and it can be days old when
the tracker does not get a GNSS fix. The `lastValueAt` says whether the
tracker is talking **now**, and the `status` is measured against it.

The position that the **tracker** measured with its own GNSS is the one that
the route answers with, and the position of the **gateway** is the fallback:
a gateway measures where *it* heard the tracker, not where the subject is.
Both are read in the window of `INFLUX_POSITION_LOOKBACK_HOURS` (8640 h — 360
days — by default).

A tracker whose GNSS failed **and** whose gateway said nothing carries the
flag of the tracker without any coordinate: the service asks for the instant
that carries the flag **and** the two coordinates, so such an instant is not a
position and it does not hide the fix that came before it.

The `at` is the instant of the **position** and the `lastValueAt` is the
instant of the last **delivery**: a tracker that got a fix an hour ago and
keeps reporting every minute has a position from an hour ago and a delivery
from a minute ago.

The `status` is `online` while the last value that the tracker delivered is
younger than `TRACKER_OFFLINE_AFTER_SECONDS` (600 s — ten minutes — by
default) and `offline` when it is late. The threshold is a **limit**: a value
that is exactly that late is already late.

---

## The absence is explicit

Nothing is ever invented and nothing is ever a zero that nobody measured:

- a tracker without a position carries a null `latitude` and a null
  `longitude`, and never `0`;
- the latitude and the longitude always travel together: a half a position
  is refused before it is written;
- an alert without an event carries an empty `events` array and not nothing;
- an incident that is closed carries the instant of its closure and not a
  guessed one.
