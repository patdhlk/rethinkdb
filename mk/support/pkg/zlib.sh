
version=1.4

src_url=https://github.com/madler/zlib/releases/download/v$version/zlib-$version.tar.gz
src_url_sha256=02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584

pkg_install-include () {
    mkdir -p "$install_dir/include"
    cp "$src_dir/zconf.h" "$src_dir/zlib.h" "$install_dir/include"
}

pkg_install-windows () {
    pkg_copy_src_to_build

    local flags=
    if [[ "$DEBUG" = 1 ]]; then
        flags=RUNTIME=-MTd
    fi

    in_dir "$build_dir" with_vs_env nmake -f 'win32\Makefile.msc' clean all $flags

    cp "$build_dir/zlib.lib" "$windows_deps_libs/"
}
