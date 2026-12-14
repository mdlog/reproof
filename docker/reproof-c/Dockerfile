# Sandbox image for the C memory-safety oracle: clang, its ASan/UBSan runtimes and
# llvm-symbolizer, all from one pinned LLVM release, so crash reports read the same on
# every validator. Nothing is fetched at run time (the container has no network).
ARG BASE=ubuntu:24.04@sha256:66460d557b25769b102175144d538d88219c077c678a49af4afca6fbfc1b5252

# llvm-symbolizer ships in the llvm-18 package with ~115 MB of tools the oracle never uses;
# take the one binary out of the .deb instead of installing the package.
FROM ${BASE} AS symbolizer
ARG LLVM_PKG=1:18.1.3-1ubuntu1
RUN apt-get update && cd /tmp && apt-get download llvm-18=${LLVM_PKG} \
 && dpkg-deb -x llvm-18_*.deb /x && test -x /x/usr/lib/llvm-18/bin/llvm-symbolizer

FROM ${BASE}
ARG LLVM_PKG=1:18.1.3-1ubuntu1
# The LLVM packages are pinned to the noble release version. python3 (the oracle's interpreter)
# and libcurl (needed by llvm-symbolizer) follow the base image's security updates.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      clang-18=${LLVM_PKG} \
      libclang-rt-18-dev=${LLVM_PKG} \
      libcurl4t64 \
      python3 \
 && apt-get clean && rm -rf /var/lib/apt/lists/* /usr/share/doc /usr/share/man
COPY --from=symbolizer /x/usr/lib/llvm-18/bin/llvm-symbolizer /usr/lib/llvm-18/bin/llvm-symbolizer
ENV REPROOF_CC=/usr/lib/llvm-18/bin/clang \
    REPROOF_SYMBOLIZER=/usr/lib/llvm-18/bin/llvm-symbolizer \
    HOME=/opt/reproof LC_ALL=C.UTF-8
# One throwaway build proves the compiler, the sanitizer runtimes and the symbolizer all work.
RUN mkdir -p /opt/reproof \
 && printf '#include <stdlib.h>\nint main(void){volatile char *p=malloc(4);p[4]=1;return 0;}\n' > /tmp/warm.c \
 && "$REPROOF_CC" -fsanitize=address,undefined -fno-sanitize-recover=all -g -O1 /tmp/warm.c -o /tmp/warm \
 && { ASAN_OPTIONS=detect_leaks=0:exitcode=77:external_symbolizer_path=$REPROOF_SYMBOLIZER /tmp/warm 2>/tmp/warm.log; \
      test $? -eq 77; } \
 && { grep -q 'SUMMARY: AddressSanitizer: heap-buffer-overflow /tmp/warm.c' /tmp/warm.log || { cat /tmp/warm.log; exit 1; }; } \
 && rm -f /tmp/warm /tmp/warm.c /tmp/warm.log && chmod -R a+rX /opt/reproof
COPY c_oracle.py /opt/reproof/c_oracle.py
ENTRYPOINT ["python3", "/opt/reproof/c_oracle.py"]
