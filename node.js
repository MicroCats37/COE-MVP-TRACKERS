const payload = msg.payload;

if (!payload || !payload.object) {
    return [null, null];
}

const obj = payload.object;
const deviceName = payload.deviceInfo?.deviceName || "unknown";
const devEui = payload.deviceInfo?.devEui || "unknown";
const rx = payload.rxInfo?.[0] || {};

// =====================================================
// CONFIGURACIÓN
// =====================================================

const CACHE_THRESHOLD_SECONDS = 60;
const CLOCK_TOLERANCE_SECONDS = 5;

// =====================================================
// TIMESTAMP
// =====================================================

function parseTimestamp(value) {

    if (value === undefined || value === null || value === "") {
        return null;
    }

    if (value instanceof Date) {
        const ms = value.getTime();
        return Number.isFinite(ms) ? ms : null;
    }

    if (typeof value === "string" && !/^\d+$/.test(value.trim())) {
        const ms = Date.parse(value);
        return Number.isFinite(ms) ? ms : null;
    }

    const n = Number(value);

    if (!Number.isFinite(n) || n <= 0) {
        return null;
    }

    // Unix en segundos
    if (n >= 1e9 && n < 1e11) {
        return Math.round(n * 1000);
    }

    // Unix en milisegundos
    if (n >= 1e11 && n < 1e14) {
        return Math.round(n);
    }

    return null;
}

// Fecha de recepción en ChirpStack
const receivedTimestamp =
    parseTimestamp(payload.time) ?? Date.now();

// Obtiene la hora original del dato
function getTimestamp(item) {
    return parseTimestamp(item?.timestamp) ??
           receivedTimestamp;
}

// =====================================================
// CLASIFICACIÓN DE DATOS CACHEADOS
// =====================================================

function classifyData(timestamp, hasOriginalTimestamp = true) {

    const result = {
        received_time: new Date(receivedTimestamp).toISOString()
    };

    // No clasificar como realtime cuando no conocemos
    // el timestamp original del dispositivo.
    if (!hasOriginalTimestamp || !Number.isFinite(timestamp)) {
        return {
            ...result,
            data_status: "unknown"
        };
    }

    const delaySeconds =
        (receivedTimestamp - timestamp) / 1000;

    result.delay_seconds = Math.round(delaySeconds);

    // Posible desfase del reloj del dispositivo
    if (delaySeconds < -CLOCK_TOLERANCE_SECONDS) {
        return {
            ...result,
            data_status: "unknown"
        };
    }

    const isCached = delaySeconds > CACHE_THRESHOLD_SECONDS;

    return {
        ...result,
        is_cached: isCached,
        data_status: isCached ? "cached" : "realtime"
    };
}

// =====================================================
// RADIO
// =====================================================

const radioFields = {};

if (rx.rssi !== undefined && rx.rssi !== null) {
    radioFields.rssi = Number(rx.rssi);
}

if (rx.snr !== undefined && rx.snr !== null) {
    radioFields.snr = Number(rx.snr);
}

// =====================================================
// DATOS Y EVENTOS
// =====================================================

const events = [];

// Agrupa sensores por timestamp
const telemetryMap = new Map();

// Identifica timestamps originales del dispositivo
const originalTimestamps = new Set();

function getTelemetry(timestamp) {

    if (!telemetryMap.has(timestamp)) {
        telemetryMap.set(timestamp, {
            ...radioFields
        });
    }

    return telemetryMap.get(timestamp);
}

// =====================================================
// DECODER
// =====================================================

if (Array.isArray(obj.messages)) {

    for (const group of obj.messages) {

        if (!Array.isArray(group)) continue;

        for (const item of group) {

            if (!item || typeof item !== "object") continue;

            const originalTimestamp =
                parseTimestamp(item.timestamp);

            const timestamp = getTimestamp(item);

            if (originalTimestamp !== null) {
                originalTimestamps.add(timestamp);
            }

            const fields = getTelemetry(timestamp);

            // GPS / sensores

            if (item.type === "Latitude") {
                fields.latitude = Number(item.measurementValue);
            }

            if (item.type === "Longitude") {
                fields.longitude = Number(item.measurementValue);
            }

            if (item.type === "Altitude") {
                fields.altitude = Number(item.measurementValue);
            }

            if (item.type === "Battery") {
                fields.battery = Number(item.measurementValue);
            }

            // Positioning Status

            if (
                item.type === "Positioning Status" &&
                item.measurementValue &&
                typeof item.measurementValue === "object"
            ) {

                if (item.measurementValue.id !== undefined) {
                    fields.positioning_status_id =
                        Number(item.measurementValue.id);
                }

                if (item.measurementValue.statusName !== undefined) {
                    fields.positioning_status =
                        String(item.measurementValue.statusName);
                }
            }

            // Event Status

            if (
                item.type === "Event Status" &&
                Array.isArray(item.measurementValue)
            ) {

                for (const event of item.measurementValue) {

                    if (!event) continue;

                    const id = Number(event.id);
                    let type = null;

                    switch (id) {
                        case 1:
                            type = "start_moving";
                            break;
                        case 2:
                            type = "end_movement";
                            break;
                        case 3:
                            type = "motionless";
                            break;
                        case 4:
                            type = "shock";
                            break;
                        case 5:
                            type = "temperature";
                            break;
                        case 6:
                            type = "light";
                            break;
                        case 7:
                            type = "sos";
                            break;
                        case 8:
                            type = "press_once";
                            break;
                    }

                    if (type) {

                        const originalEventTimestamp =
                            parseTimestamp(event.timestamp) ??
                            originalTimestamp;

                        const eventTimestamp =
                            originalEventTimestamp ?? timestamp;

                        const classification = classifyData(
                            eventTimestamp,
                            originalEventTimestamp !== null
                        );

                        events.push({
                            id: id,
                            type: type,
                            name: event.eventName || type,
                            timestamp: eventTimestamp,
                            ...classification
                        });
                    }
                }
            }
        }
    }
}

// =====================================================
// FALLBACK GPS DEL GATEWAY
// =====================================================

function applyGatewayFallback(fields) {

    if (
        fields.latitude === undefined &&
        rx.location &&
        rx.location.latitude !== undefined &&
        rx.location.longitude !== undefined
    ) {

        fields.latitude = Number(rx.location.latitude);
        fields.longitude = Number(rx.location.longitude);

        if (rx.location.altitude !== undefined) {
            fields.altitude = Number(rx.location.altitude);
        }

        fields.is_gateway_location = 1;

    } else {
        fields.is_gateway_location = 0;
    }
}

// =====================================================
// INFLUXDB
// =====================================================

const influxPoints = [];

// Telemetría: cada grupo conserva su timestamp
for (const [timestamp, fields] of telemetryMap) {

    applyGatewayFallback(fields);

    // Clasificación individual de cada registro
    const classification = classifyData(
        timestamp,
        originalTimestamps.has(timestamp)
    );

    Object.assign(fields, classification);

    influxPoints.push({
        measurement: "Geolocalizadores_LoRa",
        fields: fields,
        tags: {
            deviceName: deviceName,
            devEui: devEui
        },

        // Mantener timestamp original
        timestamp: new Date(timestamp)
    });
}

// =====================================================
// EVENTOS INDEPENDIENTES
// =====================================================

for (const event of events) {

    const timestamp = event.timestamp;

    const fields =
        telemetryMap.get(timestamp) || {};

    const eventFields = {
        event_id: event.id,
        event_name: event.name,
        event_type: event.type,

        // Clasificación temporal del evento
        data_status: event.data_status,
        received_time: event.received_time
    };

    if (event.is_cached !== undefined)
        eventFields.is_cached = event.is_cached;

    if (event.delay_seconds !== undefined)
        eventFields.delay_seconds = event.delay_seconds;

    if (fields.battery !== undefined)
        eventFields.battery = fields.battery;

    if (radioFields.rssi !== undefined)
        eventFields.rssi = radioFields.rssi;

    if (radioFields.snr !== undefined)
        eventFields.snr = radioFields.snr;

    if (fields.latitude !== undefined)
        eventFields.latitude = fields.latitude;

    if (fields.longitude !== undefined)
        eventFields.longitude = fields.longitude;

    if (fields.altitude !== undefined)
        eventFields.altitude = fields.altitude;

    eventFields.is_gateway_location =
        fields.is_gateway_location ?? 0;

    influxPoints.push({
        measurement: "Geolocalizadores_Eventos",
        fields: eventFields,
        tags: {
            deviceName: deviceName,
            devEui: devEui,
            eventType: event.type
        },

        // Mantener timestamp original
        timestamp: new Date(timestamp)
    });
}

// =====================================================
// OUTPUT 1 -> INFLUXDB BATCH
// =====================================================

const influxMsg = influxPoints.length > 0
    ? {
        ...msg,
        payload: influxPoints
    }
    : null;

// =====================================================
// OUTPUT 2 -> EVENTOS / MQTT
// =====================================================

let eventMsg = null;

if (events.length > 0) {

    const latestEntry = Array.from(
        telemetryMap.entries()
    ).sort((a, b) => b[0] - a[0])[0];

    const latestFields = latestEntry?.[1] || {};

    eventMsg = {
        payload: {
            deviceName: deviceName,
            devEui: devEui,

            events: events.map(event => ({
                ...event,
                timestamp: new Date(
                    event.timestamp
                ).toISOString()
            })),

            latitude: latestFields.latitude ?? null,
            longitude: latestFields.longitude ?? null,
            altitude: latestFields.altitude ?? null,

            battery: latestFields.battery ?? null,
            rssi: radioFields.rssi ?? null,
            snr: radioFields.snr ?? null,

            isGatewayLocation:
                latestFields.is_gateway_location === 1,

            // Clasificación de la última telemetría
            is_cached: latestFields.is_cached ?? null,
            delay_seconds: latestFields.delay_seconds ?? null,
            data_status: latestFields.data_status ?? "unknown",

            receivedAt: new Date(
                receivedTimestamp
            ).toISOString(),

            fCnt: payload.fCnt ?? null
        }
    };
}

return [influxMsg, eventMsg];