FROM docker.io/ubuntu:26.04 AS bazel-base

# Make sure apt-get doesn't prompt for stuff like our time zone, etc.
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update; \
    apt-get install -y locales; \
    apt-get install -y --no-install-recommends \
        gosu tini \
        locales openssh-client gnupg ca-certificates apt-transport-https \
        zip wget curl git \
        gdb build-essential  \
        ninja-build \
        libelf-dev libffi-dev gcc-multilib libmpfr-dev libpfm4-dev \
        cmake \
        # for llvm-libc tests that build mpfr and gmp from source
        autoconf automake libtool \
        python3 python3-psutil python3-pip python3-setuptools \
        lsb-release software-properties-common \
        swig python3-dev libedit-dev libncurses5-dev libxml2-dev liblzma-dev golang rsync jq \
        # for libc++ tests that use the timezone database of the chrono header
        tzdata \
        # for llvm installation script
        sudo

# LLVM must be installed after prerequsite packages.
ENV LLVM_VERSION=22
RUN echo 'install llvm ${LLVM_VERSION}' && \
    wget --no-verbose https://apt.llvm.org/llvm.sh && \
    chmod +x llvm.sh && \
    ./llvm.sh ${LLVM_VERSION} && \
    apt-get update && \
    apt-get install -y clang-${LLVM_VERSION} clang-format-${LLVM_VERSION} clang-tidy-${LLVM_VERSION} lld-${LLVM_VERSION} && \
    ln -s /usr/bin/clang-${LLVM_VERSION} /usr/bin/clang && \
    ln -s /usr/bin/clang++-${LLVM_VERSION} /usr/bin/clang++ && \
    ln -s /usr/bin/clang-tidy-${LLVM_VERSION} /usr/bin/clang-tidy && \
    ln -s /usr/bin/clang-tidy-diff-${LLVM_VERSION}.py /usr/bin/clang-tidy-diff && \
    ln -s /usr/bin/clang-format-${LLVM_VERSION} /usr/bin/clang-format && \
    ln -s /usr/bin/clang-format-diff-${LLVM_VERSION} /usr/bin/clang-format-diff && \
    ln -s /usr/bin/lld-${LLVM_VERSION} /usr/bin/lld && \
    ln -s /usr/bin/lldb-${LLVM_VERSION} /usr/bin/lldb && \
    ln -s /usr/bin/ld.lld-${LLVM_VERSION} /usr/bin/ld.lld && \
    clang --version

RUN echo 'configure locale' && \
    sed --in-place '/en_US.UTF-8/s/^#//' /etc/locale.gen && \
    locale-gen
ENV LANG en_US.UTF-8
ENV LANGUAGE en_US:en
ENV LC_ALL en_US.UTF-8

COPY docker/*.sh /usr/local/bin/
RUN chmod og+rx /usr/local/bin/*.sh

# Install bazelisk.
ENV BAZELISK_VERSION=v1.28.1
RUN wget --no-verbose -O /usr/bin/bazelisk https://github.com/bazelbuild/bazelisk/releases/download/${BAZELISK_VERSION}/bazelisk-linux-amd64; \
  chmod +x /usr/bin/bazelisk; \
  bazelisk --version

# Install buildifier and buildozer
ENV BUILDIFIER_VERSION=8.5.1
RUN wget --no-verbose -O /usr/local/bin/buildifier https://github.com/bazelbuild/buildtools/releases/download/v${BUILDIFIER_VERSION}/buildifier-linux-amd64; \
  wget --no-verbose -O /usr/local/bin/buildozer https://github.com/bazelbuild/buildtools/releases/download/v${BUILDIFIER_VERSION}/buildozer-linux-amd64; \
  chmod +x /usr/local/bin/buildifier; \
  chmod +x /usr/local/bin/buildozer; \
  /usr/local/bin/buildifier --version; \
  /usr/local/bin/buildozer --version

RUN mkdir -p /var/lib/buildkite-agent

FROM bazel-base AS bazel-buildkite

RUN echo 'install buildkite' && \
    curl -fsSL https://keys.openpgp.org/vks/v1/by-fingerprint/32A37959C2FA5C3C99EFBC32A79206696452D198 | \
      gpg --dearmor -o /usr/share/keyrings/buildkite-agent-archive-keyring.gpg && \
    echo "deb [signed-by=/usr/share/keyrings/buildkite-agent-archive-keyring.gpg] https://apt.buildkite.com/buildkite-agent stable main" \
      > /etc/apt/sources.list.d/buildkite-agent.list && \
    apt-get update && \
    apt-get install -y buildkite-agent && \
    apt-get clean

COPY --chown=buildkite-agent:buildkite-agent docker/pre-checkout /etc/buildkite-agent/hooks

# Change sh client for buildkite-agent.
RUN chsh -s /bin/bash buildkite-agent

ENTRYPOINT ["entrypoint.sh"]
CMD ["gosu", "buildkite-agent", "buildkite-agent", "start", "--no-color"]

FROM bazel-base as bazel-fixer-bot

# Build and install bant.build to automatically fix issues by bazelbot.
ENV BANT_VERSION=v0.2.3
RUN wget --no-verbose -O /tmp/bant.tar.gz https://github.com/hzeller/bant/releases/download/${BANT_VERSION}/bant-${BANT_VERSION}-linux-static-x86_64.tar.gz; \
  tar xzf /tmp/bant.tar.gz -C /tmp/; \
  rm /tmp/bant.tar.gz; \
  cp /tmp/bant-${BANT_VERSION}-linux-static-x86_64/bin/bant /usr/local/bin/;

RUN mkdir /var/lib/buildkite-agent/bazel-fixer-bot
WORKDIR /var/lib/buildkite-agent/bazel-fixer-bot
RUN apt-get update && apt-get install -y python3-venv
RUN python3 -m venv .venv
COPY bazel-bot/requirements.lock.txt .
RUN .venv/bin/python3 -m pip install --require-hashes -r ./requirements.lock.txt
COPY bazel-bot/* .

# Configure an unprivileged user for LLVM tests to more closely mirror buildkite.
RUN useradd -d /var/lib/buildkite-agent -r -s /bin/bash bazel-bot
RUN chown bazel-bot:bazel-bot \
  /var/lib/buildkite-agent \
  /var/lib/buildkite-agent/bazel-fixer-bot
USER bazel-bot

ENTRYPOINT [".venv/bin/python3"]
CMD ["./bazelbot_server_main.py", "--llvm_git_repo=/var/lib/buildkite-agent/llvm-project-bazelbot/", "--create_prs"]
