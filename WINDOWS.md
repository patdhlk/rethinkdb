# Building the Windows version of RethinkDB

## Requirements

### [Visual Studio 2022](https://visualstudio.microsoft.com/vs)
> **Note**
> VS must be installed in default directory (any drive)

* In installer tick desktop C++ workload, which includes:
* MSVC v143
* A Windows 10 or Windows 11 SDK (the latest installed one is used)
* CMake tool

### [Cygwin](https://cygwin.com/install.html)
> **Warning**
> Make sure that `perl` package IS NOT installed in cygwin! (Some packages,
> such as `git`, pull it in. If it is installed, put Strawberry Perl ahead of
> Cygwin's `/usr/bin` in `PATH`.)

Additional Cygwin packages:
* make
* curl
* wget
* patch

### [Strawberry Perl](https://strawberryperl.com/) (Required for OpenSSL)
Install and make sure it's added to PATH

### [Premake5](https://premake.github.io/download/) (Required for quickjspp)
Download, unpack anywhere and add to PATH

## Build Instructions

From a Cygwin shell:

```
./configure

make -j$(nproc)
```

Will first download and build the libraries that RethinkDB needs, then
build RethinkDB itself and place it in `build\Release_x64\rethinkdb.exe`

If `make` complains about missing files in `mk/gen`, run `mkdir mk/gen` manually.
Then run `make -j` again.
