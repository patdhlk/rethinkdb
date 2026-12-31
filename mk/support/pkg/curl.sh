
version=8.24.0

src_url=https://github.com/curl/curl/releases/download/curl-${version//./_}/curl-$version.tar.gz
src_url_sha256=879678355aba249bff88332d297dae28c606dbd435720faa52d166c2abf15ef4

pkg_configure () {
    local prefix
    local openssl_version
    local ssl_option
    prefix="$(niceabspath "$install_dir")"
    if [[ "$CROSS_COMPILING" = 1 ]]; then
        configure_flags="--host=$($CXX -dumpmachine)"
    fi
    if will_fetch openssl; then
        openssl_version=$(./mk/support/pkg/pkg.sh version openssl)
        ssl_option="--with-openssl="$(niceabspath "$root_build_dir/external/openssl_$openssl_version")
    else
        ssl_option="--with-openssl"
    fi

    in_dir "$build_dir" ./configure --prefix="$prefix" --without-gnutls --without-nghttp2 --without-ngtcp2 --without-nghttp3 "$ssl_option" --without-libpsl --without-libidn2 --without-brotli --without-zstd --without-libssh2 --without-libgsasl --disable-ldap --disable-docs --disable-shared ${configure_flags:-}
}

pkg_install-include () {
    pkg_copy_src_to_build
    pkg_configure
    $EXTERN_MAKE -C "$build_dir/include" install
}

pkg_install-include-windows () {
    mkdir -p "$windows_deps/include/curl"
    cp -vL "$src_dir/include/curl"/*.h  "$windows_deps/include/curl/"
    mkdir -p "$install_dir/include"
}

pkg_install-windows () {
    pkg_copy_src_to_build

    rm -rf "$build_dir"/{CMakeCache.txt,CMakeFiles}
    # Schannel makes r.http trust the certificates that Windows trusts.
    in_dir "$build_dir" "$CMAKE" -G "Visual Studio 17 2022" -T "v143" -A "$PLATFORM" \
        -DBUILD_SHARED_LIBS=OFF -DBUILD_STATIC_LIBS=ON -DBUILD_CURL_EXE=OFF \
        -DBUILD_TESTING=OFF -DBUILD_LIBCURL_DOCS=OFF -DBUILD_MISC_DOCS=OFF -DENABLE_CURL_MANUAL=OFF \
        -DCURL_STATIC_CRT=ON -DCMAKE_DEBUG_POSTFIX= \
        -DCURL_USE_SCHANNEL=ON -DUSE_WIN32_IDN=ON -DCURL_DISABLE_LDAP=ON \
        -DCURL_ZLIB=OFF -DCURL_BROTLI=OFF -DCURL_ZSTD=OFF -DUSE_NGHTTP2=OFF \
        -DCURL_USE_LIBPSL=OFF -DCURL_USE_LIBSSH2=OFF .
    in_dir "$build_dir" "$CMAKE" --build . --config "$CONFIGURATION" --target libcurl_static

    cp "$build_dir/lib/$CONFIGURATION/libcurl.lib" "$windows_deps_libs/curl.lib"
}

pkg_install () {
    pkg_copy_src_to_build

    pkg_configure

    # install the libraries
    $EXTERN_MAKE -C "$build_dir/lib" install-libLTLIBRARIES

    # install the curl-config script
    $EXTERN_MAKE -C "$build_dir" install-binSCRIPTS
}

pkg_depends () {
    if [[ "$OS" != Windows ]]; then
        local deps='zlib'
        if will_fetch openssl; then
            echo $deps openssl
        else
            echo $deps
        fi
    fi
}

pkg_link-flags () {
    local ret=''
    out () { ret="$ret$@ " ; }
    out_openssl () {
        if will_fetch openssl; then
            out `pkg link-flags openssl ssl`
        else
            out -l$1
        fi
    }
    local flags
    local dl_libs=''
    flags="`"$install_dir/bin/curl-config" --static-libs`"
    for flag in $flags; do
        case "$flag" in
            -lz)      out `pkg link-flags zlib z` ;;
            -lssl)    out_openssl ssl ;;
            -lcrypto) out_openssl crypto ;;
            -ldl)     dl_libs=-ldl;; # Linking may fail if -ldl isn't last
            -lrt)     out "$flag" ;;
            -l*)      if ! [[ $LDFLAGS =~ (^| )"$flag"($| ) ]]; then
                          echo "$LDFLAGS ||||| $flag" >&2
                          echo "Warning: '$pkg' links with '$flag'" >&2
                      fi
                      out "$flag" ;;
            *)        out "$flag" ;;
        esac
    done
    echo "$ret" $dl_libs
}
