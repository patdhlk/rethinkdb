# gtest is only used by the unit tests. Current MSVC needs a recent version, which
# requires C++17; the other platforms build as C++11, which 1.8.1 still supports.
if [[ "$OS" = Windows ]]; then
    version=1.17.0
    src_url=https://github.com/google/googletest/releases/download/v$version/googletest-$version.tar.gz
    src_url_sha256=65fab701d9829d38cb77c14acdc431d2108bfdbf8979e40eb8ae567edf10b27c
else
    version=1.8.1
    src_url=https://github.com/google/googletest/archive/release-$version.tar.gz
    src_url_sha256=9bf1fe5182a604b4135edc1a425ae356c9ad15e9b23f9f12a02e80184c3a249c
fi

pkg_install-include () {
    test -e "$install_dir/include" && rm -rf "$install_dir/include"
    if [[ -e "$src_dir/googletest/include" ]]; then
        mkdir -p "$install_dir/include"
        cp -vRL "$src_dir/googletest/include/." "$install_dir/include"
    fi
}

pkg_install () {
    pkg_copy_src_to_build
    $EXTERN_MAKE -C "$build_dir/googletest/make" gtest.a
    mkdir -p "$install_dir/lib"
    cp "$build_dir/googletest/make/gtest.a" "$install_dir/lib/libgtest.a"
}

pkg_install-windows () {
    pkg_copy_src_to_build

    # Configure from the top-level directory: the googletest
    # subdirectory can no longer be configured on its own, because
    # GOOGLETEST_VERSION is only set by the top-level CMakeLists.txt.
    rm -rf "$build_dir"/{CMakeCache.txt,CMakeFiles}
    # RethinkDB links the static runtime (/MT, /MTd), so gtest has to as well.
    in_dir "$build_dir" "$CMAKE" -G "Visual Studio 17 2022" -T "v143" -A "$PLATFORM" \
        -DBUILD_GMOCK=OFF -DINSTALL_GTEST=OFF \
        '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded$<$<CONFIG:Debug>:Debug>' .
    in_dir "$build_dir" "$CMAKE" --build . --config "$CONFIGURATION" --target gtest

    # The debug library no longer has a "d" suffix
    cp "$build_dir/lib/$CONFIGURATION/gtest.lib" "$windows_deps_libs/gtest.lib"
}
