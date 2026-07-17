#include "execution_kernel.hpp"

#include <algorithm>
#include <stdexcept>
#include <string>

namespace qm {

ExecutionResult execute_events(
    const std::vector<Event>& events,
    const double initial_cash,
    const double fee_bps
) {
    if (fee_bps < 0.0) {
        throw std::invalid_argument("fee_bps must be non-negative");
    }

    ExecutionResult output;
    output.events.reserve(events.size());
    output.final_cash = initial_cash;
    for (std::size_t index = 0; index < events.size(); ++index) {
        const auto& event = events[index];
        if (event.side != -1 && event.side != 1) {
            throw std::invalid_argument("side must be +1 or -1 at event " + std::to_string(index));
        }
        if (
            event.quantity <= 0.0 || event.market_price <= 0.0 ||
            event.available_quantity < 0.0 || event.limit_price < 0.0
        ) {
            throw std::invalid_argument("invalid quantity or price at event " + std::to_string(index));
        }

        const bool market_order = event.limit_price == 0.0;
        const bool buy_crosses = event.side == 1 && event.market_price <= event.limit_price;
        const bool sell_crosses = event.side == -1 && event.market_price >= event.limit_price;
        const double fill = market_order || buy_crosses || sell_crosses
            ? std::min(event.quantity, event.available_quantity)
            : 0.0;
        const double fee = fill * event.market_price * fee_bps / 10'000.0;
        auto& position = output.final_positions[event.asset_id];
        position += static_cast<double>(event.side) * fill;
        output.final_cash -= static_cast<double>(event.side) * fill * event.market_price + fee;

        const auto status = fill == event.quantity
            ? FillStatus::filled
            : fill > 0.0 ? FillStatus::partial : FillStatus::unfilled;
        output.events.push_back(
            EventResult{
                fill,
                fill > 0.0 ? event.market_price : 0.0,
                fee,
                output.final_cash,
                position,
                status,
            }
        );
    }
    return output;
}

}  // namespace qm

