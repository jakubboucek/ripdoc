# syntax=docker/dockerfile:1
# ripdoc images (build from the repository root):
#
#   docker build -f docker/Dockerfile --target pdf -t ripdoc:pdf .
#   docker build -f docker/Dockerfile --target doc -t ripdoc:doc .
#
# :pdf  PDF tooling: poppler, qpdf, ghostscript, ocrmypdf + tesseract (ces, eng), pikepdf, mammoth
# :doc  :pdf + LibreOffice (headless Writer) for legacy .doc and page-faithful .docx
#
# Font repair: isirfix (https://git.blba.cz/public-projects/isirfix, MIT) is installed from
# the pip specification in ISIRFIX, by default a pinned commit. Override it, e.g.
#   --build-arg ISIRFIX="isirfix @ https://git.blba.cz/public-projects/isirfix/-/archive/<ref>/isirfix-<ref>.tar.gz"
# use a local checkout instead (replaces the empty "isirfix" stage below):
#   --build-context isirfix=../isirfix
# or build without it (PDFs with broken fonts then go to forced OCR):
#   --build-arg ISIRFIX=
# Only the package of a checkout is installed; its .git and test fixtures never enter the image.

# Empty unless replaced with --build-context isirfix=<checkout>.
FROM scratch AS isirfix

FROM debian:trixie-slim AS pdf
# Build-time only (ARG, not ENV): apt must not look for a terminal to ask questions.
ARG DEBIAN_FRONTEND=noninteractive
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install --no-install-recommends -y \
        python3 python3-venv \
        poppler-utils qpdf ghostscript \
        ocrmypdf tesseract-ocr tesseract-ocr-osd tesseract-ocr-ces tesseract-ocr-eng \
        img2pdf pngquant file \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/man/*

ARG ISIRFIX="isirfix @ https://git.blba.cz/public-projects/isirfix/-/archive/485c95327c1022f1cad762dfd8409db1ad5434ab/isirfix-485c95327c1022f1cad762dfd8409db1ad5434ab.tar.gz"
RUN --mount=type=bind,from=isirfix,target=/mnt/isirfix \
    python3 -m venv /opt/ripdoc \
    && if [ -f /mnt/isirfix/pyproject.toml ]; then \
         mkdir /tmp/isirfix && cp -r /mnt/isirfix/pyproject.toml /mnt/isirfix/README.md /mnt/isirfix/LICENSE /mnt/isirfix/src /tmp/isirfix/ \
         && /opt/ripdoc/bin/pip install --no-cache-dir /tmp/isirfix && rm -rf /tmp/isirfix; \
       elif [ -n "$ISIRFIX" ]; then /opt/ripdoc/bin/pip install --no-cache-dir "$ISIRFIX"; fi
COPY pyproject.toml README.md LICENSE /src/
COPY src/ /src/src/
RUN /opt/ripdoc/bin/pip install --no-cache-dir /src \
    && /opt/ripdoc/bin/pip uninstall -y pip \
    && rm -rf /src

ENV PATH="/opt/ripdoc/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    RIPDOC_LANG=cs \
    RIPDOC_PROFILE_PATH=/etc/ripdoc/profiles
RUN mkdir -p /etc/ripdoc/profiles && useradd --create-home --uid 1000 ripdoc
USER ripdoc
WORKDIR /work
ENTRYPOINT ["ripdoc"]
CMD ["--help"]

FROM pdf AS doc
USER root
ARG DEBIAN_FRONTEND=noninteractive
# Substitutes for Office fonts, so that converted Word documents paginate like the original:
# Liberation (Times New Roman, Arial, Courier New), Carlito (Calibri), Caladea (Cambria) and
# Wine's Tahoma are metric-compatible; EB Garamond is only close (no free metric-compatible
# Garamond exists; Debian's package has an unfinished bold without Czech letters, so the
# complete version by Octavio Pardo, OFL, is fetched pinned); URW P052/C059 (already present) stand in for Book Antiqua, Palatino Linotype
# and Century Schoolbook through docker/fontconfig. Of the Wine fonts only Tahoma is exposed,
# its other fonts (Courier, MS Sans Serif) would override better substitutes.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install --no-install-recommends -y \
        libreoffice-writer-nogui fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea \
        fonts-wine \
    && mkdir -p /usr/share/fonts/truetype/wine-tahoma \
    && ln -s /usr/share/wine/fonts/tahoma.ttf /usr/share/wine/fonts/tahomabd.ttf /usr/share/fonts/truetype/wine-tahoma/ \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/man/*
ADD --checksum=sha256:8d618a6bc6e1f4444e1990c39770a62ccbc29394e57afcc58acd530c16489275 https://raw.githubusercontent.com/octaviopardo/EBGaramond12/106a4a6d377987459ae5e68673a4570f13b957fb/fonts/otf/EBGaramond-Regular.otf /usr/share/fonts/opentype/ebgaramond/
ADD --checksum=sha256:296feee09f6fa157f913cf3d75460b5e282b3c43dff4ddffbcc5c1a924f4fd14 https://raw.githubusercontent.com/octaviopardo/EBGaramond12/106a4a6d377987459ae5e68673a4570f13b957fb/fonts/otf/EBGaramond-Italic.otf /usr/share/fonts/opentype/ebgaramond/
ADD --checksum=sha256:2832055876314e4932c46809e919a45fd726a53faa6bfae53be9628723bde90f https://raw.githubusercontent.com/octaviopardo/EBGaramond12/106a4a6d377987459ae5e68673a4570f13b957fb/fonts/otf/EBGaramond-Bold.otf /usr/share/fonts/opentype/ebgaramond/
ADD --checksum=sha256:c010c63d6924e0dec2fedc1b0cb57e86ae9047bb0e9651ea603b0967d6e3072e https://raw.githubusercontent.com/octaviopardo/EBGaramond12/106a4a6d377987459ae5e68673a4570f13b957fb/fonts/otf/EBGaramond-BoldItalic.otf /usr/share/fonts/opentype/ebgaramond/
ADD --checksum=sha256:058611bd968817d532cedeab6acaa055e882d365a88523df00e7917ad7a0f704 https://raw.githubusercontent.com/octaviopardo/EBGaramond12/106a4a6d377987459ae5e68673a4570f13b957fb/OFL.txt /usr/share/fonts/opentype/ebgaramond/
COPY docker/fontconfig/30-ripdoc-office-fonts.conf /etc/fonts/conf.d/
RUN chmod 644 /usr/share/fonts/opentype/ebgaramond/* && fc-cache -f
USER ripdoc

# Test image: the :doc image plus pytest and the test suite with its fixtures.
FROM doc AS test
USER root
COPY tests/ /opt/ripdoc-tests/tests/
COPY pyproject.toml /opt/ripdoc-tests/
RUN /opt/ripdoc/bin/python -m ensurepip && /opt/ripdoc/bin/python -m pip install -q --no-cache-dir "pytest>=8,<10"
USER ripdoc
WORKDIR /opt/ripdoc-tests
ENTRYPOINT ["pytest"]
CMD ["-q"]
