# clice

This is a packaging of [clice](https://docs.clice.io/clice/), a C/C++ language
server built on LLVM/Clang, for PyPI. The wheels carry the binaries and
resource directory clice's own CI built and tested; this repository only
packages them, and is not the upstream project.

`pip install clice` puts the program in the environment's `bin` (`Scripts` on
Windows), its clang resource directory (`lib/clang/<major>`) in the environment
prefix, where clice looks for it beside the directory holding its program, and
the release's English and Chinese documentation in `share/doc/clice`. The
Apache-2.0 license is installed alongside the distribution metadata.

Wheels: Linux x86_64 and aarch64 (glibc 2.17 or newer), macOS 13 or newer
(x86_64, arm64), Windows (x86_64, arm64). Source:
[clice-io/clice](https://github.com/clice-io/clice), Apache-2.0.
