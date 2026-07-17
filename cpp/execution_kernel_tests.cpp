#include "execution_kernel.hpp"

#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

bool close(const double left, const double right) {
    return std::abs(left - right) < 1e-9;
}

void require(const bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

}  // namespace

int main() {
    try {
        const std::vector<qm::Event> events{
            {1, 1, 10.0, 0.0, 100.0, 10.0},
            {1, -1, 8.0, 101.0, 102.0, 3.0},
            {2, 1, 4.0, 99.0, 100.0, 4.0},
        };
        const auto result = qm::execute_events(events, 10'000.0, 5.0);
        require(result.events.size() == 3, "unexpected result size");
        require(result.events[0].status == qm::FillStatus::filled, "market order should fill");
        require(result.events[1].status == qm::FillStatus::partial, "liquidity cap should partially fill");
        require(result.events[2].status == qm::FillStatus::unfilled, "non-crossing limit should not fill");
        require(close(result.events[0].fee, 0.5), "incorrect fee");
        require(close(result.final_positions.at(1), 7.0), "incorrect asset-one position");
        require(close(result.final_positions.at(2), 0.0), "incorrect asset-two position");
        require(close(result.final_cash, 9'305.347), "incorrect final cash");

        bool rejected = false;
        try {
            qm::execute_events({qm::Event{1, 0, 1.0, 0.0, 1.0, 1.0}}, 0.0, 0.0);
        } catch (const std::invalid_argument&) {
            rejected = true;
        }
        require(rejected, "invalid side was not rejected");
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
