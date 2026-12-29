#!/bin/bash
# Builds the small ffmpeg that comes with the app: only audiobook formats, plus libopus with the
# signal and bandwidth options that a normal ffmpeg does not have (see the patches). Another patch
# makes writing long m4b files much faster on Windows, where a list was copied for every 1024 packets.
#
#   ./build.sh linux     makes ../bin/ffmpeg and ../bin/ffprobe
#   ./build.sh windows   makes ../bin/ffmpeg.exe and ../bin/ffprobe.exe, also on Linux
#
# On Debian or Ubuntu this needs: build-essential cmake nasm pkg-config zlib1g-dev
# and for Windows: gcc-mingw-w64-x86-64 g++-mingw-w64-x86-64 libz-mingw-w64-dev
#
# Packages for Linux have no internet while they are built. They put opus.tar.gz and ffmpeg.tar.gz into WORK/linux
# before, and set SHARED=1 to use the libraries of the system, because many have no static ones.
set -euo pipefail

FFMPEG=9.1
OPUS=1.6.1
target=${1:-linux}
here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$here/build}/$target
export GIT_CEILING_DIRECTORIES=$work    # or ffmpeg takes the tag of this repository as its version
mkdir -p "$work" "$here/../bin"
cd "$work"

unpack() {      # name, address
    [ -f "$1.tar.gz" ] || { curl -fsSL -o "$1.part" "$2" && mv "$1.part" "$1.tar.gz"; }
    mkdir "$1"
    tar xzf "$1.tar.gz" -C "$1" --strip-components=1
}
[ -d opus ] || {
    unpack opus "https://github.com/xiph/opus/archive/refs/tags/v$OPUS.tar.gz"
    echo "PACKAGE_VERSION=\"$OPUS\"" > opus/package_version
}
[ -d ffmpeg ] || {
    unpack ffmpeg "https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n$FFMPEG.tar.gz"
    for change in "$here"/*.patch; do
        patch -d ffmpeg -p1 < "$change"
    done
}

cross=() ext= static=(--extra-ldflags=-static)
[ -z "${SHARED:-}" ] || static=()
if [ "$target" = windows ]; then
    ext=.exe
    prefix=x86_64-w64-mingw32
    cmake_cross=(-DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=AMD64 -DCMAKE_C_COMPILER=$prefix-gcc
                 -DOPUS_STACK_PROTECTOR=OFF -DOPUS_FORTIFY_SOURCE=OFF)
    cross=(--enable-cross-compile --cross-prefix=$prefix- --arch=x86_64 --target-os=mingw32 --pkg-config=pkg-config)
fi
cmake -S opus -B opus-build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DOPUS_BUILD_PROGRAMS=OFF \
    -DCMAKE_INSTALL_PREFIX="$work/out" -DCMAKE_INSTALL_LIBDIR=lib ${cmake_cross[@]+"${cmake_cross[@]}"}
cmake --build opus-build -j "$(nproc)" --target install

cd ffmpeg
PKG_CONFIG_LIBDIR="$work/out/lib/pkgconfig" ./configure "${cross[@]}" \
    --disable-everything --disable-autodetect --disable-doc --disable-debug --disable-network \
    --disable-ffplay --disable-avdevice --enable-zlib --enable-libopus \
    --pkg-config-flags=--static ${static[@]+"${static[@]}"} \
    --enable-protocol=file,pipe \
    --enable-demuxer=mov,mp3,ogg,flac,matroska,aac,wav \
    --enable-muxer=mp4,opus,adts,image2pipe,pcm_s16le,null \
    --enable-decoder=aac,aac_latm,mp3float,mp2float,libopus,vorbis,flac,alac,ac3,eac3,pcm_s16le,pcm_s24le,pcm_f32le,mjpeg,png,bmp,webp \
    --enable-parser=aac,aac_latm,mpegaudio,opus,vorbis,flac,ac3,mjpeg,png,webp \
    --enable-encoder=libopus,aac,pcm_s16le \
    --enable-filter=concat,aresample,aformat,anull,atrim,abuffer,abuffersink \
    --enable-bsf=aac_adtstoasc
make -j "$(nproc)"
for tool in ffmpeg ffprobe; do
    cp "$tool$ext" "$here/../bin/"
done
echo "Done: $(ls -1 "$here/../bin" | tr '\n' ' ')"
