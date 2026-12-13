# Temporary COE API

A standalone FastAPI service that serves the COE tracker console while the
generic Nest platform is still in progress.

- InfluxDB owns the telemetry. The service reads from it and never writes.
- PostgreSQL owns the context of the COE: the trackers, the people, the
  assignments, the geofences, the persisted alerts and the receipts of the
  confirmations.
- MQTT carries the confirmations of the persistence of Node-RED. The service
  listens to them over WebSockets and it answers them with the state of the
  tracker.
- The service never mutates the data of the Nest backend and it never
  depends on it.

## Requirements

- [uv](https://docs.astral.sh/uv/) 0.10 or newer.
- Python 3.13, which uv installs when it is missing.
- Docker with Compose, for the deployment. The deployment brings its own
  PostgreSQL and it never needs a database installed on the host.

## Install

`uv.lock` pins every version of the dependency graph. The install reproduces
it exactly:

```bash
uv sync --frozen
```

`--frozen` fails when `pyproject.toml` and `uv.lock` disagree, which is what
a continuous integration has to do. `uv sync` without it updates the lock
when the manifest changed.

To change a dependency:

```bash
uv add <package>
uv lock --upgrade-package <package>
```

## Configure

```bash
cp .env.example .env
```

The file holds placeholders only, never a credential. The values the service
cannot start without are the four of InfluxDB — `INFLUX_URL`,
`INFLUX_TOKEN`, `INFLUX_ORG` and `INFLUX_BUCKET` — and the URL of the
database, `DATABASE_URL`. A value that is missing stops the process with a
message that names it.

The environment wins over the file. `COE_ENV_FILE` points the file at another
path when a deployment keeps its configuration somewhere else.

### The database of the context

The deployment reads from **PostgreSQL** and the URL of the database is the
only thing that says which database it is:

```
postgresql+asyncpg://user:password@host:5432/database
```

The scheme names the driver, because the service is asynchronous:
`postgresql://` and `postgres://` become `postgresql+asyncpg://` when the
configuration is read, and a URL with another driver is refused before the
process starts.

The URL carries the password of the database, so it is a **secret**: it never
reaches a log and it never shows itself in a representation of the
configuration. The report of the seed shows the URL with its password hidden.

A developer that runs the service alone can point it at a file of SQLite
instead of a server of PostgreSQL:

```
sqlite+aiosqlite:///data/coe.sqlite3
```

The code of the tables, of the repositories and of the seed is the same for
the two databases: only the engine and the three things that the dialects
spell differently change — the instant of a column, the default of a flag and
the condition of the partial index of the open assignments.

There are no migrations of the database. The schema is small and the database
is disposable, so it is created from the models of SQLAlchemy when the
service starts.

`GEOFENCE_KMZ_PATH` names the file of the deployment that holds the
perimeters of the quebradas. It is optional and only the seed command reads
it.

### The schema of the telemetry

The names of the measurements, of the tags and of the fields of InfluxDB
belong to the **deployment** that writes the telemetry, and the adapter does
not assume them: it reads them from a mapping that the configuration
overrides name by name. The defaults are the names that were observed in the
deployment of the COE:

| What                | Default                     | What it holds                        |
| ------------------- | --------------------------- | ------------------------------------ |
| Measurement         | `Geolocalizadores_LoRa`     | The telemetry of the trackers.        |
| Measurement         | `Geolocalizadores_Eventos`  | The structured events.                |
| Tag                 | `devEui`                    | The identity of the tracker.          |
| Tag                 | `deviceName`                | The name of the device.               |
| Tag                 | `eventType`                 | The type of the event.                |
| Field               | `latitude`, `longitude`     | The position.                         |
| Field               | `altitude`                  | The altitude of the position.         |
| Field               | `battery`                   | The battery of the tracker.           |
| Field               | `is_gateway_location`       | That the position came from a gateway.|
| Field               | `event_id`, `event_name`, `event_type` | The identity of the event. |

Every one of them is overridable with `INFLUX_SCHEMA_*` (see `.env.example`),
and a deployment that writes the telemetry with another name does not need a
change of the code.

### The windows of the reads

- `INFLUX_LAST_VALUE_LOOKBACK_HOURS` — how far back the service looks for
  the last value of a field.
- `INFLUX_POSITION_LOOKBACK_HOURS` — how far back it looks for the last
  known position of a tracker.
- `INFLUX_HISTORY_MAX_LIMIT` — the largest number of instants that a
  history query may answer with.
- `TRACKER_OFFLINE_AFTER_SECONDS` — after how many seconds a tracker that
  stopped delivering values is `offline`. The trackers of the COE report every
  minute, so the default of 600 s — ten minutes — means that a value that is
  that late belongs to a tracker that stopped talking. The threshold is a
  **limit**: a value that is exactly that late is already late.

### The grouping of the incidents

- `INCIDENT_WINDOW_SECONDS` — how long the reports of the same incident
  belong together. A report that arrives inside the window continues the
  incident that is open and a report that arrives outside it opens another
  one.
- `INCIDENT_CONFIRMATION_THRESHOLD` — the number of reports that confirm an
  incident. An incident that reaches it is a sustained emergency and not a
  single report.

### The reads of the telemetry

The adapter of InfluxDB answers with five reads:

- **the history** of a tracker in a range of instants, in the `series` mode
  (one point per instant, with the fields it carried) or in the `raw` mode
  (the rows of the storage, with the field and the value they hold). The
  pagination is a window of **instants**: the first `limit` instants after
  `offset`, the oldest first. The structured events of the window travel
  with the series and keep their shape.
- **the last value** of a field, with the reference of the schema it comes
  from, the type of the value, the value itself and the instant of it. A
  field that was never measured answers with a null value and a null instant.
- **the last values** of every field that the tracker measured: the fields
  are the ones that the deployment writes and the adapter does not name them.
- **the last known position** of a tracker: the position that the **tracker**
  measured with its own GNSS, and the position of the **gateway** as the
  fallback — a gateway measures where it heard the tracker, not where the
  subject is. Both are read in the window of
  `INFLUX_POSITION_LOOKBACK_HOURS` (8640 h — 360 days — by default). A tracker
  that never reported one has no position.
- **the presence** of a tracker: its **status** — `online` while it is
  delivering values and `offline` when the last one is late — with the
  `lastValueAt` and the `ageSeconds` that say how late it is. The status is
  measured against the last value that the tracker delivered and not against
  the instant of the position.
- **the last position of the whole fleet**: the same read for every tracker
  at once. The fleet is read with three queries and not with one per
  tracker, and `GET /trackers` answers with it.

### The confirmations of MQTT

Node-RED persists the telemetry in InfluxDB and publishes a confirmation of
what it persisted. The service listens to those confirmations and answers
them with the state of the tracker.

| Setting | Default | What it holds |
| ------- | ------- | ------------- |
| `TRIGGER_MQTT` | — | The URL of the broker **over WebSockets**: `ws://` or `wss://`. It is optional: without it the service does not receive confirmations and it says so when it starts. |
| `TRIGGER_MQTT_USERNAME` | — | The user of the broker. It is optional. |
| `TRIGGER_MQTT_PASSWORD` | — | The password of the broker. It is optional and it is a secret: it never reaches a log. |
| `MQTT_CONFIRMATION_TOPIC` | `trackers/+/data/saved` | The topic of the confirmations. It carries **exactly one** wildcard: the level it marks is the identity of the tracker. |
| `MQTT_CONFIRMATION_QOS` | `1` | The quality of service of the subscription. The delivery is at least once and the service deduplicates what it receives. |
| `MQTT_WEBSOCKET_PATH` | `/mqtt` | The path of the listener **when the URL carries none**. |
| `MQTT_CLIENT_ID` | `temporary-coe-api` | The identity of the client of the service in the broker. |
| `MQTT_KEEPALIVE_SECONDS` | `60` | The keepalive of the connection. |
| `MQTT_RECONNECT_MIN_SECONDS` | `1` | The first delay of the reconnection. |
| `MQTT_RECONNECT_MAX_SECONDS` | `60` | The ceiling of the delay of the reconnection. |
| `MQTT_CONFIRMATION_EVENT_WINDOW_SECONDS` | `300` | The window that surrounds the instant of a persistence and that holds the events it may have produced. |

Two rules of the URL of the broker:

- the scheme is **`ws://` or `wss://`**. A URL of `http://` is refused when
  the configuration is read and not at the first connection;
- the **path of the listener comes from the URL** and it is not written in the
  code: `ws://broker:9001/mqtt` and `ws://broker:9001/otro` are both
  configured the same way. A URL that carries none uses `MQTT_WEBSOCKET_PATH`.

A URL that carries credentials is refused: the credentials travel in the
configuration of the service and never in the URL, so that a URL can be
written in a log without leaking anything.

The connection is established **in the background** and the client reconnects
with an exponential delay; the subscription is made again on **every**
connection, because the session of the broker is clean. The network loop of
the client runs in a thread of its own and the process joins it when it
stops.

### What a confirmation does

1. The **topic** is matched against the filter of the service and the identity
   of the tracker is read from the level that the wildcard marks.
2. The **payload** is read: a confirmation carries `event: "data_saved"`,
   `status: "success"`, `devEui`, `deviceName`, `measurements` and `savedAt`.
   The deployed Node-RED flow may send the instant as `saved_at`, which the
   service accepts as an alias.
   A payload that describes another message, a persistence that **failed**, a
   payload that is not a JSON document or one that carries no identity is
   **refused**.
3. The identity of the **topic** and the identity of the **payload** have to
   agree.
4. The tracker has to be one of the **active** trackers of the registry of the
   COE. A tracker that the registry does not know and a tracker that is not
   active are both refused.
5. The confirmation is **claimed** in the database: the delivery of MQTT is at
   least once and the same confirmation arrives again after every
   reconnection of the broker. A confirmation that was already claimed
   produces no event.
6. The service reads the **last values** and the **last known position** of
   the tracker from InfluxDB and publishes a **refresh** of the tracker to
   the console.
7. The **events** of the storage that surround the instant of the persistence
   are read: when one of them is an alert — an SOS, a shock or a threshold of
   the environment — the alert is registered and published. A confirmation of
   a routine persistence registers **no** alert.

The values of the tracker are **read from the storage** and never taken from
the confirmation: the confirmation says that the data is there, it does not
carry the data.

## Run

```bash
uv run uvicorn app.main:app --reload
```

The service answers `GET /health` with its identity and its environment.

| Documentation | Where |
| ------------- | ----- |
| The **API reference** — every HTTP route and the WebSocket, with the parameters, the bounds and the examples | [`docs/api-reference.md`](docs/api-reference.md) |
| Interactive docs (Swagger UI) | `/docs` |
| Interactive docs (ReDoc) | `/redoc` |
| The OpenAPI document | `/openapi.json` |

The OpenAPI document describes the **HTTP** routes only: a route of WebSocket
is not a path operation, so the realtime channel `/api/v1/ws/alerts` never
appears in it. The API reference is the place that describes the channel.

## Docker

The delivery is two containers: the API and the database.

```bash
docker compose up --build
```

The API then answers at `http://localhost:8000`, unless `COE_PORT` selects a
different host port. Docker loads the local `.env`; it is never copied into the
image.

How the two containers are wired:

- **PostgreSQL** runs in `postgres:17-alpine` and its data lives in the named
  volume `postgres-data`, not in the filesystem of the container.
- The API waits for the database with
  `depends_on.postgres.condition: service_healthy`, and the health of the
  database is `pg_isready`. The API starts when the database accepts
  connections, not when the container of the database exists.
- The URL of the database is built by the compose file from `POSTGRES_USER`,
  `POSTGRES_PASSWORD` and `POSTGRES_DB`. **The password is never written in
  the compose file**: it comes from the environment of the deployment, and
  the three variables are mandatory — the compose file refuses to start
  without them.
- The password is used twice, by the container of the database and by the
  URL, so it must not carry a character that a URL reserves. Use letters,
  digits, `_` and `-`.
- The container of the API runs as an unprivileged user and it writes nothing
  to its own filesystem: the data belongs to the database.

The port of the database is not published: only the API is reachable from
outside of the network of the compose.

There are no versioned migrations of the database. The application creates a
new or disposable schema from its SQLAlchemy models when it starts. The
entrypoint does not seed by default. To seed the registry and import a KMZ
explicitly, mount the KMZ and invoke the command:

```bash
docker compose run --rm \
  -e GEOFENCE_KMZ_PATH=/seed/Quebradas-Chosica.kmz \
  -v "../backend/Quebradas Chosica.kmz:/seed/Quebradas-Chosica.kmz:ro" \
  api python -m app.adapters.database.seed
```

Set `COE_SEED_ON_START=true` only when an operator intentionally wants the
entrypoint to run the same idempotent seed before starting the API.


## Seed the context of the COE

The context of the COE — the registry of the trackers, the people, the
assignments and the geofences — is written by a **command**, not by the
service: the service never writes the context on its own.

```bash
uv run python -m app.adapters.database.seed --kmz "../backend/Quebradas Chosica.kmz"
```

The file of the deployment may also be named by `GEOFENCE_KMZ_PATH`, and the
command reads it when the argument is absent.

The command writes on the database of the configuration, the one of
`DATABASE_URL`, and it answers with the URL of the database with its password
hidden.

The command is **idempotent**: it writes what is missing, it refreshes what
it owns and it never writes the same record twice, so it can be run again
after a change of the file of the deployment.

### What the seed writes

| What | How many | The identity of the record |
| ---- | -------- | -------------------------- |
| Trackers | 12 | The `dev_eui` that the deployment reports (`2cf7f1c0825001c3` … `2cf7f1c082500202`). |
| People | 12 | The **DNI** that identifies the brigadista. |
| Assignments | 12 | The pair of the tracker and the person. |
| Geofences | The polygons of the file | The **name** of the perimeter. |

The seed owns the twelve trackers it writes: it writes their name and their
flag of activity, so a tracker that was closed by hand comes back active on
the next seed. It owns the pairing of the fleet as well: a tracker of the
fleet carries **one** person, so the seed closes the assignment that is open
when the roster pairs the tracker with another brigadista, and it opens the
new one. The seed never leaves two people open on the same tracker.

The seed also **takes over** the records of the deployment: the people of
the previous roster and the people of this one are the same twelve records,
and the seed writes them in place — it never writes a thirteenth person. The
DNI finds the record, and the phone that the record carried finds it when
the DNI is not there yet.

### The roster of the COE

The roster says which person carries which tracker: the **suffix** of the
tracker — the last characters of its `dev_eui` — and the DNI of the person
that carries it. The pairing is the one that the deployment reported, and
it is not provisional.

| # | Tracker | Brigadista | DNI | Quebrada | Margin |
| - | ------- | ---------- | --- | -------- | ------ |
| 1 | 190 | Veronica Soledad Villagaray Rojas | 80285189 | Señor de los Milagros | Derecha |
| 2 | 24F | Carmen Morales Armas | 07655877 | La Ronda | Derecha |
| 3 | 23E | Olga Eugenio Vega | 25700383 | California | Derecha |
| 4 | 20E | Amelia Monica Caballero Zegrarra | 10170330 | Corrales | Izquierda |
| 5 | 1E1 | Deborah Juana Rodriguez Garay | 16168665 | Carossio | Izquierda |
| 6 | 26A | Iris Jesús Aponte Diaz | 09371194 | La Libertad | Izquierda |
| 7 | 24C | Isabel Lucia Fernandez | 07661111 | San Antonio de Pedregal | Izquierda |
| 8 | 22A | Hilda Elena Segura Churi | 07687272 | Quirio | Izquierda |
| 9 | 214 | Bautista Cristobal Milla Vega | 10192569 | Yanacoto | Izquierda |
| 10 | 202 | Friola Silva Palma | 40808423 | Chacrasana | Izquierda |
| 11 | 1C3 | Cathy Huaytalla Rosales | 20721401 | Vallecito Vizcachera | Derecha |
| 12 | 1C9 | Villanueva Villar Miranda | 07680944 | Santo Domingo | Derecha |

The **phone** is optional: the roster of the deployment does not always
carry one, and a person without a phone is a person and not an error. The
seed never puts the DNI where the phone belongs — it writes the phone when
the roster carries one and it leaves the phone that the record carries alone
when it does not.

### The perimeters of the quebradas

The file of the deployment holds the perimeters of the quebradas as
**polygons**. The importer reads them and writes them as the geofences of the
registry, with the geometry of the GeoJSON — `[longitude, latitude]` — so
that the matcher of the service reads the fence with the shape it was
written with.

The file also holds geometries that cannot be a fence: the markers of the
quebradas and the routes of las Milagros. The command **reports** them
instead of dropping them:

```
The geometries of the file that cannot be a fence: 30
  LineString: 5
  MultiGeometry: 1
  Point: 24
```

The archive is read **in memory** and it is never written to the disk, so an
entry that escapes the archive has nothing to escape to. A file that is not a
KMZ, an archive that carries no document inside of it and a document that
cannot be read are refused with a message that says why.

The names of the file and the names of the roster do not always agree: the
file writes `Q. Santo Domingo`, `LIbertad`, `Pedregal` and
`El Vallecito (La Vizcachera)` where the roster writes `Santo Domingo`,
`La Libertad`, `San Antonio de Pedregal` and `Vallecito Vizcachera`. The
seed matches the two when one of the names holds the other, word by word,
once the accents, the punctuation and the articles are gone. A quebrada that
matches no fence is left without one, and a quebrada that matches two is
left without one too: a guess is worse than an absence.

## The routes of the COE

Every route of the domain mounts under `API_PREFIX` (`/api/v1` by default)
and answers with the envelope of the wire: `{success, data}` when it works
and `{success: false, data: null, error: {code, message, details?}}` when it
fails.

The full contract of the routes — the parameters, their bounds, the failures
and the examples — lives in
[`docs/api-reference.md`](docs/api-reference.md). The **incidents** and the
alerts that describe them have their own reference for the consumers:
[`docs/incidents.md`](docs/incidents.md).

| Route | What it answers |
| ----- | --------------- |
| `GET /trackers` | The **active** trackers of the fleet, each with its last position and its **status** (`online` / `offline`). |
| `GET /trackers/{devEui}` | The tracker, the people that carry it, its last known position and its **status** (`online` / `offline`). |
| `GET /trackers/{devEui}/history` | The history of a tracker, in the `series` or in the `raw` mode. |
| `GET /trackers/{devEui}/last-value` | The last value of one field, with its type and the instant of it. |
| `GET /trackers/{devEui}/last-values` | The last values of several fields, or of every known one. |
| `GET /descriptors` | The catalog of the fields of the schema of the telemetry. |
| `GET /alerts` | The history of the alerts, of the COE or of one tracker. |
| `GET /incidents` | The history of the **incidents** — the grouped alerts. |
| `GET /incidents/{id}` | One incident, with the alerts that describe it. |
| `POST /incidents/{id}/handle` | Marks an incident as **attended** by the operator. |
| `GET /geofences` | The geofences of the COE, with the geometry they carry. |

Every route is a **read**, with one exception: `POST /incidents/{id}/handle`
is the only route that writes, and the service does not authenticate any
route — not that one and not the reads. The deployment lives in a private
network and behind the reverse proxy that authenticates the client.

## The incidents of the COE

A tracker that presses the SOS button keeps reporting it every minute, and
the deployment persists an **alert** for every one of those reports. The
operator does not face three emergencies: the operator faces **one**
emergency that was reported three times. The **incident** is that one
emergency, and it carries the alerts that describe it.

The rules of the grouping are the ones the console depends on:

- the incident opens with the **first** report of its kind. A single SOS that
  is never repeated is still an emergency that the operator sees, and a
  service that waits for a second report hides it exactly when it matters
  most;
- the reports of the same tracker and of the same kind of event that arrive
  inside the window (`INCIDENT_WINDOW_SECONDS`, 300 s by default) belong to
  the same incident;
- the incident is **confirmed** when it reaches the threshold
  (`INCIDENT_CONFIRMATION_THRESHOLD`, 3 by default). The confirmation tells a
  sustained emergency from a single report;
- the incident is **closed** when the next report of the tracker arrives
  **without** the alarm. The tracker reports every minute, so the silence of
  the alarm is told by the reports that arrive without it;
- the incident is **handled** when the operator takes it. The field is
  optional — an incident that nobody attended carries a null `handled_at` —
  and it says **when** it was attended, not only that it was.

There is **no maximum** of incidents and no maximum of occurrences: an alarm
that never stops is one incident that keeps growing.

**Where the link lives**: the alert carries the `incident_id` of its incident
and the incident does not keep a copy of its alerts. The evidence is read from
the alerts that point at the incident, so the incident and its alerts can
never say different things about the same report. The incident is
**optional**: an alert that belongs to none carries a null `incident_id`.

**The position of an incident** is never invented and never lost: the
incident carries the `positionSource` — `event`, `last_known` or `unknown` —
and the `lastKnownPosition` with the age of the measure. A SOS that arrives
without coordinates (the GNSS failed) still leaves the operator with a place
to send help.

The alerts are not lost: `GET /alerts` still answers with the raw trail.

## The realtime channel of the alerts

The console listens to the events of the COE on a WebSocket:

```
ws://<host>/api/v1/ws/alerts
```

The channel only **delivers**. It carries **four kinds of message** and the
`type` of the message tells them apart: `alert.created` is the alert that
was persisted, `incident.opened`, `incident.updated` and `incident.handled`
are the incident that the alert produced and the one that the operator took,
and `tracker.refreshed` is the state of a tracker that the deployment
confirmed. The message of the alert did not change, so a consumer that reads
the type of the message keeps reading the alerts exactly as it did before.

The full contract of the channel — the URL, the lifecycle, the absence of a
snapshot and the payloads of the messages — lives in
[`docs/api-reference.md`](docs/api-reference.md#the-websocket-channel).

The message of one alert is:

```jsonc
{
  "type": "alert.created",
  "alert": {
    "id": 1,
    "devEui": "AABBCCDDEEFF0011",
    "trackerId": null,
    "eventType": "sos",
    "severity": "critical",
    "message": null,
    "occurredAt": "2026-11-27T18:46:23.506Z",
    "latitude": -12.05,
    "longitude": -77.05,
    "geofenceId": 1,
    "geofenceName": "Zona Centro",
    "positionSource": "event",
    "lastKnownPosition": null,
    "events": [{ "eventId": 7, "name": "SOS event.", "type": "sos" }]
  }
}
```

Three rules of the message:

- the **alert is persisted before it is published**, so the history of the
  alerts survives a process that dies in between;
- the **events travel as they are**: they stay an array and they keep their
  fields;
- the message **never invents** a position and never invents a geofence.

### The position of an alert

The geofence of an alert is resolved **only** from the coordinates that the
event carried, with the rule of the crossings over the GeoJSON geometry of
the fence. An event without coordinates is not placed in any fence.

An event without coordinates does not get a position either. The alert carries
null coordinates, and the service answers with the **last known position of
the tracker** and with the **age of that position**, apart from the position
of the event:

```jsonc
{
  "latitude": null,
  "longitude": null,
  "geofenceId": null,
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

`positionSource` says where the position came from: `event` when the event
carried one, `last_known` when the service fell back to the position of the
tracker and `unknown` when there was none.

### Who registers an alert

The producer of the alerts is the **confirmation of the persistence** of
Node-RED: the service reads the events of the storage and it registers the
ones that are an alert. The registration is also open to the code that owns
the service, and it is the seam where another producer will land:

```python
await app.state.alert_service.register(
    AlertInput(dev_eui="AABBCCDDEEFF0011", event_type="sos", latitude=-12.05, longitude=-77.05)
)
```

### The refresh of a tracker

The refresh is the answer of the service to a confirmation of the persistence.
It carries the **state** of the tracker, as it was read from the storage:

```jsonc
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
      "devEui": "AABBCCDDEEFF0011",
      "latitude": -12.09066,
      "longitude": -77.0474,
      "altitude": 2470.5,
      "isGatewayLocation": true,
      "at": "2026-11-27T10:20:00.000Z"
    }
  }
}
```

Three rules of the message:

- the **values are the last values of the storage**: they travel with the same
  shape that the route of the last values answers with;
- the **position is the last known position**, apart and with the instant
  that says how old it is;
- the message **never invents** a value: a tracker whose position is unknown
  carries a null position.
```

### The query of a route

The query of a route is a **whitelist**: a parameter that the route does not
declare is refused with a `422`, exactly like the platform of Nest refuses it.

The route of the history accepts `from` and `to` (the closed window of the
read, in ISO 8601, the last twenty-four hours when they are absent), `mode`
(`series` or `raw`), `fields` (the fields the answer holds), `limit`,
`offset` and `includeEvents`.

### The rules of the wire

- Every instant is an instant in **UTC**, written as ISO 8601 with the `Z` of
  the UTC: `2026-11-27T17:34:52.000Z`.
- Every absence is an **explicit null**: a tracker without a name carries a
  null name, and an alert without a position carries null coordinates.
- The **descriptors travel apart from the values**: the catalog of the fields
  is its own answer, and a point of a history never carries a label.
- The **arrays stay arrays**: the fleet, the geofences, the alerts, the last
  values, the points, the rows and the events are lists and they are never
  folded into an object.
- The **events keep their structure**: an event carries its identity, its
  name, its type and the fields it carried.

## Verify

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Layout

| Path                   | What it holds                                                     |
| ---------------------- | ----------------------------------------------------------------- |
| `app/config.py`        | The typed configuration, read from the environment and from `.env`. |
| `app/identities.py`    | The identity of a tracker, in the shape that the service stores it. |
| `app/instants.py`      | The format of the instants, shared by the layers of the service.   |
| `app/factory.py`       | The composition root: the middleware, the routers and the failures. |
| `app/main.py`          | The entry point of the process.                                   |
| `app/api/`             | The routers of the HTTP surface and the WebSocket channel.        |
| `app/application/`     | The orchestration of the use cases.                               |
| `app/adapters/influx/`   | The read-only queries of InfluxDB and the mapping of the schema.   |
| `app/adapters/mqtt/`     | The subscriber of the confirmations of MQTT over WebSockets.      |
| `app/adapters/database/` | The engine, the tables, the repositories, the importer and the seed. |
| `app/presentation/`    | The envelope of the wire and the presenters.                      |
| `tests/`               | The suite of the service.                                         |
