// Contrato de intenção do enxame físico (MQTT, BLE, LoRa).
// Header compartilhado. Não é firmware de placa e não substitui o yby-watch (D16).
// Requer ArduinoJson 7+. Sem alocação de modelo e sem I/O: só serializa e valida.
//
// Tópico MQTT: yby/swarm/intent/<sensor>
// Tetos do JSON serializado: MQTT 1024, BLE 180, LoRa 220.

#pragma once

#include <ArduinoJson.h>

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if !defined(ARDUINOJSON_VERSION_MAJOR) || ARDUINOJSON_VERSION_MAJOR < 7
#error "yby_swarm_protocol.h requires ArduinoJson 7 or newer"
#endif

namespace yby {
namespace swarm {

static const char kTopicPrefix[] = "yby/swarm/intent/";
static const size_t kMqttMaxBytes = 1024;
static const size_t kBleMaxBytes = 180;
static const size_t kLoraMaxBytes = 220;
static const size_t kNodeIdMax = 63;
static const size_t kIntentMax = 32;
static const size_t kArgsJsonMax = 384;
static const size_t kMaxArgProperties = 8;

enum class Transport : uint8_t { Mqtt = 0, Ble = 1, Lora = 2, Invalid = 255 };

struct SwarmIntent {
    char sensor[kNodeIdMax + 1];
    float confidence;
    char intent[kIntentMax + 1];
    char args_json[kArgsJsonMax + 1];
    char execution_node[kNodeIdMax + 1];
    Transport transport;
};

inline bool node_id_ok(const char* id) {
    if (id == nullptr) {
        return false;
    }
    const size_t n = strlen(id);
    if (n < 2 || n > kNodeIdMax) {
        return false;
    }
    const char c0 = id[0];
    if (!((c0 >= 'a' && c0 <= 'z') || (c0 >= '0' && c0 <= '9'))) {
        return false;
    }
    for (size_t i = 1; i < n; ++i) {
        const char c = id[i];
        const bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
        if (!ok) {
            return false;
        }
    }
    return true;
}

inline bool intent_ok(const char* intent) {
    static const char* const kAllowed[] = {
        "capture_context",
        "capture_audio",
        "capture_vision",
        "publish_telemetry",
        "display_status",
        "lora_relay",
        "ble_advertise",
        "confirm_action",
        "power_sleep",
        "route_intent",
    };
    if (intent == nullptr) {
        return false;
    }
    for (size_t i = 0; i < sizeof(kAllowed) / sizeof(kAllowed[0]); ++i) {
        if (strcmp(intent, kAllowed[i]) == 0) {
            return true;
        }
    }
    return false;
}

inline Transport parse_transport(const char* text) {
    if (text == nullptr) {
        return Transport::Invalid;
    }
    if (strcmp(text, "mqtt") == 0) {
        return Transport::Mqtt;
    }
    if (strcmp(text, "ble") == 0) {
        return Transport::Ble;
    }
    if (strcmp(text, "lora") == 0) {
        return Transport::Lora;
    }
    return Transport::Invalid;
}

inline const char* transport_name(Transport transport) {
    switch (transport) {
        case Transport::Mqtt:
            return "mqtt";
        case Transport::Ble:
            return "ble";
        case Transport::Lora:
            return "lora";
        default:
            return "";
    }
}

inline size_t max_bytes_for(Transport transport) {
    switch (transport) {
        case Transport::Mqtt:
            return kMqttMaxBytes;
        case Transport::Ble:
            return kBleMaxBytes;
        case Transport::Lora:
            return kLoraMaxBytes;
        default:
            return 0;
    }
}

// Monta yby/swarm/intent/<node_id>. Retorna false se o id ou o buffer falhar.
inline bool topic_for_node(const char* node_id, char* out, size_t out_len) {
    if (out == nullptr || out_len == 0 || !node_id_ok(node_id)) {
        return false;
    }
    const size_t prefix = strlen(kTopicPrefix);
    const size_t id_len = strlen(node_id);
    if (prefix + id_len + 1 > out_len) {
        return false;
    }
    memcpy(out, kTopicPrefix, prefix);
    memcpy(out + prefix, node_id, id_len + 1);
    return true;
}

inline bool copy_cstr(char* dst, size_t dst_len, const char* src) {
    if (dst == nullptr || dst_len == 0 || src == nullptr) {
        return false;
    }
    const size_t n = strlen(src);
    if (n + 1 > dst_len) {
        return false;
    }
    memcpy(dst, src, n + 1);
    return true;
}

inline bool args_object_ok(JsonObjectConst args) {
    if (args.isNull()) {
        return false;
    }
    size_t count = 0;
    for (JsonPairConst kv : args) {
        if (count >= kMaxArgProperties) {
            return false;
        }
        ++count;
        const char* key = kv.key().c_str();
        if (key == nullptr || key[0] == '\0' || strlen(key) > 32) {
            return false;
        }
        JsonVariantConst value = kv.value();
        if (value.is<JsonObjectConst>() || value.is<JsonArrayConst>()) {
            return false;
        }
        if (!(value.is<const char*>() || value.is<bool>() || value.is<float>() ||
              value.is<double>() || value.is<int>() || value.is<long>() || value.isNull())) {
            return false;
        }
        if (value.is<const char*>()) {
            const char* text = value.as<const char*>();
            if (text == nullptr || strlen(text) > 64) {
                return false;
            }
        }
    }
    return true;
}

inline bool validate(const SwarmIntent& msg) {
    if (!node_id_ok(msg.sensor) || !node_id_ok(msg.execution_node)) {
        return false;
    }
    if (!intent_ok(msg.intent)) {
        return false;
    }
    if (!isfinite(msg.confidence) || msg.confidence < 0.0f || msg.confidence > 1.0f) {
        return false;
    }
    if (msg.transport == Transport::Invalid) {
        return false;
    }
    JsonDocument args_doc;
    const DeserializationError err = deserializeJson(args_doc, msg.args_json);
    if (err || !args_doc.is<JsonObject>()) {
        return false;
    }
    return args_object_ok(args_doc.as<JsonObjectConst>());
}

inline bool keys_exact(JsonObjectConst obj) {
    static const char* const kKeys[] = {
        "sensor", "confidence", "intent", "args", "execution_node", "transport",
    };
    size_t seen = 0;
    for (JsonPairConst kv : obj) {
        bool known = false;
        for (size_t i = 0; i < 6; ++i) {
            if (strcmp(kv.key().c_str(), kKeys[i]) == 0) {
                known = true;
                break;
            }
        }
        if (!known) {
            return false;
        }
        ++seen;
    }
    return seen == 6;
}

// Desserializa e valida. Fail-closed: qualquer desvio zera `out` e retorna false.
inline bool deserialize(const char* json, size_t len, SwarmIntent* out) {
    if (out == nullptr) {
        return false;
    }
    memset(out, 0, sizeof(SwarmIntent));
    out->transport = Transport::Invalid;
    if (json == nullptr || len == 0 || len > kMqttMaxBytes) {
        return false;
    }

    JsonDocument doc;
    const DeserializationError err = deserializeJson(doc, json, len);
    if (err || !doc.is<JsonObject>()) {
        return false;
    }
    JsonObjectConst obj = doc.as<JsonObjectConst>();
    if (!keys_exact(obj)) {
        return false;
    }
    if (!obj["sensor"].is<const char*>() || !obj["intent"].is<const char*>() ||
        !obj["execution_node"].is<const char*>() || !obj["transport"].is<const char*>()) {
        return false;
    }
    if (!obj["confidence"].is<float>() && !obj["confidence"].is<double>() &&
        !obj["confidence"].is<int>()) {
        return false;
    }
    if (!obj["args"].is<JsonObjectConst>()) {
        return false;
    }

    SwarmIntent parsed;
    memset(&parsed, 0, sizeof(parsed));
    if (!copy_cstr(parsed.sensor, sizeof(parsed.sensor), obj["sensor"].as<const char*>())) {
        return false;
    }
    if (!copy_cstr(parsed.intent, sizeof(parsed.intent), obj["intent"].as<const char*>())) {
        return false;
    }
    if (!copy_cstr(
            parsed.execution_node,
            sizeof(parsed.execution_node),
            obj["execution_node"].as<const char*>())) {
        return false;
    }
    parsed.confidence = obj["confidence"].as<float>();
    parsed.transport = parse_transport(obj["transport"].as<const char*>());

    const size_t args_len = serializeJson(obj["args"], parsed.args_json, sizeof(parsed.args_json));
    if (args_len == 0 || args_len >= sizeof(parsed.args_json)) {
        return false;
    }
    if (!validate(parsed)) {
        return false;
    }
    if (len > max_bytes_for(parsed.transport)) {
        return false;
    }
    *out = parsed;
    return true;
}

// Serializa `msg` em `out`. Retorna o número de bytes escritos, ou 0 em falha.
inline size_t serialize(const SwarmIntent& msg, char* out, size_t out_len) {
    if (out == nullptr || out_len == 0 || !validate(msg)) {
        return 0;
    }
    JsonDocument args_doc;
    if (deserializeJson(args_doc, msg.args_json) || !args_doc.is<JsonObject>()) {
        return 0;
    }

    JsonDocument doc;
    doc["sensor"] = msg.sensor;
    doc["confidence"] = msg.confidence;
    doc["intent"] = msg.intent;
    doc["args"] = args_doc.as<JsonObject>();
    doc["execution_node"] = msg.execution_node;
    doc["transport"] = transport_name(msg.transport);

    const size_t needed = measureJson(doc);
    const size_t cap = max_bytes_for(msg.transport);
    if (needed == 0 || needed > cap || needed + 1 > out_len) {
        return 0;
    }
    const size_t written = serializeJson(doc, out, out_len);
    if (written != needed) {
        return 0;
    }
    return written;
}

}  // namespace swarm
}  // namespace yby
