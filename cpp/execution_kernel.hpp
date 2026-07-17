#pragma once

#include <cstdint>
#include <unordered_map>
#include <vector>

namespace qm {

enum class FillStatus : std::int8_t {
    unfilled = 0,
    partial = 1,
    filled = 2,
};

struct Event {
    std::int32_t asset_id;
    std::int8_t side;
    double quantity;
    double limit_price;
    double market_price;
    double available_quantity;
};

struct EventResult {
    double filled_quantity;
    double fill_price;
    double fee;
    double cash_after;
    double position_after;
    FillStatus status;
};

struct ExecutionResult {
    std::vector<EventResult> events;
    double final_cash;
    std::unordered_map<std::int32_t, double> final_positions;
};

ExecutionResult execute_events(
    const std::vector<Event>& events,
    double initial_cash,
    double fee_bps
);

}  // namespace qm

