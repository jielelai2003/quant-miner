#include "execution_kernel.hpp"

#include <cstdint>
#include <stdexcept>
#include <vector>

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

namespace py = pybind11;

template <typename T>
using Array = py::array_t<T, py::array::c_style | py::array::forcecast>;

py::dict execute_arrays(
    const Array<std::int32_t>& asset_id,
    const Array<std::int8_t>& side,
    const Array<double>& quantity,
    const Array<double>& limit_price,
    const Array<double>& market_price,
    const Array<double>& available_quantity,
    const double initial_cash,
    const double fee_bps
) {
    const auto size = asset_id.size();
    if (
        side.size() != size || quantity.size() != size || limit_price.size() != size ||
        market_price.size() != size || available_quantity.size() != size
    ) {
        throw std::invalid_argument("All event arrays must have equal length");
    }

    const auto assets = asset_id.unchecked<1>();
    const auto sides = side.unchecked<1>();
    const auto quantities = quantity.unchecked<1>();
    const auto limits = limit_price.unchecked<1>();
    const auto markets = market_price.unchecked<1>();
    const auto available = available_quantity.unchecked<1>();
    std::vector<qm::Event> events;
    events.reserve(size);
    for (py::ssize_t index = 0; index < size; ++index) {
        events.push_back(
            qm::Event{
                assets(index),
                sides(index),
                quantities(index),
                limits(index),
                markets(index),
                available(index),
            }
        );
    }

    const auto result = qm::execute_events(events, initial_cash, fee_bps);
    py::array_t<double> filled(size);
    py::array_t<double> prices(size);
    py::array_t<double> fees(size);
    py::array_t<double> cash(size);
    py::array_t<double> positions(size);
    py::array_t<std::int8_t> statuses(size);
    auto filled_view = filled.mutable_unchecked<1>();
    auto price_view = prices.mutable_unchecked<1>();
    auto fee_view = fees.mutable_unchecked<1>();
    auto cash_view = cash.mutable_unchecked<1>();
    auto position_view = positions.mutable_unchecked<1>();
    auto status_view = statuses.mutable_unchecked<1>();
    for (py::ssize_t index = 0; index < size; ++index) {
        const auto& event = result.events[static_cast<std::size_t>(index)];
        filled_view(index) = event.filled_quantity;
        price_view(index) = event.fill_price;
        fee_view(index) = event.fee;
        cash_view(index) = event.cash_after;
        position_view(index) = event.position_after;
        status_view(index) = static_cast<std::int8_t>(event.status);
    }

    py::dict output;
    output["filled_quantity"] = filled;
    output["fill_price"] = prices;
    output["fee"] = fees;
    output["cash_after"] = cash;
    output["position_after"] = positions;
    output["status"] = statuses;
    output["final_cash"] = result.final_cash;
    output["final_positions"] = result.final_positions;
    return output;
}

PYBIND11_MODULE(_execution_cpp, module) {
    module.doc() = "Quant Miner C++ execution kernel";
    module.def(
        "execute_events",
        &execute_arrays,
        py::arg("asset_id"),
        py::arg("side"),
        py::arg("quantity"),
        py::arg("limit_price"),
        py::arg("market_price"),
        py::arg("available_quantity"),
        py::arg("initial_cash") = 1'000'000.0,
        py::arg("fee_bps") = 0.0
    );
}

