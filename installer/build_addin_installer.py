"""Build the STANDALONE MEP Tools Revit add-in (no pyRevit) and its installers.

    python installer/build_addin_installer.py

1. Compiles addin/MEPTools for Revit 2023, 2024, 2025, 2026 and 2027
   (needs the .NET 8 and .NET 10 SDKs; Revit API comes from NuGet).
2. Creates in dist/:
     MEPTools-Revit-<version>.msi  per-user MSI, no admin rights:
         %APPDATA%\\Autodesk\\Revit\\Addins\\<year>\\MEPTools.addin
         %APPDATA%\\Autodesk\\Revit\\Addins\\<year>\\MEPTools\\MEPTools.dll
     MEPTools-Revit-<version>.zip  same files + install-addin.ps1
     MEPTools-Revit-Setup-<version>.exe  wizard installer (NSIS), per-user
"""
import io
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from xml.sax.saxutils import quoteattr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_installer import fix_short_names  # noqa: E402  (shared MSI helper)

VERSION = "2.1.0"
PRODUCT = "MEP Tools for Revit"
MANUFACTURER = "MEP Tools"
YEARS = ["2023", "2024", "2025", "2026", "2027"]
# Never change UpgradeCode: it lets a new version replace an old one.
UPGRADE_CODE = "{3C9A7E21-5B4D-4E8F-A1C2-7D6E5F4A3B20}"
NAMESPACE = uuid.UUID("5d1e0c4a-9b7f-4c3e-8a2d-1f6b7c8d9e0a")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJECT = os.path.join(ROOT, "addin", "MEPTools")
MANIFEST = os.path.join(ROOT, "addin", "MEPTools.addin")
DIST = os.path.join(ROOT, "dist")
STAGE = os.path.join(DIST, "stage")


def guid(text):
    return "{" + str(uuid.uuid5(NAMESPACE, text)).upper() + "}"


def ident(prefix, text):
    return prefix + uuid.uuid5(NAMESPACE, text).hex[:24]


def build_dlls():
    for year in YEARS:
        print("building Revit", year)
        subprocess.check_call(["dotnet", "build", PROJECT, "-c", "Release",
                               "-p:RevitVersion=" + year, "-p:Version=" + VERSION,
                               "-nologo", "-v", "q"])


def stage():
    if os.path.isdir(STAGE):
        shutil.rmtree(STAGE)
    for year in YEARS:
        target = os.path.join(STAGE, year)
        os.makedirs(os.path.join(target, "MEPTools"))
        shutil.copy(MANIFEST, os.path.join(target, "MEPTools.addin"))
        shutil.copy(os.path.join(PROJECT, "bin", "Release", year, "MEPTools.dll"),
                    os.path.join(target, "MEPTools", "MEPTools.dll"))


def build_wxs():
    tree, refs = [], []

    def component(key, inner):
        comp_id = ident("C", key)
        refs.append(comp_id)
        return ("<Component Id=%s Guid=%s>%s<RegistryValue Root=\"HKCU\" Key=\"Software\\MEPToolsRevit\" "
                "Name=%s Type=\"integer\" Value=\"1\" KeyPath=\"yes\"/></Component>"
                % (quoteattr(comp_id), quoteattr(guid(key)), inner, quoteattr(comp_id)))

    for year in YEARS:
        y = os.path.join(STAGE, year)
        addin = os.path.join(y, "MEPTools.addin")
        dll = os.path.join(y, "MEPTools", "MEPTools.dll")
        tree.append(
            "<Directory Id=%s Name=%s>" % (quoteattr("Y" + year), quoteattr(year)) +
            component(year + "/addin", "<File Id=%s Name=\"MEPTools.addin\" Source=%s/>"
                      % (quoteattr(ident("F", year + "/addin")), quoteattr(addin))) +
            "<Directory Id=%s Name=\"MEPTools\">" % quoteattr("M" + year) +
            component(year + "/dll", "<File Id=%s Name=\"MEPTools.dll\" Source=%s/>"
                      % (quoteattr(ident("F", year + "/dll")), quoteattr(dll))) +
            component(year + "/dir", "<RemoveFolder Id=%s On=\"uninstall\"/>" % quoteattr(ident("R", year))) +
            "</Directory></Directory>")
    return u"""<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name="{product}" Language="1033" Version="{version}" Manufacturer="{manufacturer}" UpgradeCode="{upgrade}">
    <Package InstallerVersion="500" Compressed="yes" InstallScope="perUser" Description="{product} {version}"
             Comments="Standalone Revit add-in (2023-2027): Duplicate Panel Names, Uncircuited Fixtures, Panel Name from Room, Panel Dimensions."/>
    <MajorUpgrade DowngradeErrorMessage="A newer version of {product} is already installed."/>
    <Media Id="1" Cabinet="meptools.cab" EmbedCab="yes"/>
    <Property Id="ARPCOMMENTS" Value="Adds the MEP Tools tab to Revit 2023 - 2027. Restart Revit after installing."/>
    <Property Id="ARPNOMODIFY" Value="1"/>
    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="AppDataFolder">
        <Directory Id="AutodeskDir" Name="Autodesk">
          <Directory Id="RevitDir" Name="Revit">
            <Directory Id="AddinsDir" Name="Addins">
              {tree}
            </Directory>
          </Directory>
        </Directory>
      </Directory>
    </Directory>
    <Feature Id="Main" Title="{product}" Level="1">
      {refs}
    </Feature>
  </Product>
</Wix>
""".format(product=PRODUCT, version=VERSION, manufacturer=MANUFACTURER, upgrade=UPGRADE_CODE,
           tree="\n              ".join(tree),
           refs="\n      ".join("<ComponentRef Id=%s/>" % quoteattr(r) for r in refs))


def build_msi():
    wxs = os.path.join(DIST, "MEPTools-Revit.wxs")
    msi = os.path.join(DIST, "MEPTools-Revit-%s.msi" % VERSION)
    with io.open(wxs, "w", encoding="utf-8") as handle:
        handle.write(build_wxs())
    subprocess.check_call(["wixl", "-o", msi, wxs])
    fix_short_names(msi, DIST)
    os.remove(wxs)
    return msi


def build_setup_exe():
    exe = os.path.join(DIST, "MEPTools-Revit-Setup-%s.exe" % VERSION)
    subprocess.check_call(["makensis", "-V2", "-DVERSION=" + VERSION, "-DSTAGE=" + STAGE,
                           "-DOUTFILE=" + exe, os.path.join(HERE, "MEPTools.nsi")])
    return exe


def build_zip():
    path = os.path.join(DIST, "MEPTools-Revit-%s.zip" % VERSION)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder, _, names in os.walk(STAGE):
            for name in sorted(names):
                full = os.path.join(folder, name)
                archive.write(full, os.path.join("Addins", os.path.relpath(full, STAGE)))
        archive.write(os.path.join(HERE, "install-addin.ps1"), "install-addin.ps1")
        archive.write(os.path.join(HERE, "README-addin.txt"), "README.txt")
    return path


if __name__ == "__main__":
    os.makedirs(DIST, exist_ok=True)
    build_dlls()
    stage()
    print("zip:", build_zip())
    print("msi:", build_msi())
    print("exe:", build_setup_exe())
    shutil.rmtree(STAGE)
