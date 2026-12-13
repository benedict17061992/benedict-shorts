#!/usr/bin/env bash
set -euo pipefail
# GPL FFmpeg/x264 standalone executable; corresponding sources retained separately.
ROOT="$(cd "$(dirname "$0")" && pwd)"
SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Android SDK not configured}}"
NDK="${ANDROID_NDK_LATEST_HOME:-}"
if [ ! -d "$NDK/toolchains/llvm/prebuilt/linux-x86_64" ]; then
  NDK="$(find "$SDK/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
fi
BIN="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
SYSROOT="$NDK/toolchains/llvm/prebuilt/linux-x86_64/sysroot"
test -x "$BIN/aarch64-linux-android29-clang"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$ROOT/third-party-sources" "$ROOT/app/src/main/jniLibs/arm64-v8a" "$ROOT/app/src/main/assets/licenses"
cd "$WORK"
curl --fail --retry 3 --location https://ffmpeg.org/releases/ffmpeg-8.1.3.tar.xz -o ffmpeg-8.1.3.tar.xz
tar -xf ffmpeg-8.1.3.tar.xz
git clone --depth 1 --branch stable https://code.videolan.org/videolan/x264.git x264
PREFIX="$WORK/prefix"
cd x264
git rev-parse HEAD > "$ROOT/third-party-sources/x264-commit.txt"
git archive --format=tar.gz -o "$ROOT/third-party-sources/x264-source.tar.gz" HEAD
cp COPYING "$ROOT/app/src/main/assets/licenses/x264-COPYING.txt"
CC="$BIN/aarch64-linux-android29-clang" AR="$BIN/llvm-ar" RANLIB="$BIN/llvm-ranlib" STRIP="$BIN/llvm-strip" ./configure \
 --host=aarch64-linux-android --sysroot="$SYSROOT" --prefix="$PREFIX" --enable-static --enable-pic --disable-cli --disable-opencl
make -j"$(nproc)"
make install
cd "$WORK/ffmpeg-8.1.3"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
./configure --arch=aarch64 --cpu=armv8-a --target-os=android --enable-cross-compile \
 --cc="$BIN/aarch64-linux-android29-clang" --cxx="$BIN/aarch64-linux-android29-clang++" --ar="$BIN/llvm-ar" \
 --ranlib="$BIN/llvm-ranlib" --strip="$BIN/llvm-strip" --nm="$BIN/llvm-nm" --sysroot="$SYSROOT" \
 --extra-cflags="-I$PREFIX/include -fPIE" --extra-ldflags="-L$PREFIX/lib -pie -Wl,-z,max-page-size=16384" \
 --pkg-config-flags=--static --enable-gpl --enable-libx264 --enable-pic --enable-static --disable-shared \
 --disable-doc --disable-debug --disable-ffplay --disable-ffprobe --disable-avdevice --disable-network --disable-autodetect \
 --disable-everything --enable-ffmpeg --enable-zlib \
 --enable-protocol=file,pipe --enable-demuxer=mov,png_pipe,image2 \
 --enable-decoder=h264,hevc,mpeg4,vp8,vp9,av1,aac,mp3,png,pcm_s16le,pcm_s24le,pcm_s32le,opus,vorbis \
 --enable-parser=h264,hevc,mpeg4video,aac,mpegaudio,vp8,vp9,av1,opus,png \
 --enable-muxer=mp4 --enable-encoder=libx264,aac \
 --enable-filter=scale,pad,setsar,overlay,format,aformat,aresample,trim,atrim,null,anull,fps,setpts,asetpts
make -j"$(nproc)" ffmpeg
cp ffmpeg "$ROOT/app/src/main/jniLibs/arm64-v8a/libbenedict_ffmpeg.so"
"$BIN/llvm-readelf" -h -l "$ROOT/app/src/main/jniLibs/arm64-v8a/libbenedict_ffmpeg.so"
cp COPYING.GPLv2 "$ROOT/app/src/main/assets/licenses/FFmpeg-COPYING.GPLv2.txt"
cp "$WORK/ffmpeg-8.1.3.tar.xz" "$ROOT/third-party-sources/"
cp "$ROOT/build-ffmpeg.sh" "$ROOT/third-party-sources/"
