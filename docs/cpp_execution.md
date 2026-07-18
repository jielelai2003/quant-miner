# Python/C++ Execution Kernel

## Scope

The execution kernel is deliberately smaller than a full exchange order book.
It models the performance-sensitive, deterministic transition from order
events to fills, fees, cash, and per-asset positions.

Each event contains:

- integer asset identifier;
- side (`+1` buy, `-1` sell);
- requested quantity;
- limit price (`0` means market);
- observed market price;
- available quantity at that price.

Rules:

- a buy limit fills only when market price is at or below the limit;
- a sell limit fills only when market price is at or above the limit;
- filled quantity is capped by available quantity;
- fees are charged on absolute filled notional;
- buys reduce cash and sells increase cash;
- short positions and negative cash are allowed in this low-level kernel;
- status is unfilled (`0`), partial (`1`), or filled (`2`);
- invalid sides, prices, quantities, availability, and fees are rejected.

The Python implementation in `qm/execution.py` is the readable reference. The
C++20 implementation in `cpp/` must match it through golden tests before any
performance result is accepted.

## Install from source

Install development dependencies:

```powershell
python -m pip install -e ".[api,dev,research]"
```

The project uses `scikit-build-core`: a normal source install invokes CMake,
builds the pybind11 extension, and installs it as `qm._execution_cpp`. Verify
the installed boundary with:

```powershell
qm cpp-status
```

On Windows, select an installed compiler when the default toolchain is not
discoverable:

```powershell
$env:CMAKE_GENERATOR = "Ninja"
$env:CMAKE_ARGS = "-DCMAKE_CXX_COMPILER=g++.exe"
python -m pip install -e ".[api,dev,research]"
$env:QM_CPP_DLL_DIR = "C:\msys64\ucrt64\bin"
qm cpp-status
```

`QM_CPP_DLL_DIR` is only needed when the selected MinGW toolchain leaves a
runtime DLL dependency outside Python's default search path. MSVC and Linux
builds do not normally require it.

For native CTest development, the `cpp/` directory remains independently
configurable:

```powershell
$pybind11Dir = python -m pybind11 --cmakedir
cmake -S cpp -B build\cpp -Dpybind11_DIR="$pybind11Dir"
cmake --build build\cpp --config Release
ctest --test-dir build\cpp --output-on-failure
```

CI independently verifies source packaging on Python 3.11 and 3.13, native
CTest, Python/C++ golden parity, and the compiled extension inside the
production Docker image. `qm.execution.cpp_available()` reports whether the
installed acceleration boundary is present.

## Benchmark acceptance

The benchmark will use deterministic NumPy arrays and report:

- event count and input bytes;
- fixed seed and event mix;
- warm-ups, individual timing samples, median, and p95;
- events per second for Python and C++;
- speedup;
- compiler and optimization flags;
- exact/all-close parity for every output and final state.

No speedup is documented until the extension builds locally and the golden
parity test passes.

## Verified result: 2026-07-17

The Windows Release build used g++ 16.1.0, C++20, Python 3.13.14, pybind11
3.0.4, and NumPy 2.4.4. Native CTest passed and all nine Python execution
tests—including the compiled golden parity test—passed.

The committed benchmark artifact is
`benchmarks/results/execution_kernel.json`.

Workload:

- 1,000,000 deterministic events;
- 1,000 assets;
- seed 42;
- 37,000,000 input bytes;
- 30% market orders;
- 2.5 basis-point fee;
- one 10,000-event warm-up and five measured runs.

Results:

| Kernel | Median seconds | p95 seconds | Events/second |
| --- | ---: | ---: | ---: |
| Python | 1.090921 | 1.342346 | 916,656.58 |
| C++ | 0.034100 | 0.039784 | 29,325,513.21 |

The measured median speedup is **31.992 times**. Exact status arrays and
position keys match; all numeric event outputs and final state match at an
absolute tolerance of `1e-9`.
