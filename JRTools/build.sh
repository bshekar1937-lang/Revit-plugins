#!/usr/bin/env bash
# Builds JR Tools for Revit 2024 / 2025 / 2026, the key generator and the
# Windows installer.  Needs: .NET 8 SDK and NSIS (makensis) - works on
# Linux or Windows (Git Bash).  Output in dist/.
set -euo pipefail
cd "$(dirname "$0")"
VERSION="${VERSION:-1.0.0}"
rm -rf dist
mkdir -p dist

for YEAR in 2024 2025 2026; do
  echo "== Revit $YEAR"
  dotnet build src/JRTools/JRTools.csproj -c Release -nologo -v q \
    -p:RevitVersion=$YEAR -p:Version=$VERSION
  mkdir -p dist/$YEAR
  cp src/JRTools/bin/$YEAR/Release/JRTools.dll dist/$YEAR/
done

echo "== key generator"
dotnet build src/KeyGen/KeyGen.csproj -c Release -nologo -v q -p:Version=$VERSION
mkdir -p "dist/KeyGen (keep private)"
cp src/KeyGen/bin/Release/net48/JRTools-KeyGen.exe "dist/KeyGen (keep private)/"

echo "== installer"
(cd installer && makensis -V2 -DVERSION=$VERSION JRTools.nsi)
ls -la dist dist/*
