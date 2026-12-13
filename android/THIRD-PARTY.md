# Third-party renderer
Benedict Shorts calls a standalone FFmpeg executable compiled with libx264 (GPL-2.0-or-later). FFmpeg and x264 are independently licensed; the app invokes the executable as a separate process.
The corresponding upstream sources for each APK build, x264 revision, and build script are included in the separate GitHub Actions artifact `Benedict-FFmpeg-Sources`. The build script is `android/build-ffmpeg.sh`.
FFmpeg: https://ffmpeg.org/
x264: https://www.videolan.org/developers/x264.html
License copies are packaged under assets/licenses/.
