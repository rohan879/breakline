#!/usr/bin/env bash
# One-off NixOS benchmark. Keep all downloads and builds outside the workspace.
# Input data © Environment Agency, Open Government Licence v3.0.
# The origin is the UK National Grid. Only this reach of the Severn is supported.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${BREAKLINE_WORK:-$(mktemp -d -t bewdley.XXXXXXXX)}
echo "Working directory $work"
mkdir -p "$work"
cd "$work"
unset DX HOURS END DSET FRIC FALL BED REPS DT
export OPENBLAS_NUM_THREADS=1
fetch() {
    if [[ ! -s "$1" ]]; then
        curl -fLsS --max-time 120 --retry 2 "$2" -o "$1.part"
        mv "$1.part" "$1"
    fi
}
fetch arc.tif 'https://utility.arcgis.com/usrsvcs/servers/f9c4694d7d5140638536c4afe4119e6d/rest/services/LIDAR/LIDAR_Composite_1m_DTM/ImageServer/exportImage?bbox=377350,274850,379150,276650&bboxSR=27700&imageSR=27700&size=1800,1800&format=tiff&pixelType=F32&renderingRule=%7B%22rasterFunction%22%3A%22None%22%7D&f=image'
fetch floods.json 'https://environment.data.gov.uk/spatialdata/recorded-flood-outlines/ogc/features/v1/collections/Recorded_Flood_Outlines/items?f=json&bbox=-2.334,52.372,-2.310,52.388&limit=200'
for item in flow-i-900-m3s level-i-900-m; do
    url="https://environment.data.gov.uk/hydrology/id/measures/8820d897-a09e-4857-8095-5834fee6962f-${item}-qualified/readings"
    fetch "nov-${item}.json" "$url?mineq-date=2000-10-27&max-date=2000-11-16&_limit=5000"
    fetch "oct-${item}.json" "$url?mineq-date=1998-10-24&max-date=1998-11-03&_limit=5000"
done
cp "$here"/{bench.py,fast.cpp,fast.py,assess.py,finer.py,setback.py} .
nix shell --impure --expr 'let pkgs = import (builtins.getFlake "nixpkgs") {}; in pkgs.python3.withPackages (p: [ p.numpy p.rasterio p.shapely p.pyproj ])' --command bash -c 'command -v python3 > py'
python=$(cat py)
g++ -std=c++17 -O3 -ffast-math -march=native -mprefer-vector-width=512 -shared -fPIC -fopenmp fast.cpp -o libscreen.so
"$python" assess.py 30 thirty | tee timing.log
DSET=oct END=1998-10-30T18:00:00 "$python" assess.py
HOURS=6 "$python" assess.py 3 six
HOURS=48 "$python" assess.py 1 full48
HOURS=48 "$python" setback.py back48
if [[ ${1:-} == --reference ]]; then
    rev=46e5991993d09c8ca1b0eeac3ce99e8e19cd6df1
    fetch source.tar.gz "https://codeload.github.com/Dewberry/lisflood-fp/tar.gz/$rev"
    tar -xzf source.tar.gz
    s=lisflood-fp-$rev/lisflood
    sed 's/set(_NETCDF 1)/set(_NETCDF 0)/' "$s/config.default.cmake" > local.cmake
    nix build --no-link --print-out-paths 'nixpkgs#numactl^dev,out' > numpaths
    lib=$(grep -v dev numpaths | head -1)
    dev=$(grep dev numpaths | head -1)
    nix shell nixpkgs#cmake --command cmake -S "$s" -B build -D_CONFIG="$PWD/local.cmake" -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_CXX_FLAGS="-march=native -include cstdint" -DNUMA_LIBRARIES="$lib/lib/libnuma.so" -DNUMA_INCLUDE_DIRS="$dev/include"
    nix shell nixpkgs#cmake --command cmake --build build --target lisflood -j8
    "$python" bench.py stable8
    "$python" bench.py wall8 batch
    "$python" fast.py check8
    DX=4 "$python" finer.py
    DSET=oct END=1998-10-30T18:00:00 "$python" bench.py other8
    DX=16 "$python" bench.py stable16
    DX=16 REPS=3 "$python" bench.py wall16 batch
fi
